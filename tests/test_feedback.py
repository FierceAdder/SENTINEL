"""
Unit tests for FeedbackEngine & Online Retraining Flywheel.
"""

import pytest
from feedback import FeedbackEngine
from guardrails import GuardrailsEngine
from router import RouterEngine
from providers import FallbackProvider


@pytest.fixture
def feedback_setup(test_store):
    guardrails = GuardrailsEngine(valid_historical_message_ids=set())
    provider = FallbackProvider()
    router = RouterEngine(provider, guardrails)
    engine = FeedbackEngine(test_store, guardrails, router)
    return engine, test_store, router, guardrails


def test_feedback_ingestion_and_retraining(feedback_setup):
    engine, store, router, guardrails = feedback_setup

    # Save initial decision in DB
    msg_id = "fb_test_001"
    store.save_decision({
        "message_id": msg_id,
        "user_id": "user_primary",
        "sender_name": "Electricity Board Fake",
        "raw_text": "Electricity will be disconnected at 8pm. Call this phone number immediately.",
        "action": "digest",
        "message_type": "personal",
        "reason": "Normal message",
        "confidence": 0.75,
    })

    # User submits correction: this was actually a scam
    payload = {
        "message_id": msg_id,
        "original_action": "digest",
        "corrected_action": "mute",
        "corrected_type": "scam",
        "user_comment": "Urgent bill phishing scam",
    }

    result = engine.process_feedback(payload)
    assert result["status"] == "success"
    assert result["retrain_status"] == "retrained_as_scam"
    assert result["model_iteration"] >= 1

    # Check meta-rules updated in Router
    assert len(router.meta_rules) > 0
    assert any("frequently corrects" in r.rule for r in router.meta_rules)


def test_feedback_contact_auto_adaptation(feedback_setup):
    engine, store, router, guardrails = feedback_setup

    # Repeat corrections for the same sender
    sender = "Urgent Client Lead"
    for i in range(2):
        msg_id = f"lead_msg_{i}"
        store.save_decision({
            "message_id": msg_id,
            "user_id": "user_vip_test",
            "sender_name": sender,
            "raw_text": f"Project update note {i}",
            "action": "digest",
            "message_type": "personal",
            "reason": "Digest",
            "confidence": 0.8,
        })
        engine.process_feedback({
            "message_id": msg_id,
            "original_action": "digest",
            "corrected_action": "notify",
            "user_comment": "This client is important",
        })

    # Verify sender was auto-promoted to VIP Priority Contacts in preferences
    prefs = store.get_preferences("user_vip_test")
    assert sender in prefs.get("priority_contacts", [])
