"""Unified LLM provider abstraction for Google Gemini with version, budget, timeout, and failure telemetry."""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types

from app.config.settings import Settings, assess_model_lifecycle

logger = logging.getLogger(__name__)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _reject_non_finite(_: str) -> Any:
    raise ValueError("Non-finite JSON number")


class GeminiProvider:
    """
    Reusable wrapper around the Google GenAI SDK.

    All agents call LLMs through this single provider, which enforces:
    - explicit model pinning (no silent fallback to substitute models)
    - strict JSON decoding in json_mode
    - call and cost budgets, explicit HTTP timeout, and structured failure attribution
    - returned model_version telemetry for reproducibility
    """

    def __init__(self, settings: Settings):
        self._settings = settings
        self._client: Optional[genai.Client] = None
        self.enabled = False
        self.calls_made: int = 0
        self.estimated_cost_usd: float = 0.0
        self.call_log: List[Dict[str, Any]] = []

        if settings.gemini_api_key:
            timeout_ms = max(1000, int(settings.llm_timeout_seconds * 1000))
            self._client = genai.Client(
                api_key=settings.gemini_api_key,
                http_options=types.HttpOptions(
                    timeout=timeout_ms,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
            self.enabled = True
            logger.info("GeminiProvider initialised (model=%s)", settings.default_model)
        else:
            logger.warning("GeminiProvider disabled — no GEMINI_API_KEY")

    def close(self) -> None:
        if self._client is not None:
            self._client.close()

    def telemetry_summary(self) -> Dict[str, Any]:
        failures = Counter(
            entry["failure_category"]
            for entry in self.call_log
            if entry.get("failure_category")
        )
        returned_versions = sorted(
            {
                entry["returned_model_version"]
                for entry in self.call_log
                if entry.get("returned_model_version")
            }
        )
        return {
            "requested_default_model": self._settings.default_model,
            "lifecycle": assess_model_lifecycle(self._settings.default_model),
            "allow_fallback_model": self._settings.allow_fallback_model,
            "calls_made": self.calls_made,
            "max_calls": self._settings.llm_max_calls,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "max_cost_usd": self._settings.llm_max_cost_usd,
            "returned_model_versions": returned_versions,
            "failure_counts": dict(failures),
            "fallback_calls": sum(1 for e in self.call_log if e.get("fallback_used")),
        }

    def _record(
        self,
        *,
        requested_model: str,
        returned_model_version: str | None,
        fallback_used: bool,
        latency_ms: float,
        status: str,
        failure_category: str | None = None,
    ) -> None:
        self.call_log.append(
            {
                "requested_model": requested_model,
                "returned_model_version": returned_model_version,
                "fallback_used": fallback_used,
                "latency_ms": round(latency_ms, 2),
                "status": status,
                "failure_category": failure_category,
            }
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        json_mode: bool = False,
        temperature: float = 0.2,
        use_fallback: bool = False,
    ) -> Dict[str, Any]:
        """
        Send a prompt to Gemini and return the response.

        Silent fallback is forbidden: fallback_model is only called when
        settings.allow_fallback_model is True AND use_fallback is True.
        """
        requested_model = (
            self._settings.fallback_model if use_fallback else self._settings.default_model
        )
        if not self.enabled:
            self._record(
                requested_model=requested_model,
                returned_model_version=None,
                fallback_used=use_fallback,
                latency_ms=0.0,
                status="error",
                failure_category="missing_credentials",
            )
            return {
                "error": "LLM provider not configured — set GEMINI_API_KEY",
                "failure_category": "missing_credentials",
                "requested_model": requested_model,
            }

        if use_fallback and not self._settings.allow_fallback_model:
            self._record(
                requested_model=requested_model,
                returned_model_version=None,
                fallback_used=True,
                latency_ms=0.0,
                status="error",
                failure_category="fallback_disallowed",
            )
            return {
                "error": "Fallback model substitution is disabled (allow_fallback_model=False)",
                "failure_category": "fallback_disallowed",
                "requested_model": requested_model,
            }

        next_cost = self.estimated_cost_usd + self._settings.llm_estimated_cost_per_call_usd
        if (
            self.calls_made >= self._settings.llm_max_calls
            or next_cost > self._settings.llm_max_cost_usd + 1e-12
        ):
            self._record(
                requested_model=requested_model,
                returned_model_version=None,
                fallback_used=use_fallback,
                latency_ms=0.0,
                status="error",
                failure_category="budget_exceeded",
            )
            return {
                "error": "LLM call or cost budget exceeded",
                "failure_category": "budget_exceeded",
                "requested_model": requested_model,
            }

        start = time.perf_counter()
        self.calls_made += 1
        self.estimated_cost_usd = next_cost

        try:
            config = types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=temperature,
            )
            if json_mode:
                config.response_mime_type = "application/json"

            response = self._client.models.generate_content(
                model=requested_model,
                contents=user_prompt,
                config=config,
            )
            latency_ms = (time.perf_counter() - start) * 1000
            returned_version = getattr(response, "model_version", None)
            content = response.text
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Empty model response")

            if json_mode:
                parsed = json.loads(
                    content,
                    object_pairs_hook=_unique_object,
                    parse_constant=_reject_non_finite,
                )
                if not isinstance(parsed, dict):
                    raise ValueError("Expected JSON object")
                json.dumps(parsed, allow_nan=False)
                self._record(
                    requested_model=requested_model,
                    returned_model_version=returned_version,
                    fallback_used=use_fallback,
                    latency_ms=latency_ms,
                    status="ok",
                )
                return parsed

            self._record(
                requested_model=requested_model,
                returned_model_version=returned_version,
                fallback_used=use_fallback,
                latency_ms=latency_ms,
                status="ok",
            )
            return {"text": content}

        except (json.JSONDecodeError, ValueError) as exc:
            latency_ms = (time.perf_counter() - start) * 1000
            logger.error("Structured output error from model %s: %s", requested_model, type(exc).__name__)
            self._record(
                requested_model=requested_model,
                returned_model_version=None,
                fallback_used=use_fallback,
                latency_ms=latency_ms,
                status="error",
                failure_category="json_decode_error",
            )
            return {
                "error": f"JSON decode error ({type(exc).__name__})",
                "failure_category": "json_decode_error",
                "requested_model": requested_model,
            }

        except TimeoutError as exc:
            latency_ms = (time.perf_counter() - start) * 1000
            logger.error("Gemini timeout (model=%s): %s", requested_model, type(exc).__name__)
            self._record(
                requested_model=requested_model,
                returned_model_version=None,
                fallback_used=use_fallback,
                latency_ms=latency_ms,
                status="error",
                failure_category="timeout",
            )
            return {
                "error": f"Timeout ({type(exc).__name__})",
                "failure_category": "timeout",
                "requested_model": requested_model,
            }

        except Exception as exc:
            latency_ms = (time.perf_counter() - start) * 1000
            logger.error("Gemini call failed (model=%s): %s", requested_model, type(exc).__name__)
            self._record(
                requested_model=requested_model,
                returned_model_version=None,
                fallback_used=use_fallback,
                latency_ms=latency_ms,
                status="error",
                failure_category="provider_error",
            )
            return {
                "error": f"Provider error ({type(exc).__name__})",
                "failure_category": "provider_error",
                "requested_model": requested_model,
            }
