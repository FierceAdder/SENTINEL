"""
SENTINEL - Swappable LLM Provider Module
Supports Google Gemini, OpenAI, Anthropic, and deterministic Rule-based Fallback.
Handles API quota limits and rate-limiting gracefully.
"""

from abc import ABC, abstractmethod
import json
import logging
import re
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


# ── Offline rules ────────────────────────────────────────────────────────────
# They read the message and its context fields, never the raw prompt: field names
# such as "forwarded_count" would otherwise match as if the sender had typed them.
_SECRET = r"(?:otp|password|passcode|cvv|upi pin|pin number|login code|verification code|\d[- ]?digit code)"
_ASK = r"(?:send|share|confirm|verify|reply|enter|tell|give|batao|bata do|bhejo|daalo)"
_ASKS_FOR_SECRET = re.compile(rf"\b{_ASK}\b.{{0,40}}\b{_SECRET}\b|\b{_SECRET}\b.{{0,25}}\b{_ASK}\b", re.I | re.S)
_SECRET_WARNING = re.compile(r"\b(?:never|do not|don['’]t)\b.{0,30}\b(?:ask|share|send|give|tell)\b", re.I | re.S)
_SHORT_LINK = re.compile(r"\b(?:bit\.ly|tinyurl\.com|t\.co|goo\.gl|cutt\.ly|is\.gd|rb\.gy)/", re.I)
_ACCOUNT_CHECK = re.compile(r"\b(?:account|verify|verification|kyc|password|login)\b", re.I)
_NOT_URGENT = re.compile(
    r"\b(?:nothing|not|isn['’]t) (?:\w+ )?urgent\b|\bno (?:rush|hurry|pressure)\b|\bno need to (?:reply|respond)\b"
    r"|\bwhen(?:ever)? (?:you(?:['’]re| are| get)?|u|it(?:['’]s| is)?) ?(?:get time|free|time|convenient)\b",
    re.I,
)
_URGENT = re.compile(
    r"\b(?:urgent(?:ly)?|emergency|immediately|asap|right now|outage|ambulance|jaldi|turant)\b"
    r"|\b(?:call|come|join|reply|respond)\b.{0,20}\bnow\b"
    r"|\b\d+ ?min(?:ute)?s?\b.{0,15}\b(?:left|max|early|late)\b|\b(?:in|within) \d+ ?min(?:ute)?s?\b",
    re.I | re.S,
)
_PROMOTION = re.compile(r"\b(?:\d+% off|discounts?|coupon|cashback|offers?|sale|selling|for sale|deals?|limited time|subscribe)\b", re.I)
_GREETING = re.compile(r"\b(?:good (?:morning|night|evening)|happy (?:birthday|diwali|new year)|blessings|blessed|good vibes)\b", re.I)
_SERVICE_UPDATE = re.compile(
    r"\b(?:order|deliver(?:y|ed)|shipped|packed|booking|ticket|appointment|prescription|report|claim|pickup|bill|invoice|payment|refund|due)\b", re.I
)


def _parse_packet(prompt: str) -> dict:
    """Reads the context packet; anything that isn't one is treated as plain message text."""
    try:
        packet = json.loads(prompt)
        if isinstance(packet, dict):
            return packet
    except ValueError:
        pass
    match = re.match(r"message_id:\s*(\S+)\s*", prompt)
    if match:
        return {"message_id": match.group(1), "sanitized_text": prompt[match.end():]}
    return {"sanitized_text": prompt}


def _offline_decision(packet: dict) -> tuple:
    """Returns (action, message_type, reason, confidence) from simple, ordered rules."""
    text = packet.get("sanitized_text") or ""
    media = packet.get("media_description") or ""
    if "'" in media:  # only the words read from the image or voice note, not our description of it
        text = f"{text} {media.split(chr(39), 1)[1]}"
    group = packet.get("group_context") or {}
    business = packet.get("business_context") or {}
    relationship = business.get("user_relationship", "unknown")
    not_urgent = bool(_NOT_URGENT.search(text))
    urgent = bool(_URGENT.search(text)) and not not_urgent

    if _ASKS_FOR_SECRET.search(text) and not _SECRET_WARNING.search(text):
        return "mute", "scam", "Asks for a password or one-time code.", 0.87
    if business and not business.get("verified"):
        return "mute", "spam", "Comes from an unverified business.", 0.84
    if _SHORT_LINK.search(text) and _ACCOUNT_CHECK.search(text):
        return "mute", "scam", "Asks you to check an account through a shortened link.", 0.87
    if int(packet.get("forwarded_count") or 0) >= 5:
        if urgent:
            return "digest", "forward", "A forwarded message that sounds urgent, so it isn't muted.", 0.80
        return "mute", "forward", "Forwarded many times and not written for you.", 0.84
    if business:
        if _PROMOTION.search(text) or "opted_out" in relationship:
            if business.get("allows_promotions"):
                return "digest", "promotion", "A promotion from a business you allow offers from.", 0.80
            return "mute", "promotion", "A promotion you haven't agreed to receive.", 0.84
        if relationship != "unknown" and business.get("domain_match") and _SERVICE_UPDATE.search(text):
            return "notify", "business_update", "An update from a verified business you deal with.", 0.86
        return "digest", "business_update", "A business message with nothing to act on now.", 0.80
    if urgent:
        return "notify", "urgent", "Needs your attention soon.", 0.88
    user_id = packet.get("user_id")
    if user_id and f"@{user_id}" in text and not not_urgent:
        return "notify", "personal", "Someone in the group mentioned you directly.", 0.86
    if group.get("group_muted_by_user"):
        return "mute", "forward", "From a group you muted, and not urgent.", 0.84
    if _PROMOTION.search(text):
        return "digest", "promotion", "An offer that can wait.", 0.80
    if _GREETING.search(text):
        return "digest", "greeting", "A greeting with nothing to answer.", 0.80
    return "digest", "personal", "Nothing suggests this can't wait.", 0.80


class FallbackProvider(LLMProvider):
    """Deterministic rule-based fallback provider when API calls fail or quota is reached."""

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
    ) -> T:
        if response_model == RoutingDecision:
            packet = _parse_packet(user_prompt)
            action, message_type, reason, confidence = _offline_decision(packet)

            msg_id = packet.get("message_id") or "msg_unknown"

            return RoutingDecision(
                message_id=msg_id,
                action=action,  # type: ignore
                message_type=message_type,  # type: ignore
                reason=reason,
                confidence=confidence,
                evidence_message_ids="none",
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
