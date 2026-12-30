"""
Integration tests for FastAPI Server REST & WebSocket API endpoints (server.py).
"""

import pytest
from fastapi.testclient import TestClient
from models import RoutingDecision
from server import app, state


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_api_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "components" in data
    assert data["components"]["sqlite_store"] is True


def test_api_route_single(client):
    payload = {
        "message_id": "api_msg_001",
        "user_id": "user_api_test",
        "sender_name": "Alert System",
        "conversation_type": "personal",
        "message_text": "High CPU utilization detected on worker node.",
    }
    response = client.post("/api/route", json=payload)
    assert response.status_code == 200
    res = response.json()
    assert res["message_id"] == "api_msg_001"
    assert res["action"] in {"notify", "digest", "mute"}
    assert "confidence" in res
    assert "latency_ms" in res


def test_api_preferences_flow(client):
    user_id = "user_pref_test"
    
    # 1. Update preferences
    pref_payload = {
        "user_id": user_id,
        "dnd_enabled": True,
        "dnd_start": "23:00",
        "dnd_end": "06:00",
        "priority_contacts": ["CTO"],
        "muted_senders": ["Promotions Bot"],
        "sensitivity": "balanced",
        "digest_schedule": "3x_daily",
    }
    put_res = client.put("/api/preferences", json=pref_payload)
    assert put_res.status_code == 200
    assert put_res.json()["status"] == "success"

    # 2. Get preferences
    get_res = client.get(f"/api/preferences?user_id={user_id}")
    assert get_res.status_code == 200
    data = get_res.json()
    assert data["dnd_enabled"] == 1
    assert "CTO" in data["priority_contacts"]


def test_api_route_batch_error_isolation(client):
    batch_payload = {
        "messages": [
            {"message_id": "b_valid_1", "message_text": "First batch notification"},
            {"message_id": "b_valid_2", "message_text": "Second batch notification"},
        ]
    }
    response = client.post("/api/route/batch", json=batch_payload)
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert len(data["decisions"]) == 2
    assert len(data["errors"]) == 0


def test_api_history_and_stats(client):
    # Route a message first
    client.post("/api/route", json={"message_id": "hist_test_msg", "message_text": "History check text"})

    # Check history
    hist_res = client.get("/api/history?limit=10")
    assert hist_res.status_code == 200
    hist_data = hist_res.json()
    assert hist_data["total"] >= 1
    assert len(hist_data["items"]) >= 1

    # Check stats
    stats_res = client.get("/api/stats")
    assert stats_res.status_code == 200
    stats_data = stats_res.json()
    assert "uptime_seconds" in stats_data
    assert "database_stats" in stats_data


def test_api_static_pages_served(client):
    for path, script in (("/", "landing.js"), ("/how-it-works", "pipeline.js"), ("/dashboard", "app.js")):
        response = client.get(path)
        assert response.status_code == 200
        assert script in response.text
    assert client.get("/static/pipeline.css").headers["cache-control"] == "no-cache"


def test_api_digest_read_marks_only_given_ids(client):
    user_id = "user_digest_read_test"
    for i in (1, 2):
        state.db.save_decision({
            "message_id": f"digest_read_{i}",
            "user_id": user_id,
            "action": "digest",
            "message_type": "personal",
            "raw_text": "Later",
            "reason": "Casual",
            "confidence": 0.8,
        })

    res = client.post(f"/api/digest/read?user_id={user_id}", json=["digest_read_1"])
    assert res.status_code == 200

    items = client.get(f"/api/digest?user_id={user_id}").json()["items"]
    assert [i["message_id"] for i in items] == ["digest_read_2"]


@pytest.mark.parametrize(
    "sensitivity, model_action, message_type, extra_prefs, expected",
    [
        ("strict", "notify", "personal", {}, "digest"),
        ("strict", "notify", "urgent", {}, "notify"),
        ("strict", "notify", "personal", {"priority_contacts": ["Mom"]}, "notify"),
        ("relaxed", "digest", "personal", {}, "notify"),
        ("relaxed", "digest", "business_update", {}, "digest"),
        ("relaxed", "digest", "personal", {"dnd_enabled": True, "dnd_start": "00:00", "dnd_end": "23:59"}, "digest"),
        ("relaxed", "mute", "scam", {}, "mute"),
        ("standard", "notify", "personal", {}, "notify"),
        ("standard", "digest", "personal", {}, "digest"),
    ],
)
def test_api_sensitivity_applied(client, monkeypatch, sensitivity, model_action, message_type, extra_prefs, expected):
    user_id = "user_sensitivity_test"
    prefs = {"user_id": user_id, "sensitivity": sensitivity, **extra_prefs}
    assert client.put("/api/preferences", json=prefs).status_code == 200

    def fake_route(msg, prompt, language="en"):
        return RoutingDecision(
            message_id=msg["message_id"],
            action=model_action,
            message_type=message_type,
            reason="Test decision",
            confidence=0.85,
            evidence_message_ids="none",
            alternatives_considered="",
            conflicting_signals="",
        )

    monkeypatch.setattr(state.router, "route_message", fake_route)
    payload = {"message_id": "sens_msg", "user_id": user_id, "sender_name": "Mom", "message_text": "Dinner tonight?"}
    assert client.post("/api/route", json=payload).json()["action"] == expected
