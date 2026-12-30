"""
Unit tests for StorageEngine & SQLite Persistence Layer.
"""

import pytest
from datetime import datetime, timezone
from store import StorageEngine


def test_store_initialization(test_store):
    assert test_store.db_path.exists()
    # Check default preferences created
    prefs = test_store.get_preferences("user_primary")
    assert prefs["dnd_enabled"] == 0
    assert prefs["digest_schedule"] == "3x_daily"


def test_store_save_and_get_decision(test_store):
    rec = {
        "message_id": "msg_test_001",
        "user_id": "user_primary",
        "sender_id": "+14155550100",
        "sender_name": "Test User",
        "conversation_type": "personal",
        "raw_text": "Need this urgent update",
        "sanitized_text": "Need this urgent update",
        "media_type": "",
        "action": "notify",
        "message_type": "urgent",
        "reason": "Production urgent update",
        "confidence": 0.94,
        "evidence_message_ids": "none",
        "guardrail_layer": "",
        "latency_ms": 1.5,
    }
    saved = test_store.save_decision(rec)
    assert saved["message_id"] == "msg_test_001"

    # Fetch by primary key
    fetched = test_store.get_decision("msg_test_001")
    assert fetched is not None
    assert fetched["message_id"] == "msg_test_001"
    assert fetched["action"] == "notify"
    assert fetched["confidence"] == 0.94


def test_store_history_pagination_and_filter(test_store):
    # Insert multiple items
    for i in range(15):
        test_store.save_decision({
            "message_id": f"msg_batch_{i}",
            "action": "notify" if i % 2 == 0 else "digest",
            "message_type": "personal",
            "raw_text": f"Message text number {i}",
            "reason": f"Reason {i}",
            "confidence": 0.85,
        })

    # Test limit and offset
    items, total = test_store.get_history(limit=5, offset=0)
    assert total == 15
    assert len(items) == 5

    # Test action filter
    notify_items, notify_total = test_store.get_history(action="notify")
    assert notify_total == 8
    assert all(r["action"] == "notify" for r in notify_items)

    # Test search filter
    search_items, search_total = test_store.get_history(search="number 10")
    assert search_total == 1
    assert search_items[0]["message_id"] == "msg_batch_10"

    # Search also matches the sender's display name
    test_store.save_decision({
        "message_id": "msg_named",
        "sender_id": "+14155550100",
        "sender_name": "Priya",
        "action": "digest",
        "message_type": "personal",
        "raw_text": "See you later",
        "reason": "Casual",
        "confidence": 0.85,
    })
    named_items, named_total = test_store.get_history(search="priya")
    assert named_total == 1
    assert named_items[0]["message_id"] == "msg_named"


def test_store_digest_management(test_store):
    test_store.save_decision({
        "message_id": "digest_msg_1",
        "user_id": "user_primary",
        "action": "digest",
        "message_type": "personal",
        "raw_text": "Non-urgent morning greeting",
        "reason": "Casual greeting",
        "confidence": 0.80,
    })

    digest = test_store.get_digest("user_primary", unread_only=True)
    assert len(digest) == 1
    assert digest[0]["message_id"] == "digest_msg_1"

    # Mark as read
    test_store.mark_digest_read(message_ids=["digest_msg_1"], user_id="user_primary")
    unread_after = test_store.get_digest("user_primary", unread_only=True)
    assert len(unread_after) == 0


def test_store_preferences_crud(test_store):
    updated = test_store.save_preferences("user_test", {
        "dnd_enabled": True,
        "dnd_start": "22:30",
        "dnd_end": "08:00",
        "priority_contacts": ["Lead Architect"],
        "muted_senders": ["Promotional Channel"],
        "sensitivity": "deep_focus",
        "digest_schedule": "2x_daily",
    })
    assert updated["dnd_enabled"] == 1
    assert "Lead Architect" in updated["priority_contacts"]

    # Retrieve again
    retrieved = test_store.get_preferences("user_test")
    assert retrieved["sensitivity"] == "deep_focus"
    assert "Promotional Channel" in retrieved["muted_senders"]


def test_store_analytics_stats(test_store):
    test_store.save_decision({
        "message_id": "stat_1",
        "action": "mute",
        "message_type": "scam",
        "raw_text": "Phishing OTP link",
        "reason": "Scam OTP",
        "confidence": 0.95,
        "guardrail_layer": "L2_ML_SCAM",
        "latency_ms": 2.1,
    })

    stats = test_store.get_stats()
    assert stats["total_routed"] >= 1
    assert stats["mute_count"] >= 1
    assert stats["guardrail_intercepts"] >= 1
    assert "L2_ML_SCAM" in stats["guardrail_breakdown"]
