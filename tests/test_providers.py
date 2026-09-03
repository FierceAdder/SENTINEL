"""
Unit tests for LLM Providers & Fallback Engine (providers.py).
"""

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
