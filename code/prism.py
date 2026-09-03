"""
SENTINEL - PRISM Privacy Layer (Privacy-Respecting Information Sanitization Module)
Local-only PII detection and redaction engine.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple


@dataclass
class SanitizedResult:
    original_length: int
    sanitized_text: str
    redaction_counts: Dict[str, int] = field(default_factory=dict)
    redaction_map: List[Tuple[str, str]] = field(default_factory=list)


class PRISM:
    """Local PII Detection and Redaction Engine."""

    def __init__(self):
        # Regex patterns for sensitive PII (supports US, International, and Indian 5+5 mobile numbers)
        self.phone_pattern = re.compile(
            r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3,5}\)?[-.\s]?\d{3,5}[-.\s]?\d{4}|\d{5}[-.\s]?\d{5})\b"
        )
        self.email_pattern = re.compile(
            r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
        )
        self.aadhaar_pattern = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")
        self.pan_pattern = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]{1}\b")

        # OTP / Password digit pattern (redact actual numbers while keeping semantic context)
        self.otp_value_pattern = re.compile(
            r"\b(?:OTP|otp|code|PIN|pin|password|passcode)\b(?:\s+(?:is|:|=|code)?\s*|\s+)(\d{4,8})\b",
            re.IGNORECASE,
        )
        self.digit_code_pattern = re.compile(
            r"\b(\d{4,8})\s+(?:digit|digit login|login code|verification code)\b",
            re.IGNORECASE,
        )

        # Financial values (Rs / ₹ / INR)
        self.money_pattern = re.compile(
            r"(?:₹|Rs\.?|INR)\s*[\d,]+(?:\.\d{2})?(?:/-)?|\b[\d,]+\s*(?:rupees|INR)\b",
            re.IGNORECASE,
        )

        # Sensitive URLs containing parameters or non-official domains
        self.sensitive_url_params = re.compile(
            r"(https?://\S+?(?:\?|&)(?:token|key|code|auth|session)=\S+)",
            re.IGNORECASE,
        )

    def sanitize_text(self, text: str) -> SanitizedResult:
        """Redacts PII tokens from text locally without sending values to external services."""
        if not text:
            return SanitizedResult(original_length=0, sanitized_text="")

        counts: Dict[str, int] = {}
        redaction_map: List[Tuple[str, str]] = []
        sanitized = text

        # 1. Redact OTP digits
        def replace_otp(match):
            val = match.group(1)
            counts["OTP_CODE"] = counts.get("OTP_CODE", 0) + 1
            redaction_map.append((val, "[OTP_CODE]"))
            return match.group(0).replace(val, "[OTP_CODE]")

        sanitized = self.otp_value_pattern.sub(replace_otp, sanitized)

        # 2. Redact Aadhaar (12-digit number - must be checked before 10-digit phone)
        aadhaars = self.aadhaar_pattern.findall(sanitized)
        for idx, aadh in enumerate(set(aadhaars)):
            token = f"[AADHAAR_{idx+1}]"
            sanitized = sanitized.replace(aadh, token)
            counts["AADHAAR"] = counts.get("AADHAAR", 0) + 1
            redaction_map.append((aadh, token))

        # 3. Redact PAN (5 letters + 4 digits + 1 letter)
        pans = self.pan_pattern.findall(sanitized)
        for idx, pan in enumerate(set(pans)):
            token = f"[PAN_{idx+1}]"
            sanitized = sanitized.replace(pan, token)
            counts["PAN"] = counts.get("PAN", 0) + 1
            redaction_map.append((pan, token))

        # 4. Redact Emails
        emails = self.email_pattern.findall(sanitized)
        for idx, email in enumerate(set(emails)):
            token = f"[EMAIL_{idx+1}]"
            sanitized = sanitized.replace(email, token)
            counts["EMAIL"] = counts.get("EMAIL", 0) + 1
            redaction_map.append((email, token))

        # 5. Redact Phone numbers (10 digits)
        phones = self.phone_pattern.findall(sanitized)
        for idx, phone in enumerate(set(phones)):
            # Avoid replacing short digits or false positives
            if len(re.sub(r"\D", "", phone)) >= 10:
                token = f"[PHONE_{idx+1}]"
                sanitized = sanitized.replace(phone, token)
                counts["PHONE"] = counts.get("PHONE", 0) + 1
                redaction_map.append((phone, token))

        # 6. Redact Money amounts
        money_matches = self.money_pattern.findall(sanitized)
        for idx, m in enumerate(set(money_matches)):
            token = f"[AMOUNT_{idx+1}]"
            sanitized = sanitized.replace(m, token)
            counts["AMOUNT"] = counts.get("AMOUNT", 0) + 1
            redaction_map.append((m, token))

        # 7. Redact Sensitive URL params
        sanitized = self.sensitive_url_params.sub("[SENSITIVE_URL]", sanitized)

        return SanitizedResult(
            original_length=len(text),
            sanitized_text=sanitized,
            redaction_counts=counts,
            redaction_map=redaction_map,
        )


_PRISM_INSTANCE = PRISM()


def sanitize(text: str) -> SanitizedResult:
    return _PRISM_INSTANCE.sanitize_text(text)
