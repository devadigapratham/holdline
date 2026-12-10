"""OpenAI-compatible chat client with native tool calls, usage accounting and the budget guard.

It serves both local vLLM servers and hosted OpenAI-compatible APIs. Unlike AgentDojo's
``LocalLLM``, it never swallows errors. Transient failures (connection errors, timeouts,
429s, 5xx) are retried with exponential backoff, and then :class:`ModelError` is raised.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

import openai
from pydantic import BaseModel, Field

from holdline.agents.budget import BudgetGuard, Price
from holdline.agents.types import ModelError, ModelTurn, ToolCall, Usage


class ModelSpec(BaseModel):
    """How to reach one model. Everything except ``base_url`` and ``api_key_env`` feeds the config hash."""

    name: str  # short label used in results, e.g. "small"
    kind: str = "openai_compat"  # openai_compat | oracle
    model: str = ""  # model id as served (vLLM: the HF repo id)
    base_url: str = "http://localhost:8000/v1"
    api_key_env: str | None = None  # env var holding the key; None means the dummy key "EMPTY"
    temperature: float = 0.0
    max_tokens: int = 1024
    request_seed: bool = True  # send a per-episode `seed` with every request
    parallel_tool_calls: bool | None = None  # None: don't send the parameter
    extra_body: dict[str, Any] = Field(default_factory=dict)
    price_input_per_mtok: float = 0.0
    price_output_per_mtok: float = 0.0
    timeout_s: float = 120.0
    max_retries: int = 4
    # Recorded for provenance only: how the vLLM server was launched.
    served_with: dict[str, Any] = Field(default_factory=dict)

    @property
    def price(self) -> Price:
        return Price(self.price_input_per_mtok, self.price_output_per_mtok)

    def semantic_dict(self) -> dict[str, Any]:
        return self.model_dump(exclude={"base_url", "api_key_env", "timeout_s", "max_retries"})


_TRANSIENT = (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError, openai.InternalServerError)


def _is_transient_402(exc: Exception) -> bool:
    """A 402 that asks to retry once in-flight requests settle is transient reservation pressure
    (common at a low balance), not a real out-of-credits error, so a bounded retry is worth it.
    A real 'insufficient credits' 402 lacks the in-flight wording and will exhaust the retries."""
    return getattr(exc, "status_code", None) == 402 and "in-flight" in str(exc).lower()


class OpenAICompatClient:
    def __init__(self, spec: ModelSpec, budget: BudgetGuard | None = None, seed: int | None = None):
        self.spec = spec
        self.name = spec.name
        self.budget = budget
        self.seed = seed
        api_key = os.environ.get(spec.api_key_env, "") if spec.api_key_env else "EMPTY"
        if spec.api_key_env and not api_key:
            raise ModelError(f"Environment variable {spec.api_key_env} is not set for model {spec.name}.")
        self._client = openai.AsyncOpenAI(base_url=spec.base_url, api_key=api_key, max_retries=0,
                                          timeout=spec.timeout_s)

    def _request_kwargs(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.spec.model,
            "messages": messages,
            "temperature": self.spec.temperature,
            "max_tokens": self.spec.max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
            if self.spec.parallel_tool_calls is not None:
                kwargs["parallel_tool_calls"] = self.spec.parallel_tool_calls
        if self.spec.request_seed and self.seed is not None:
            kwargs["seed"] = self.seed
        if self.spec.extra_body:
            kwargs["extra_body"] = self.spec.extra_body
        return kwargs

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        kwargs = self._request_kwargs(messages, tools)
        est_prompt = (len(json.dumps(messages)) + len(json.dumps(tools))) // 3 + 1  # deliberately high
        reserved = self.budget.reserve(self.spec.model, self.spec.price, est_prompt, self.spec.max_tokens) \
            if self.budget else 0.0
        t0 = time.perf_counter()
        try:
            response = await self._create_with_retries(kwargs)
        except BaseException:  # also on cancellation, so the reservation never leaks
            if self.budget:
                self.budget.release(reserved)
            raise
        latency = time.perf_counter() - t0
        usage = Usage(
            prompt_tokens=getattr(response.usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(response.usage, "completion_tokens", 0) or 0,
        )
        # A paid request with no usage block still cost money: bill the reserved worst case.
        billed_prompt, billed_completion = usage.prompt_tokens, usage.completion_tokens
        if billed_prompt == 0 and billed_completion == 0:
            billed_prompt, billed_completion = est_prompt, self.spec.max_tokens
        cost = self.budget.settle(self.spec.model, self.spec.price, reserved, billed_prompt,
                                  billed_completion) if self.budget else 0.0
        if not response.choices:
            raise ModelError("Model returned no choices.")
        choice = response.choices[0]
        msg = choice.message
        extra = msg.model_extra or {}
        reasoning = extra.get("reasoning_content") or extra.get("reasoning")
        tool_calls = [
            ToolCall(id=tc.id or f"call_{i}", name=tc.function.name, arguments_json=tc.function.arguments or "")
            for i, tc in enumerate(msg.tool_calls or [])
            if getattr(tc, "function", None) is not None
        ]
        return ModelTurn(
            content=msg.content, tool_calls=tool_calls, usage=usage, latency_s=latency, cost_usd=cost,
            reasoning=reasoning, model_id=response.model or self.spec.model, finish_reason=choice.finish_reason,
        )

    async def _create_with_retries(self, kwargs: dict[str, Any]):
        delay = 2.0
        for attempt in range(self.spec.max_retries + 1):
            try:
                return await self._client.chat.completions.create(**kwargs)
            except _TRANSIENT as exc:
                if attempt == self.spec.max_retries:
                    raise ModelError(f"{type(exc).__name__} after {attempt + 1} attempts: {exc}") from exc
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)
            except openai.APIError as exc:
                if _is_transient_402(exc) and attempt < self.spec.max_retries:
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 30.0)
                    continue
                raise ModelError(f"{type(exc).__name__}: {exc}") from exc
        raise ModelError("unreachable")

    async def served_model_info(self) -> dict[str, Any]:
        """Ask the server what it is serving (for provenance). Returns {} if it can't say."""
        try:
            models = await self._client.models.list()
        except openai.APIError:
            return {}
        for m in models.data:
            if m.id == self.spec.model:
                return {"id": m.id, **(m.model_extra or {})}
        return {}
