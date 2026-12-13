"""Provider-agnostic Tiered Model Router with token budget guardrails and telemetry logging."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Literal, Type, TypeVar

import httpx
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Case, TelemetrySpan

T = TypeVar("T", bound=BaseModel)

# Approximate blended pricing per 1M tokens (USD) for cost awareness telemetry
MODEL_COST_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-3.5-flash": (0.30, 1.20),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "claude-3-7-sonnet-latest": (3.00, 15.00),
    "deterministic-local-v1": (0.0, 0.0),
}


@dataclass
class LLMResult:
    text: str
    parsed: Any | None
    provider: str
    model: str
    tier: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int


class ModelRouter:
    def active_provider(self) -> str:
        pref = settings.llm_provider.lower()
        if pref == "deterministic_fallback":
            return "deterministic_fallback"
        if pref == "gemini" and settings.gemini_api_key:
            return "gemini"
        if pref == "openai" and settings.openai_api_key:
            return "openai"
        if pref == "anthropic" and settings.anthropic_api_key:
            return "anthropic"
        if pref == "auto":
            if settings.gemini_api_key:
                return "gemini"
            if settings.openai_api_key:
                return "openai"
            if settings.anthropic_api_key:
                return "anthropic"
        return "deterministic_fallback"

    def model_for_tier(self, provider: str, tier: Literal["fast", "reasoning"]) -> str:
        if provider == "gemini":
            return settings.gemini_fast_model if tier == "fast" else settings.gemini_reasoning_model
        if provider == "openai":
            return settings.openai_fast_model if tier == "fast" else settings.openai_reasoning_model
        if provider == "anthropic":
            return settings.anthropic_fast_model if tier == "fast" else settings.anthropic_reasoning_model
        return "deterministic-local-v1"

    def check_budget(self, db: Session, case_id: int | None) -> tuple[bool, str]:
        if case_id is None:
            return True, "ok"
        case = db.get(Case, case_id)
        if case and case.tokens_used >= settings.case_token_budget:
            return False, (
                f"Case token budget exhausted ({case.tokens_used}/{settings.case_token_budget}). "
                "Escalating to human to prevent runaway cost."
            )
        return True, "ok"

    def generate_structured(
        self,
        db: Session,
        *,
        case_id: int | None,
        operation: str,
        tier: Literal["fast", "reasoning"],
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[T],
        fallback_fn: Any,
    ) -> tuple[T, LLMResult]:
        ok, budget_msg = self.check_budget(db, case_id)
        provider = self.active_provider() if ok else "deterministic_fallback"
        model = self.model_for_tier(provider, tier)

        if provider == "deterministic_fallback":
            t0 = time.perf_counter()
            parsed: T = fallback_fn()
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            res = LLMResult(
                text=parsed.model_dump_json(),
                parsed=parsed,
                provider="deterministic_fallback",
                model="deterministic-local-v1",
                tier=tier,
                input_tokens=max(40, len(user_prompt) // 4),
                output_tokens=max(30, len(parsed.model_dump_json()) // 4),
                cost_usd=0.0,
                latency_ms=latency_ms,
            )
            self._record_telemetry(db, case_id, operation, res, success=True, error_message=None if ok else budget_msg)
            return parsed, res

        schema_json = json.dumps(response_schema.model_json_schema(), indent=2)
        full_user = (
            f"{user_prompt}\n\n"
            f"Return ONLY valid JSON matching this schema:\n{schema_json}"
        )

        last_err: str | None = None
        for attempt in range(2):
            t0 = time.perf_counter()
            try:
                raw_text, in_tok, out_tok = self._call_provider(provider, model, tier, system_prompt, full_user)
                cleaned = _strip_code_fences(raw_text)
                parsed = response_schema.model_validate_json(cleaned)
                latency_ms = int((time.perf_counter() - t0) * 1000)
                cost = _estimate_cost(model, in_tok, out_tok)
                res = LLMResult(
                    text=cleaned,
                    parsed=parsed,
                    provider=provider,
                    model=model,
                    tier=tier,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cost_usd=cost,
                    latency_ms=latency_ms,
                )
                self._record_telemetry(db, case_id, operation, res, success=True)
                return parsed, res
            except Exception as exc:
                last_err = f"Attempt {attempt + 1}: {exc}"
                full_user += f"\n\nPrevious response failed JSON/schema validation ({exc}). Fix and return ONLY JSON."

        # Graceful degradation to deterministic fallback if external LLM fails or returns malformed output
        parsed = fallback_fn()
        res = LLMResult(
            text=parsed.model_dump_json(),
            parsed=parsed,
            provider=f"{provider}->fallback",
            model=model,
            tier=tier,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            latency_ms=0,
        )
        self._record_telemetry(db, case_id, operation, res, success=False, error_message=last_err)
        return parsed, res

    def _call_provider(self, provider: str, model: str, tier: str, system_prompt: str, user_prompt: str) -> tuple[str, int, int]:
        timeout = httpx.Timeout(45.0)
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={settings.gemini_api_key}"
            thinking_budget = 256 if tier == "fast" else 1024
            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "temperature": 0.1,
                    "thinkingConfig": {"thinkingBudget": thinking_budget},
                },
            }
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            usage = data.get("usageMetadata", {})
            return text, int(usage.get("promptTokenCount", 0)), int(usage.get("candidatesTokenCount", 0))

        if provider == "openai":
            url = "https://api.openai.com/v1/chat/completions"
            headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
            payload = {
                "model": model,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            text = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            return text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))

        if provider == "anthropic":
            url = "https://api.anthropic.com/v1/messages"
            headers = {
                "x-api-key": settings.anthropic_api_key,
                "anthropic-version": "2023-06-01",
            }
            payload = {
                "model": model,
                "max_tokens": 2048,
                "temperature": 0.1,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            text = data["content"][0]["text"]
            usage = data.get("usage", {})
            return text, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))

        raise ValueError(f"Unsupported provider: {provider}")

    def _record_telemetry(
        self,
        db: Session,
        case_id: int | None,
        operation: str,
        res: LLMResult,
        *,
        success: bool,
        error_message: str | None = None,
    ) -> None:
        span = TelemetrySpan(
            case_id=case_id,
            operation=operation,
            provider=res.provider,
            model=res.model,
            tier=res.tier,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            cost_usd=res.cost_usd,
            latency_ms=res.latency_ms,
            success=success,
            error_message=error_message,
        )
        db.add(span)
        if case_id is not None:
            case = db.get(Case, case_id)
            if case:
                case.tokens_used += res.input_tokens + res.output_tokens
                case.cost_usd = round(case.cost_usd + res.cost_usd, 6)
        db.commit()


def _strip_code_fences(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    return s


def _estimate_cost(model: str, in_tok: int, out_tok: int) -> float:
    in_rate, out_rate = MODEL_COST_PER_1M.get(model, (0.50, 1.50))
    return round((in_tok * in_rate + out_tok * out_rate) / 1_000_000, 6)


model_router = ModelRouter()
