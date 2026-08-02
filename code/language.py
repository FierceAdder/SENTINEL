"""
SENTINEL - Multilingual Language Detection Module
Offline language detection using lingua-py with regex heuristics for Hinglish.
"""

import re
from typing import Optional

try:
    from lingua import Language, LanguageDetectorBuilder

    _LINGUA_BUILDER = LanguageDetectorBuilder.from_languages(
        Language.ENGLISH, Language.HINDI
    ).with_minimum_relative_distance(0.1)
    _LINGUA_DETECTOR = _LINGUA_BUILDER.build()
    _HAS_LINGUA = True
except ImportError:
    _HAS_LINGUA = False

# Common Hinglish words/patterns
_HINGLISH_KEYWORDS = re.compile(
    r"\b(hai|hain|ka|ki|ke|ko|se|me|mein|nahi|nhi|karo|kya|aur|bhi|toh|wala|abhi|aapka|tumhara|bahut|bohot|jaldi|yaar|bhai|didi|arre|accha|theek|paise|paisa|rupay|bhejdo|batao|dekho|chalo|zaroor|hoga|jayega|karenge|milega|sabko|bhagwan|bhala|ho|gaya|kar|dena|bol|rahe|hu|dekh|lena)\b",
    re.IGNORECASE,
)


class LanguageDetector:
    """Detects message language (en, hi, hinglish, unknown)."""

    def detect(self, text: str) -> str:
        if not text or not text.strip():
            return "unknown"

        hinglish_matches = len(_HINGLISH_KEYWORDS.findall(text))
        total_words = len(text.split())

        # If significant Hinglish vocabulary is present
        if hinglish_matches >= 2 or (
            total_words > 0 and (hinglish_matches / total_words) >= 0.15
        ):
            return "hinglish"

        if _HAS_LINGUA:
            try:
                lang = _LINGUA_DETECTOR.detect_language_of(text)
                if lang == Language.HINDI:
                    return "hi"
                elif lang == Language.ENGLISH:
                    return "en"
            except Exception:
                pass

        # Fallback heuristic
        if hinglish_matches >= 1:
            return "hinglish"

        return "en"


_DETECTOR_INSTANCE = LanguageDetector()


def detect_language(text: str) -> str:
    return _DETECTOR_INSTANCE.detect(text)
