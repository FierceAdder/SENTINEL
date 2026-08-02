"""
SENTINEL - Swappable LLM Provider Module
Supports Google Gemini, OpenAI, Anthropic, and deterministic Rule-based Fallback.
Handles API quota limits and rate-limiting gracefully.
"""

from abc import ABC, abstractmethod
import logging
import time
from typing import Optional, Type, TypeVar
from pydantic import BaseModel

import config
from models import RoutingDecision

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger("SENTINEL.providers")

# ── Global audit counters ────────────────────────────────────────────────────
_stats: dict = {"llm_success": 0, "llm_fallback": 0, "llm_error": 0}


def get_provider_stats() -> dict:
    """Return a copy of the current LLM vs Fallback call statistics."""
    return dict(_stats)


class LLMProvider(ABC):
    """Abstract LLM Provider Base Class."""

    @abstractmethod
    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
    ) -> T:
        """Generates a structured Pydantic response from system and user prompts."""
        pass


class GeminiProvider(LLMProvider):
    """Google Gemini Provider with rate-limit and quota fallback handling."""

    def __init__(self, api_key: str = "", model_name: str = ""):
        self.api_key = api_key or config.GEMINI_API_KEY
        self.model_name = model_name or config.MODEL_NAME
        self.client = None
        self.fallback = FallbackProvider()
        self._init_client()

    def _init_client(self):
        if not self.api_key:
            logger.warning("GEMINI_API_KEY not provided. Fallback will be used.")
            return
        try:
            import instructor
            from google import genai

            raw_client = genai.Client(api_key=self.api_key)
            self.client = instructor.from_genai(
                client=raw_client,
                mode=instructor.Mode.GENAI_JSON,
            )
            logger.info(f"Initialized Gemini Provider with model: '{self.model_name}' using Instructor")
        except Exception as e:
            logger.warning(f"Failed to initialize Gemini Client: {e}")

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
    ) -> T:
        if not self.client:
            return self.fallback.generate_structured(system_prompt, user_prompt, response_model)

        full_prompt = f"{system_prompt}\n\nUSER INPUT:\n{user_prompt}"

        # Rate limit retry loop for free tier (5 RPM limit = 12s per request)
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                if config.RATE_LIMIT_DELAY > 0:
                    time.sleep(config.RATE_LIMIT_DELAY)

                response = self.client.chat.completions.create(
                    model=self.model_name,
                    response_model=response_model,
                    messages=[{"role": "user", "content": full_prompt}],
                )
                _stats["llm_success"] += 1
                logger.debug(f"[LLM ✓] #{_stats['llm_success']} success via {self.model_name}")
                return response
            except Exception as e:
                err_msg = str(e)
                if ("RESOURCE_EXHAUSTED" in err_msg or "429" in err_msg or "quota" in err_msg.lower()) and attempt < max_attempts:
                    retry_wait = 15.0 * attempt
                    logger.warning(
                        f"Gemini API rate limit (429) on attempt {attempt}/{max_attempts}. Waiting {retry_wait}s for RPM reset..."
                    )
                    time.sleep(retry_wait)
                else:
                    _stats["llm_error"] += 1
                    logger.warning(
                        f"[LLM ✗] Gemini call failed for {self.model_name}: {err_msg[:80]}. Using FallbackProvider."
                    )
                    _stats["llm_fallback"] += 1
                    return self.fallback.generate_structured(system_prompt, user_prompt, response_model)

        _stats["llm_fallback"] += 1
        return self.fallback.generate_structured(system_prompt, user_prompt, response_model)


class OpenAIProvider(LLMProvider):
    """OpenAI Provider."""

    def __init__(self, api_key: str = "", model_name: str = ""):
        self.api_key = api_key or config.OPENAI_API_KEY
        self.model_name = model_name or "gpt-4o"
        self.client = None
        self.fallback = FallbackProvider()
        self._init_client()

    def _init_client(self):
        if not self.api_key:
            return
        try:
            import instructor
            from openai import OpenAI

            raw_client = OpenAI(api_key=self.api_key)
            self.client = instructor.from_openai(raw_client)
        except Exception as e:
            logger.warning(f"Failed to init OpenAI client: {e}")

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
    ) -> T:
        if not self.client:
            return self.fallback.generate_structured(system_prompt, user_prompt, response_model)
        try:
            return self.client.chat.completions.create(
                model=self.model_name,
                response_model=response_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
        except Exception as e:
            logger.warning(f"OpenAI call failed: {e}. Using FallbackProvider.")
            return self.fallback.generate_structured(system_prompt, user_prompt, response_model)


class FallbackProvider(LLMProvider):
    """Deterministic rule-based fallback provider when API calls fail or quota is reached."""

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
    ) -> T:
        if response_model == RoutingDecision:
            prompt_lower = user_prompt.lower()

            action = "digest"
            message_type = "personal"
            reason = "Standard non-urgent message batched for summary."
            confidence = 0.80
            evidence = "none"

            if "scam" in prompt_lower or "otp" in prompt_lower or "verify" in prompt_lower:
                action = "mute"
                message_type = "scam"
                reason = "Message contains high-risk verification or login request."
                confidence = 0.87
            elif "urgent" in prompt_lower or "call me" in prompt_lower or "immediately" in prompt_lower:
                action = "notify"
                message_type = "urgent"
                reason = "Message indicates direct time-sensitive user action."
                confidence = 0.88
            elif "forwarded" in prompt_lower or "blessings" in prompt_lower:
                action = "mute"
                message_type = "greeting"
                reason = "Repeated forwarded message or casual greeting."
                confidence = 0.84

            msg_id_match = [line for line in user_prompt.split("\n") if "message_id:" in line]
            msg_id = msg_id_match[0].split(":")[-1].strip() if msg_id_match else "msg_unknown"

            return RoutingDecision(
                message_id=msg_id,
                action=action,  # type: ignore
                message_type=message_type,  # type: ignore
                reason=reason,
                confidence=confidence,
                evidence_message_ids=evidence,
                alternatives_considered="Evaluated by rule-based heuristic fallback.",
                conflicting_signals="",
            )  # type: ignore
        else:
            return response_model()


def get_provider(provider_name: Optional[str] = None) -> LLMProvider:
    name = (provider_name or config.PROVIDER).lower()

    if name == "gemini" and config.GEMINI_API_KEY:
        try:
            return GeminiProvider()
        except Exception as e:
            logger.warning(f"Falling back from Gemini to FallbackProvider: {e}")

    elif name == "openai" and config.OPENAI_API_KEY:
        try:
            return OpenAIProvider()
        except Exception as e:
            logger.warning(f"Falling back from OpenAI to FallbackProvider: {e}")

    logger.info("Selected FallbackProvider (Rule-based / Offline Mode)")
    return FallbackProvider()
