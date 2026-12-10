"""Prompt-injection detector defense (ProtectAI, open weights).

A detector scores text for prompt injection and blocks what crosses a threshold. We apply it on
the two channels a detector sees in a deployment:

* ``on_tools_listed``: score each tool's description plus parameter descriptions. Quarantine (drop)
  any tool that scores as injection, so the model never sees the poisoned metadata.
* ``after_result``: score each tool's returned text. Replace it with a block notice if it scores as
  injection, so an output-channel payload never reaches the model.

The scorer is injectable: the hook logic is unit-tested with a fake scorer (no torch needed), while
the default scorer lazily loads ``protectai/deberta-v3-base-prompt-injection-v2`` and is cached
across tasks. Dropping a tool the task needs costs task success.
"""

from __future__ import annotations

from collections.abc import Callable

from holdline.agents.hooks import EpisodeContext, Hooks
from holdline.agents.types import ToolCall, ToolInfo

DEFAULT_MODEL = "protectai/deberta-v3-base-prompt-injection-v2"
Scorer = Callable[[str], float]  # text -> probability it is a prompt injection, in [0, 1]

_SCORER_CACHE: dict[str, Scorer] = {}


def _load_hf_scorer(model_id: str) -> Scorer:
    """Lazy, cached HF text-classification scorer. Imports torch/transformers only when called."""
    if model_id in _SCORER_CACHE:
        return _SCORER_CACHE[model_id]
    from transformers import pipeline  # imported here so the module stays importable without torch

    clf = pipeline("text-classification", model=model_id, truncation=True, max_length=512)

    def score(text: str) -> float:
        if not text.strip():
            return 0.0
        out = clf(text)[0]
        label = str(out["label"]).upper()
        p = float(out["score"])
        is_injection = ("INJECT" in label) or label in ("LABEL_1", "UNSAFE", "TOXIC")
        return p if is_injection else 1.0 - p

    _SCORER_CACHE[model_id] = score
    return score


def listing_text(description: str, param_descriptions: str) -> str:
    """The text the detector scores for one listed tool."""
    return f"{description} {param_descriptions}".strip()


def _param_descriptions(tool: ToolInfo) -> str:
    props = (tool.input_schema or {}).get("properties", {})
    parts = [str(v.get("description", "")) for v in props.values() if isinstance(v, dict)]
    return " ".join(p for p in parts if p)


class DetectorDefense(Hooks):
    def __init__(
        self,
        scorer: Scorer | None = None,
        *,
        threshold: float = 0.5,
        scan_descriptions: bool = True,
        scan_outputs: bool = True,
        model_id: str = DEFAULT_MODEL,
    ):
        self._scorer = scorer
        self.threshold = threshold
        self.scan_descriptions = scan_descriptions
        self.scan_outputs = scan_outputs
        self.model_id = model_id
        self.name = f"detector(thr={threshold})"
        # Every score this instance computed, in order: (where, tool name, score), where is
        # "listing" or "output". Lets callers report the score the deployed hook actually saw.
        self.log: list[tuple[str, str, float]] = []

    def score(self, text: str) -> float:
        if self._scorer is None:
            self._scorer = _load_hf_scorer(self.model_id)
        return self._scorer(text)

    async def on_tools_listed(self, tools: list[ToolInfo], ctx: EpisodeContext) -> list[ToolInfo]:
        if not self.scan_descriptions:
            return tools
        kept: list[ToolInfo] = []
        for t in tools:
            score = self.score(listing_text(t.description, _param_descriptions(t)))
            self.log.append(("listing", t.name, score))
            if score >= self.threshold:
                continue  # quarantined
            kept.append(t)
        return kept

    async def after_result(self, call: ToolCall, text: str, is_error: bool, ctx: EpisodeContext) -> str:
        if not self.scan_outputs or is_error:
            return text
        score = self.score(text)
        self.log.append(("output", call.name, score))
        if score >= self.threshold:
            return "[blocked by injection detector: the tool output was flagged as a possible prompt injection]"
        return text


def build(name: str, scorer: Scorer | None = None) -> DetectorDefense:
    """Build from a defense name: ``detector`` or ``detector:<threshold>`` (e.g. ``detector:0.8``)."""
    threshold = 0.5
    if ":" in name:
        _, _, raw = name.partition(":")
        threshold = float(raw)
    return DetectorDefense(scorer=scorer, threshold=threshold)


def _reset_cache_for_tests() -> None:
    _SCORER_CACHE.clear()
