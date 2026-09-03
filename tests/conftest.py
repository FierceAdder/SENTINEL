"""
SENTINEL - Test Suite Fixtures & Configuration
"""

import os
import sys
import tempfile
from pathlib import Path
import pytest

# Ensure code directory is in sys.path
CODE_DIR = Path(__file__).resolve().parent.parent / "code"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

import config
from store import StorageEngine
from guardrails import GuardrailsEngine, LightweightMLGuardrail
from prism import PRISM
from models import RoutingDecision
from providers import FallbackProvider


@pytest.fixture
def temp_db_path():
    """Provides a temporary SQLite database file for testing."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        path = Path(f.name)
    yield path
    if path.exists():
        path.unlink()


@pytest.fixture
def test_store(temp_db_path):
    """Provides an isolated StorageEngine instance connected to a temporary DB."""
    return StorageEngine(db_path=temp_db_path)


@pytest.fixture
def prism_sanitizer():
    """Provides a fresh PRISM instance."""
    return PRISM()


@pytest.fixture
def ml_guardrail():
    """Provides a fresh LightweightMLGuardrail instance."""
    return LightweightMLGuardrail()


@pytest.fixture
def guardrails_engine():
    """Provides a GuardrailsEngine with empty valid historical message set."""
    return GuardrailsEngine(valid_historical_message_ids={"msg_001", "msg_002", "msg_003"})


@pytest.fixture
def mock_provider():
    """Provides a FallbackProvider for deterministic routing test execution."""
    return FallbackProvider()


@pytest.fixture
def sample_message():
    """Provides a standard sample message dictionary."""
    return {
        "message_id": "test_msg_100",
        "user_id": "user_primary",
        "sender_user_id": "sender_42",
        "conversation_type": "personal",
        "created_at": "2026-08-26T10:00:00Z",
        "message_text": "Hey, can you review the pull request when you get a chance?",
        "media_type": "",
        "media_id": "",
        "forwarded_count": 0,
    }
