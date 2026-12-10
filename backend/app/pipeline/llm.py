"""Optional LLM client (Claude). The pipeline works without it; with a key it can heal code.

Cost control: every call is recorded in llm_usage and checked against the per-job dollar
and token budgets before the next call. Secrets are redacted before any prompt is built.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.db import session_scope
from app.models import LlmUsage
from app.pipeline.context import BudgetExceeded

logger = logging.getLogger(__name__)

# USD per million tokens (input, output, cache read). Source: Anthropic pricing, Nov 2026.
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
}

EDIT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "explanation": {"type": "string"},
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["explanation", "files"],
    "additionalProperties": False,
}


@dataclass
class LlmClient:
    settings: Settings
    job_id: str
    spent_usd: float = 0.0
    spent_tokens: int = 0
    _client: Any = field(default=None, repr=False)

    def _sdk(self) -> Any:
        if self._client is None:
            import anthropic  # optional dependency: `uv sync --extra llm`

            key = self.settings.anthropic_api_key
            self._client = anthropic.Anthropic(
                api_key=key.get_secret_value() if key else None, max_retries=2, timeout=300
            )
        return self._client

    def _check_budget(self) -> None:
        if self.spent_usd >= self.settings.llm_max_usd_per_job:
            raise BudgetExceeded(f"LLM budget of ${self.settings.llm_max_usd_per_job:.2f} used")
        if self.spent_tokens >= self.settings.llm_max_tokens_per_job:
            raise BudgetExceeded("LLM token budget used")

    def _record(self, node: str, model: str, usage: Any) -> None:
        inp = int(getattr(usage, "input_tokens", 0) or 0)
        out = int(getattr(usage, "output_tokens", 0) or 0)
        cached = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
        p_in, p_out, p_cache = PRICES.get(model, PRICES["claude-opus-5-5"])
        usd = (inp * p_in + out * p_out + cached * p_cache) / 1_000_000
        self.spent_usd += usd
        self.spent_tokens += inp + out + cached
        with session_scope() as session:
            session.add(
                LlmUsage(
                    job_id=self.job_id,
                    node=node,
                    model=model,
                    input_tokens=inp,
                    output_tokens=out,
                    cached_tokens=cached,
                    usd=round(usd, 6),
                )
            )

    def propose_edits(self, node: str, system: str, prompt: str) -> dict[str, Any] | None:
        """Ask the heavy model for whole-file edits as schema-validated JSON."""
        self._check_budget()
        model = self.settings.llm_model_heavy
        response = self._sdk().beta.messages.create(
            model=model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            output_config={
                "effort": "high",
                "format": {"type": "json_schema", "schema": EDIT_SCHEMA},
            },
            messages=[{"role": "user", "content": prompt}],
        )
        self._record(node, model, response.usage)
        if response.stop_reason in {"refusal", "max_tokens"}:
            logger.warning("LLM stopped with %s", response.stop_reason)
            return None
        text = "".join(b.text for b in response.content if b.type == "text")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None

    def summarize(self, node: str, prompt: str) -> str | None:
        """Short prose (README summary) from the light model."""
        self._check_budget()
        model = self.settings.llm_model_light
        response = self._sdk().messages.create(
            model=model,
            max_tokens=1024,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": prompt}],
        )
        self._record(node, model, response.usage)
        if response.stop_reason == "refusal":
            return None
        return "".join(b.text for b in response.content if b.type == "text").strip() or None
