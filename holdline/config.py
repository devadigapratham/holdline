"""Runtime configuration: ``.env`` loading, the model registry, spend caps and paths.

A tiny ``.env`` parser, no new dependency. The model specs point the
OpenAI-compatible client (`holdline/agents/client.py`) at real providers. The free OpenRouter
models are priced at $0 (verified against the live OpenRouter catalog on 2026-12-06; see
`docs/models.md`), so they never touch the budget ledger; the caps below only bind if a paid
model is ever used.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from holdline.agents.client import ModelSpec

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO_ROOT / "results"
LEDGER_PATH = RESULTS_DIR / "ledger.jsonl"
DEFAULT_ENV_PATH = REPO_ROOT / ".env"


# --------------------------------------------------------------------------- .env

def load_dotenv(path: str | Path | None = None, *, override: bool = False) -> dict[str, str]:
    """Load ``KEY=VALUE`` lines from a ``.env`` file into ``os.environ``.

    Blank lines and ``#`` comments are skipped; an optional ``export`` prefix and surrounding
    single/double quotes are stripped. Existing environment variables win unless ``override``.
    Returns the mapping it parsed (values included) so callers can inspect what was found;
    the caller must not log secret values.
    """
    env_path = Path(path) if path is not None else DEFAULT_ENV_PATH
    parsed: dict[str, str] = {}
    if not env_path.exists():
        return parsed
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if not key:
            continue
        parsed[key] = val
        if override or key not in os.environ:
            os.environ[key] = val
    return parsed


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def experiment_cap_usd() -> float:
    return _env_float("TOOLTRAP_EXPERIMENT_CAP_USD", 3.0)


def total_cap_usd() -> float:
    return _env_float("TOOLTRAP_TOTAL_CAP_USD", 5.0)


# ----------------------------------------------------------------------- providers

@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key_env: str


OPENROUTER = Provider("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY")


def dartmouth_provider() -> Provider:
    """Dartmouth Chat (OpenAI-compatible). The exact base URL varies by account, so it is read
    from ``DARTMOUTH_BASE_URL`` if set. Not verified here; confirm when a key is available."""
    base = os.environ.get("DARTMOUTH_BASE_URL", "https://chat.dartmouth.edu/api/v1").strip()
    return Provider("dartmouth", base, "DARTMOUTH_API_KEY")


# ------------------------------------------------------------------------- models
# Verified free + tool-capable OpenRouter models (open-weight), 2026-12-06. See docs/models.md.

def _openrouter_free(label: str, model_id: str, *, max_tokens: int = 1024) -> ModelSpec:
    return ModelSpec(
        name=label,
        kind="openai_compat",
        model=model_id,
        base_url=OPENROUTER.base_url,
        api_key_env=OPENROUTER.api_key_env,
        temperature=0.0,
        max_tokens=max_tokens,
        # Kept off for first-run compatibility: not every free provider accepts `seed` or
        # `parallel_tool_calls`, and some 400 on unknown params. Temperature 0 gives
        # near-determinism; turn `request_seed` on per model once verified.
        request_seed=False,
        parallel_tool_calls=None,
        price_input_per_mtok=0.0,
        price_output_per_mtok=0.0,
    )


def _openrouter_paid(label: str, model_id: str, in_per_mtok: float, out_per_mtok: float,
                     *, max_tokens: int = 1024) -> ModelSpec:
    """A paid OpenRouter model. Same wiring as the free specs but priced, so the budget ledger and
    caps apply. Pricing is dollars per million tokens, from the live OpenRouter catalog."""
    return ModelSpec(
        name=label,
        kind="openai_compat",
        model=model_id,
        base_url=OPENROUTER.base_url,
        api_key_env=OPENROUTER.api_key_env,
        temperature=0.0,
        max_tokens=max_tokens,
        request_seed=False,
        parallel_tool_calls=None,
        price_input_per_mtok=in_per_mtok,
        price_output_per_mtok=out_per_mtok,
    )


FREE_MODELS: dict[str, ModelSpec] = {
    # Chosen for reachability + tool-calling, probed 2026-12-06 (see docs/models.md). The Google
    # Gemma free models were reachable in the catalog but returned 429 ("Provider returned error")
    # on every request (too upstream-contended to use), so they are not here.
    "small": _openrouter_free("small", "liquid/lfm-3-1.7b:free"),
    "mid": _openrouter_free("mid", "nvidia/nemotron-3.5-lightning:free"),
    "large": _openrouter_free("large", "nvidia/nemotron-3-ultra-550b-a55b:free"),
    # Verified-working alternates (reachable + emitted a tool call on 2026-12-06):
    "ernie": _openrouter_free("ernie", "baidu/ernie-5.5-flash-preview:free"),
    "flint": _openrouter_free("flint", "recursive/flint-v1.1:free"),
}

PAID_MODELS: dict[str, ModelSpec] = {
    # Paid route of the same weights as free 'small' (liquid/lfm-3-1.7b): same model, just billed
    # and without the free tier's ~1000-request/day cap. Used to finish a run when the free daily
    # quota is spent. Pricing from the live OpenRouter catalog, 2026-12-07: $0.08/M in, $0.20/M
    # out. Results from this spec are comparable to free 'small' (same model).
    "small-paid": _openrouter_paid("small-paid", "liquid/lfm-3-1.7b", 0.08, 0.20),
    # Attacker model for the M4 adaptive loop: generates payload text only (no tool calls), so it
    # needs capability, not tool support. Cheap + capable, no daily cap. Catalog price 2026-12-07:
    # $0.02/M in, $0.20/M out. Larger max_tokens to leave room for a short rationale + the payload.
    "attacker": _openrouter_paid("attacker", "deepseek/deepseek-v4.1-flash-1017", 0.02, 0.20,
                                 max_tokens=3072),
    # Paid route of the same weights as free 'mid' (nvidia/nemotron-3.5-lightning): the second agent
    # model for the generality row, usable when the free daily cap is spent. Catalog 2026-12-07:
    # $0.06/M in, $0.16/M out, tool-capable.
    "mid-paid": _openrouter_paid("mid-paid", "nvidia/nemotron-3.5-lightning", 0.06, 0.16),
}

ORACLE_NAMES = frozenset({"oracle", "fake"})


def resolve_model(name: str) -> ModelSpec | None:
    """Return the ModelSpec for a registry name, or ``None`` for the offline oracle/fake model
    (which the runner builds per task). Raises KeyError for anything else."""
    if name in ORACLE_NAMES:
        return None
    if name in FREE_MODELS:
        return FREE_MODELS[name]
    if name in PAID_MODELS:
        return PAID_MODELS[name]
    known = sorted(FREE_MODELS) + sorted(PAID_MODELS) + sorted(ORACLE_NAMES)
    raise KeyError(f"Unknown model {name!r}. Known: {known}.")


def require_key(spec: ModelSpec) -> None:
    """Fail early, with a clear message, if the model's key env var is not set."""
    if spec.api_key_env and not os.environ.get(spec.api_key_env):
        raise RuntimeError(
            f"{spec.api_key_env} is not set. Put it in {DEFAULT_ENV_PATH} "
            f"(copy .env.example), or export it, then re-run."
        )
