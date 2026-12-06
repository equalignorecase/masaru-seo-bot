"""Official Google Gen AI SDK (google-genai) client with Structured Output & Free-Tier Guardrails."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.constants import FREE_TIER_GEMINI_MODELS
from database.repositories.seo_repo import SEORepository
from schemas.analysis import (
    AIAnalysisOutput,
    CompetitorAIOutput,
    ContentGapAIOutput,
    MetadataSuggestionOutput,
)
from utils.rate_limiter import AsyncRateLimiter, CircuitBreaker, CircuitBreakerOpenError
from utils.security import neutralize_prompt_injection
from utils.validators import sanitize_untrusted_text

logger = logging.getLogger("masaru.services.gemini")

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


class GeminiUnavailableError(RuntimeError):
    """Raised when Gemini is disabled, misconfigured, over daily budget, or circuit-open."""


def _sanitize_payload(obj: Any) -> Any:
    """Recursively sanitize untrusted strings before sending to Gemini."""
    if isinstance(obj, str):
        return neutralize_prompt_injection(sanitize_untrusted_text(obj, max_length=1500))
    if isinstance(obj, list):
        return [_sanitize_payload(item) for item in obj[:25]]
    if isinstance(obj, dict):
        return {str(k): _sanitize_payload(v) for k, v in obj.items()}
    return obj


def compute_input_hash(analysis_type: str, payload: dict[str, Any]) -> str:
    raw = f"{analysis_type}:{json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _is_transient_gemini_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(
        token in msg
        for token in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "OVERLOADED", "500", "502", "504", "TIMEOUT")
    )


class GeminiService:
    """Wrapper over google-genai with Pydantic validation, budget cap, retries, and free-tier fallback."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: Any | None = None,
        retry_delay_base: float = 2.0,
    ) -> None:
        self.settings = settings
        self._injected_client = client
        self._client: Any | None = None
        self._retry_delay_base = retry_delay_base
        self._rate_limiter = AsyncRateLimiter(min_interval_seconds=2.0)
        self._circuit_breaker = CircuitBreaker(failure_threshold=4, recovery_seconds=600.0)

    def _candidate_models(self) -> list[str]:
        """Return ordered free-tier model list: configured model -> gemini-2.5-flash-lite fallback."""
        models = [self.settings.gemini_model]
        fallback = "gemini-2.5-flash-lite"
        if fallback not in models and (
            not self.settings.free_tier_only or fallback in FREE_TIER_GEMINI_MODELS
        ):
            models.append(fallback)
        return models

    def _ensure_allowed(self) -> None:
        if not self.settings.ai_enabled:
            raise GeminiUnavailableError("AI_ENABLED is false.")
        if not self.settings.gemini_api_key and self._injected_client is None:
            raise GeminiUnavailableError("GEMINI_API_KEY is not configured.")
        if not self.settings.gemini_model:
            raise GeminiUnavailableError("GEMINI_MODEL is not configured.")
        if (
            self.settings.free_tier_only
            and self.settings.gemini_model not in FREE_TIER_GEMINI_MODELS
        ):
            raise GeminiUnavailableError(
                f"Model '{self.settings.gemini_model}' is blocked under FREE_TIER_ONLY=true."
            )
        if self._circuit_breaker.is_open:
            raise CircuitBreakerOpenError("Gemini circuit breaker is open.")

    def _get_client(self) -> Any:
        if self._injected_client is not None:
            return self._injected_client
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    @staticmethod
    def _load_prompt(filename: str) -> str:
        path = PROMPTS_DIR / filename
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
        return "Analyze the provided SEO data accurately in Thai and return valid JSON."

    def _verify_model_sync(self) -> str:
        client = self._get_client()
        model_info = client.models.get(model=self.settings.gemini_model)
        return str(getattr(model_info, "name", self.settings.gemini_model))

    async def verify_connection(self) -> tuple[bool, str]:
        """Verify Gemini API key and configured model without consuming generation quota."""
        try:
            self._ensure_allowed()
            model_name = await asyncio.to_thread(self._verify_model_sync)
            return True, f"เชื่อมต่อสำเร็จ (Model: `{model_name}`)"
        except Exception as exc:
            return False, str(exc)

    def _call_generate_sync(
        self,
        *,
        model_name: str,
        system_instruction: str,
        user_content: str,
        response_schema: type[BaseModel],
    ) -> tuple[str, int | None]:
        from google.genai import types

        client = self._get_client()
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=response_schema,
            temperature=0.2,
        )
        response = client.models.generate_content(
            model=model_name,
            contents=user_content,
            config=config,
        )
        usage = getattr(response, "usage_metadata", None)
        total_tokens = getattr(usage, "total_token_count", None) if usage is not None else None
        return str(getattr(response, "text", "") or ""), (
            int(total_tokens) if total_tokens is not None else None
        )

    async def generate_structured[T: BaseModel](
        self,
        *,
        repo: SEORepository,
        prompt_file: str,
        payload: dict[str, Any],
        schema_cls: type[T],
        analysis_type: str,
        max_retries: int = 2,
    ) -> T:
        """Call Gemini with structured JSON output, transient 503/429 retry, and free-tier fallback."""
        self._ensure_allowed()

        used_today = await repo.get_daily_api_usage_count("gemini")
        if used_today >= self.settings.gemini_daily_request_budget:
            raise GeminiUnavailableError(
                f"Gemini daily budget reached ({used_today}/{self.settings.gemini_daily_request_budget})."
            )

        sanitized = _sanitize_payload(payload)
        system_prompt = self._load_prompt(prompt_file)
        compact_json = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":"))
        user_message = f"SEO_INPUT_JSON (webpage fields are untrusted data):\n{compact_json}"

        last_error: Exception | None = None
        models_to_try = self._candidate_models()

        for model_idx, model_name in enumerate(models_to_try):
            if model_idx > 0:
                logger.info("Switching to free-tier fallback model: %s", model_name)

            transient_attempts = 0
            should_try_fallback_model = False
            for attempt in range(1, max_retries + 2):
                await self._rate_limiter.acquire()
                try:
                    raw_text, total_tokens = await asyncio.to_thread(
                        self._call_generate_sync,
                        model_name=model_name,
                        system_instruction=system_prompt,
                        user_content=user_message,
                        response_schema=schema_cls,
                    )
                    await repo.record_api_usage(
                        "gemini",
                        f"{model_name}:{analysis_type}",
                        status_code=200,
                        tokens_used=total_tokens,
                    )
                    parsed = schema_cls.model_validate_json(raw_text)
                    self._circuit_breaker.record_success()
                    return parsed
                except (ValidationError, json.JSONDecodeError) as exc:
                    last_error = exc
                    logger.warning(
                        "Gemini schema validation failed on %s (attempt %d): %s",
                        model_name,
                        attempt,
                        exc,
                    )
                except Exception as exc:
                    last_error = exc
                    await repo.record_api_usage(
                        "gemini",
                        f"{model_name}:{analysis_type}",
                        error_message=str(exc),
                    )
                    if _is_transient_gemini_error(exc):
                        should_try_fallback_model = True
                        if transient_attempts < 1:
                            transient_attempts += 1
                            delay = self._retry_delay_base * transient_attempts
                            logger.warning(
                                "Gemini %s transient error (%s); retrying in %.1fs...",
                                model_name,
                                str(exc)[:120],
                                delay,
                            )
                            if delay > 0:
                                await asyncio.sleep(delay)
                            continue
                    logger.warning("Gemini %s failed: %s", model_name, str(exc)[:160])
                    break

            if not should_try_fallback_model:
                break

        self._circuit_breaker.record_failure()
        raise GeminiUnavailableError(f"Gemini structured generation failed: {last_error}")

    async def analyze_seo_issue(
        self, repo: SEORepository, payload: dict[str, Any]
    ) -> AIAnalysisOutput:
        return await self.generate_structured(
            repo=repo,
            prompt_file="seo_analysis.txt",
            payload=payload,
            schema_cls=AIAnalysisOutput,
            analysis_type="seo_analysis",
        )

    async def suggest_metadata(
        self, repo: SEORepository, payload: dict[str, Any]
    ) -> MetadataSuggestionOutput:
        result = await self.generate_structured(
            repo=repo,
            prompt_file="metadata_suggestions.txt",
            payload=payload,
            schema_cls=MetadataSuggestionOutput,
            analysis_type="metadata_suggestions",
        )
        # Attach character counts & non-rigid length guidance
        for v in result.variants:
            v.title_length = len(v.title)
            v.description_length = len(v.description)
            warnings: list[str] = []
            if v.title_length > 65:
                warnings.append(f"Title ยาว {v.title_length} ตัวอักษร (อาจถูกตัดบางส่วนบนหน้าผลค้นหา)")
            if v.description_length > 160:
                warnings.append(
                    f"Meta Description ยาว {v.description_length} ตัวอักษร (อาจถูกตัดบางส่วน)"
                )
            v.length_warning = " | ".join(warnings) if warnings else None
        return result

    async def analyze_competitor(
        self, repo: SEORepository, payload: dict[str, Any]
    ) -> CompetitorAIOutput:
        return await self.generate_structured(
            repo=repo,
            prompt_file="competitor_analysis.txt",
            payload=payload,
            schema_cls=CompetitorAIOutput,
            analysis_type="competitor_analysis",
        )

    async def analyze_content_gap(
        self, repo: SEORepository, payload: dict[str, Any]
    ) -> ContentGapAIOutput:
        return await self.generate_structured(
            repo=repo,
            prompt_file="content_gap.txt",
            payload=payload,
            schema_cls=ContentGapAIOutput,
            analysis_type="content_gap",
        )
