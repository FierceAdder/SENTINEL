"""
Unit tests for Data Models & Schemas (models.py, server.py Pydantic schemas).
"""

import pytest
from pydantic import ValidationError
from models import RoutingDecision, CalibrationError, CalibrationAnalysis
from server import SingleRouteRequest, BatchRouteRequest, PreferencesModel, FeedbackModel


def test_routing_decision_valid():
    dec = RoutingDecision(
        message_id="msg_001",
        action="notify",
        message_type="urgent",
        reason="Server outage alert requiring immediate attention",
        confidence=0.92,
        evidence_message_ids="none",
    )
    assert dec.message_id == "msg_001"
    assert dec.action == "notify"
    assert dec.confidence == 0.92


def test_routing_decision_dict_fields():
    dec = RoutingDecision(
        message_id="msg_002",
        action="digest",
        message_type="event",
        reason="Birthday party invitation this weekend",
        confidence=0.85,
        evidence_message_ids="msg_001",
    )
    d = dec.model_dump()
    assert "message_id" in d
    assert "action" in d
    assert "message_type" in d
    assert "reason" in d
    assert "confidence" in d
    assert "evidence_message_ids" in d


def test_single_route_request_defaults():
    req = SingleRouteRequest(message_text="Hello world")
    assert req.user_id == "user_primary"
    assert req.conversation_type == "personal"
    assert req.app_source == "whatsapp"
    assert req.forwarded_count == 0


def test_batch_route_request():
    batch = BatchRouteRequest(
        messages=[
            SingleRouteRequest(message_id="m1", message_text="Test 1"),
            SingleRouteRequest(message_id="m2", message_text="Test 2"),
        ]
    )
    assert len(batch.messages) == 2


def test_preferences_model_validation():
    pref = PreferencesModel(
        user_id="user_123",
        dnd_enabled=True,
        dnd_start="23:00",
        dnd_end="06:30",
        priority_contacts=["Alice", "Bob"],
        muted_senders=["SpamBot"],
    )
    assert pref.dnd_enabled is True
    assert len(pref.priority_contacts) == 2


def test_feedback_model_validation():
    fb = FeedbackModel(
        message_id="msg_100",
        original_action="digest",
        corrected_action="mute",
        corrected_type="scam",
        user_comment="Phishing link",
    )
    assert fb.message_id == "msg_100"
    assert fb.corrected_action == "mute"
