"""
Unit tests for LLM Providers & Fallback Engine (providers.py).
"""

import json

import pytest
from providers import (
    LLMProvider,
    FallbackProvider,
    get_provider,
    get_provider_stats,
)
from models import RoutingDecision


def test_fallback_provider_routing():
    provider = FallbackProvider()
    prompt = "message_id: test_prov_1\nUser wants to know if they can get code review"
    decision = provider.generate_structured("System prompt", prompt, RoutingDecision)
    assert isinstance(decision, RoutingDecision)
    assert decision.action in {"notify", "digest", "mute"}
    assert 0.5 <= decision.confidence <= 1.0


def test_fallback_provider_heuristics():
    provider = FallbackProvider()
    
    # Urgent text
    prompt_urgent = "message_id: u1\nUrgent: Production outage! Call me immediately"
    d_urgent = provider.generate_structured("System prompt", prompt_urgent, RoutingDecision)
    assert d_urgent.action == "notify"
    assert d_urgent.message_type == "urgent"

    # Scam OTP text
    prompt_scam = "message_id: s1\nYour bank account is locked. Verify OTP immediately."
    d_scam = provider.generate_structured("System prompt", prompt_scam, RoutingDecision)
    assert d_scam.action == "mute"
    assert d_scam.message_type == "scam"


def test_get_provider_factory():
    provider = get_provider("fallback")
    assert isinstance(provider, FallbackProvider)


def test_provider_stats_retrieval():
    stats = get_provider_stats()
    assert isinstance(stats, dict)
    assert "llm_success" in stats
    assert "llm_fallback" in stats


def _packet(text, **context):
    return json.dumps({
        "message_id": "p1",
        "user_id": "u_1",
        "sanitized_text": text,
        "media_description": "None",
        "forwarded_count": 0,
        "user_context": {"reported_30d": 2},
        **context,
    })


BANK = {"verified": True, "domain_match": True, "user_relationship": "active_account", "allows_promotions": False}


@pytest.mark.parametrize(
    "text, context, action, message_type",
    [
        # Field names such as forwarded_count must not count as message text
        ("Want to grab lunch on Friday?", {}, "digest", "personal"),
        ("The server room is flooding, call me now", {}, "notify", "urgent"),
        ("Reached home. Nothing urgent, call me when free", {}, "digest", "personal"),
        ("Reply with the 6 digit login code you received", {}, "mute", "scam"),
        ("Jaldi OTP batao", {}, "mute", "scam"),
        ("We never ask you to share your OTP", {"business_context": BANK}, "digest", "business_update"),
        ("Your order has been shipped", {"business_context": BANK}, "notify", "business_update"),
        ("Flat 50% off today", {"business_context": BANK}, "mute", "promotion"),
        ("Flat 50% off today", {"business_context": {**BANK, "allows_promotions": True}}, "digest", "promotion"),
        ("You are pre-approved", {"business_context": {**BANK, "verified": False}}, "mute", "spam"),
        ("Drink warm water every hour", {"forwarded_count": 11}, "mute", "forward"),
        ("Tanker leaves in 15 mins, collect now", {"forwarded_count": 6}, "digest", "forward"),
        ("Open bit.ly/verify-x and complete the account check", {}, "mute", "scam"),
        ("Photos are up", {"group_context": {"group_muted_by_user": True}}, "mute", "forward"),
        ("@u_1 the appointment moved to 6", {"group_context": {"group_muted_by_user": True}}, "notify", "personal"),
        ("@u_1 does Sunday still work?", {"group_context": {"group_muted_by_user": False}}, "notify", "personal"),
        ("", {"media_description": "Voice note (9s, lang=en): 'Please call now, we are at the clinic.'"}, "notify", "urgent"),
    ],
)
def test_offline_rules_read_the_message(text, context, action, message_type):
    decision = FallbackProvider().generate_structured("System prompt", _packet(text, **context), RoutingDecision)
    assert (decision.action, decision.message_type) == (action, message_type)
    assert decision.message_id == "p1"
