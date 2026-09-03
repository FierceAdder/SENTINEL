"""
Unit tests for PRISM Privacy & PII Sanitization Engine.
"""

import time
import pytest
from prism import PRISM, sanitize


def test_prism_empty_or_none():
    prism = PRISM()
    res = prism.sanitize_text("")
    assert res.sanitized_text == ""
    assert res.original_length == 0
    assert len(res.redaction_counts) == 0


def test_prism_email_redaction():
    text = "Please reach out to support@acmebank.com for confirmation."
    res = sanitize(text)
    assert "support@acmebank.com" not in res.sanitized_text
    assert "[EMAIL_1]" in res.sanitized_text
    assert res.redaction_counts.get("EMAIL") == 1


def test_prism_phone_redaction():
    text = "Call me at +91 98765 43210 or 415-555-0199 as soon as possible."
    res = sanitize(text)
    assert "+91 98765 43210" not in res.sanitized_text
    assert "415-555-0199" not in res.sanitized_text
    assert "[PHONE_" in res.sanitized_text


def test_prism_otp_redaction():
    text = "Your OTP is 984512. Do not share your OTP code 984512 with anyone."
    res = sanitize(text)
    assert "984512" not in res.sanitized_text
    assert "[OTP_CODE]" in res.sanitized_text
    assert res.redaction_counts.get("OTP_CODE") >= 1


def test_prism_aadhaar_and_pan():
    text = "Verify Aadhaar: 1234 5678 9012 and PAN card ABCDE1234F."
    res = sanitize(text)
    assert "1234 5678 9012" not in res.sanitized_text
    assert "ABCDE1234F" not in res.sanitized_text
    assert "[AADHAAR_1]" in res.sanitized_text
    assert "[PAN_1]" in res.sanitized_text


def test_prism_financial_amounts():
    text = "You received ₹ 5,000.50 via UPI. Balance is Rs. 12,400."
    res = sanitize(text)
    assert "₹ 5,000.50" not in res.sanitized_text
    assert "[AMOUNT_" in res.sanitized_text


def test_prism_sensitive_url():
    text = "Click to login: https://auth.bank.com/verify?token=secret12345&session=xyz"
    res = sanitize(text)
    assert "token=secret12345" not in res.sanitized_text
    assert "[SENSITIVE_URL]" in res.sanitized_text


def test_prism_performance():
    text = "Your verification OTP is 449210 for transaction of ₹ 2,500.00. Contact support@pay.com or +919988776655."
    start = time.perf_counter()
    for _ in range(100):
        sanitize(text)
    duration = (time.perf_counter() - start) / 100
    assert duration < 0.005, f"Sanitization should take < 5ms per message, took {duration*1000:.2f}ms"
