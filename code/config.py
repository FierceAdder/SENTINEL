"""
SENTINEL - Configuration Module
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Workspace Root & Data Paths
BASE_DIR = Path(__file__).resolve().parent.parent
DATASET_DIR = BASE_DIR / "dataset"
MEDIA_DIR = DATASET_DIR / "media"
CACHE_DIR = BASE_DIR / "code" / ".cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Load environment variables from .env or code/.env (override=True ensures settings in .env take precedence)
load_dotenv(BASE_DIR / ".env", override=True)
load_dotenv(BASE_DIR / "code" / ".env", override=True)

# SQLite database (kept out of git)
DB_PATH = Path(os.getenv("SENTINEL_DB_PATH", BASE_DIR / "code" / "sentinel.db"))

# Files
MESSAGES_CSV = DATASET_DIR / "messages.csv"
SAMPLE_MESSAGES_CSV = DATASET_DIR / "sample_messages.csv"
USERS_CSV = DATASET_DIR / "users.csv"
GROUPS_CSV = DATASET_DIR / "groups.csv"
GROUP_MEMBERS_CSV = DATASET_DIR / "group_members.csv"
BUSINESS_ACCOUNTS_CSV = DATASET_DIR / "business_accounts.csv"
USER_BUSINESS_HISTORY_CSV = DATASET_DIR / "user_business_history.csv"
MESSAGE_HISTORY_CSV = DATASET_DIR / "message_history.csv"
MESSAGE_EVENTS_CSV = DATASET_DIR / "message_events.csv"
IMAGES_CSV = DATASET_DIR / "images.csv"
VOICE_NOTES_CSV = DATASET_DIR / "voice_notes.csv"
DAILY_SUMMARY_CSV = DATASET_DIR / "daily_notification_summary.csv"
OUTPUT_CSV = DATASET_DIR / "output.csv"

# LLM Provider Configuration
PROVIDER = os.getenv("LLM_PROVIDER", "gemini").lower()
MODEL_NAME = os.getenv("LLM_MODEL", "gemini-3.1-flash-lite")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", ""))
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

# Rate Limit Throttling (Default 1.5 seconds between calls for ~3 min total run time)
# Set to 0.0 for paid tier keys
RATE_LIMIT_DELAY = float(os.getenv("RATE_LIMIT_DELAY", "1.5"))

# Privacy & Security Config
PRISM_ENABLED = True
LOCAL_OCR_ENABLED = True
LOCAL_ASR_ENABLED = True

# Intelligence & Pipeline Flags
ENABLE_LIGHTRAG = True
ENABLE_INSTRUCTOR = True
ENABLE_LANGUAGE_DETECTION = True
ENABLE_SELF_CALIBRATION = True
ENABLE_INTROSPECTION = True
CACHE_MEDIA_RESULTS = True

# Guardrail & Calibration Thresholds
MIN_CONFIDENCE_THRESHOLD = 0.5
HIGH_CONFIDENCE_NOTIFY = 0.87
HIGH_CONFIDENCE_MUTE = 0.85
NORMAL_CONFIDENCE_DIGEST = 0.81

# Allowed Enums
ALLOWED_ACTIONS = {"notify", "digest", "mute"}
ALLOWED_MESSAGE_TYPES = {
    "personal",
    "urgent",
    "event",
    "payment",
    "business_update",
    "promotion",
    "greeting",
    "forward",
    "spam",
    "scam",
    "unknown",
}
