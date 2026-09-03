"""
Integration tests for FastAPI Server REST & WebSocket API endpoints (server.py).
"""

import pytest
from fastapi.testclient import TestClient
from server import app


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


def test_api_static_dashboard_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "SENTINEL" in response.text or "text/html" in response.headers.get("content-type", "")
