"""
SENTINEL - Storage & Persistence Engine (SQLite)
Provides persistent storage for real-time routing decisions, user preferences,
daily digests, and feedback loops.
"""

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import config

logger = logging.getLogger("SENTINEL.store")

DB_PATH = config.BASE_DIR / "code" / "sentinel.db"


class StorageEngine:
    """Thread-safe SQLite storage for real-time SENTINEL server."""

    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")  # Better concurrent read/write performance
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            # 1. Decisions table
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id TEXT UNIQUE NOT NULL,
                    user_id TEXT DEFAULT 'user_primary',
                    sender_id TEXT DEFAULT '',
                    sender_name TEXT DEFAULT '',
                    conversation_type TEXT DEFAULT 'personal',
                    raw_text TEXT DEFAULT '',
                    sanitized_text TEXT DEFAULT '',
                    media_type TEXT DEFAULT '',
                    action TEXT NOT NULL,
                    message_type TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    evidence_message_ids TEXT DEFAULT 'none',
                    guardrail_layer TEXT DEFAULT '',
                    latency_ms REAL DEFAULT 0.0,
                    is_read INTEGER DEFAULT 0,
                    in_digest INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

            # 2. User Preferences table
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS preferences (
                    user_id TEXT PRIMARY KEY,
                    dnd_enabled INTEGER DEFAULT 0,
                    dnd_start TEXT DEFAULT '22:00',
                    dnd_end TEXT DEFAULT '07:00',
                    priority_contacts TEXT DEFAULT '[]',
                    muted_senders TEXT DEFAULT '[]',
                    sensitivity TEXT DEFAULT 'standard',
                    digest_schedule TEXT DEFAULT '3x_daily',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

            # 3. Decision Feedback table
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id TEXT NOT NULL,
                    original_action TEXT NOT NULL,
                    corrected_action TEXT NOT NULL,
                    original_type TEXT DEFAULT '',
                    corrected_type TEXT DEFAULT '',
                    user_comment TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

            # Default preferences for default user
            cursor.execute(
                """
                INSERT OR IGNORE INTO preferences (user_id, dnd_enabled, dnd_start, dnd_end, priority_contacts, muted_senders, sensitivity, digest_schedule)
                VALUES ('user_primary', 0, '22:00', '07:00', '[]', '[]', 'standard', '3x_daily')
                """
            )
            conn.commit()
            logger.info(f"StorageEngine initialized database at {self.db_path}")

    def save_decision(self, record: Dict[str, Any]) -> Dict[str, Any]:
        """Saves a routed decision record."""
        in_digest = 1 if record.get("action") == "digest" else 0
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO decisions (
                    message_id, user_id, sender_id, sender_name, conversation_type,
                    raw_text, sanitized_text, media_type, action, message_type,
                    reason, confidence, evidence_message_ids, guardrail_layer,
                    latency_ms, is_read, in_digest, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    action=excluded.action,
                    message_type=excluded.message_type,
                    reason=excluded.reason,
                    confidence=excluded.confidence,
                    evidence_message_ids=excluded.evidence_message_ids,
                    guardrail_layer=excluded.guardrail_layer,
                    latency_ms=excluded.latency_ms,
                    in_digest=excluded.in_digest
                """,
                (
                    record.get("message_id", f"msg_{int(datetime.now().timestamp()*1000)}"),
                    record.get("user_id", "user_primary"),
                    record.get("sender_id", ""),
                    record.get("sender_name", ""),
                    record.get("conversation_type", "personal"),
                    record.get("raw_text", ""),
                    record.get("sanitized_text", ""),
                    record.get("media_type", ""),
                    record.get("action", "digest"),
                    record.get("message_type", "personal"),
                    record.get("reason", ""),
                    float(record.get("confidence", 0.8)),
                    record.get("evidence_message_ids", "none"),
                    record.get("guardrail_layer", ""),
                    float(record.get("latency_ms", 0.0)),
                    in_digest,
                    record.get("created_at", datetime.now(timezone.utc).isoformat()),
                ),
            )
            conn.commit()
            return record

    def get_decision(self, message_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a single decision record by exact message_id (primary key lookup)."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM decisions WHERE message_id = ? LIMIT 1", (message_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_history(
        self,
        limit: int = 50,
        offset: int = 0,
        action: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Returns paginated decision records and total count."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            query = "SELECT * FROM decisions WHERE 1=1"
            count_query = "SELECT COUNT(*) FROM decisions WHERE 1=1"
            params: List[Any] = []
            count_params: List[Any] = []

            if action and action.lower() != "all":
                query += " AND action = ?"
                count_query += " AND action = ?"
                params.append(action.lower())
                count_params.append(action.lower())

            if search and search.strip():
                query += " AND (raw_text LIKE ? OR reason LIKE ? OR sender_name LIKE ? OR sender_id LIKE ? OR message_id LIKE ?)"
                count_query += " AND (raw_text LIKE ? OR reason LIKE ? OR sender_name LIKE ? OR sender_id LIKE ? OR message_id LIKE ?)"
                term = f"%{search.strip()}%"
                params.extend([term] * 5)
                count_params.extend([term] * 5)

            query += " ORDER BY id DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])

            cursor.execute(count_query, count_params)
            total = cursor.fetchone()[0]

            cursor.execute(query, params)
            rows = [dict(r) for r in cursor.fetchall()]
            return rows, total

    def get_digest(self, user_id: str = "user_primary", unread_only: bool = True) -> List[Dict[str, Any]]:
        """Fetches batched digest messages."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            query = "SELECT * FROM decisions WHERE action = 'digest' AND user_id = ?"
            params = [user_id]
            if unread_only:
                query += " AND is_read = 0"
            query += " ORDER BY id DESC"
            cursor.execute(query, params)
            return [dict(r) for r in cursor.fetchall()]

    def mark_digest_read(self, message_ids: Optional[List[str]] = None, user_id: str = "user_primary"):
        """Marks digest messages as read."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            if message_ids:
                placeholders = ",".join("?" for _ in message_ids)
                cursor.execute(
                    f"UPDATE decisions SET is_read = 1 WHERE message_id IN ({placeholders}) AND user_id = ?",
                    message_ids + [user_id],
                )
            else:
                cursor.execute(
                    "UPDATE decisions SET is_read = 1 WHERE action = 'digest' AND user_id = ?",
                    (user_id,),
                )
            conn.commit()

    def get_stats(self) -> Dict[str, Any]:
        """Calculates live analytics and routing statistics."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM decisions")
            total = cursor.fetchone()[0]

            cursor.execute("SELECT action, COUNT(*) FROM decisions GROUP BY action")
            action_counts = {r[0]: r[1] for r in cursor.fetchall()}

            cursor.execute("SELECT message_type, COUNT(*) FROM decisions GROUP BY message_type")
            type_counts = {r[0]: r[1] for r in cursor.fetchall()}

            cursor.execute("SELECT AVG(confidence), AVG(latency_ms) FROM decisions")
            avg_row = cursor.fetchone()
            avg_conf = round(avg_row[0], 3) if avg_row[0] is not None else 0.0
            avg_latency = round(avg_row[1], 1) if avg_row[1] is not None else 0.0

            cursor.execute(
                "SELECT COUNT(*) FROM decisions WHERE guardrail_layer != '' AND guardrail_layer IS NOT NULL"
            )
            guardrail_intercepts = cursor.fetchone()[0]

            cursor.execute(
                "SELECT guardrail_layer, COUNT(*) FROM decisions WHERE guardrail_layer != '' GROUP BY guardrail_layer"
            )
            guardrail_breakdown = {r[0]: r[1] for r in cursor.fetchall()}

            cursor.execute("SELECT COUNT(*) FROM feedback")
            feedback_count = cursor.fetchone()[0]

            return {
                "total_routed": total,
                "notify_count": action_counts.get("notify", 0),
                "digest_count": action_counts.get("digest", 0),
                "mute_count": action_counts.get("mute", 0),
                "scams_blocked": type_counts.get("scam", 0) + type_counts.get("spam", 0),
                "type_breakdown": type_counts,
                "avg_confidence": avg_conf,
                "avg_latency_ms": avg_latency,
                "guardrail_intercepts": guardrail_intercepts,
                "guardrail_breakdown": guardrail_breakdown,
                "feedback_count": feedback_count,
            }

    def get_preferences(self, user_id: str = "user_primary") -> Dict[str, Any]:
        """Retrieves preferences for a user."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM preferences WHERE user_id = ?", (user_id,))
            row = cursor.fetchone()
            if not row:
                return {
                    "user_id": user_id,
                    "dnd_enabled": False,
                    "dnd_start": "22:00",
                    "dnd_end": "07:00",
                    "priority_contacts": [],
                    "muted_senders": [],
                    "sensitivity": "standard",
                    "digest_schedule": "3x_daily",
                }
            d = dict(row)
            d["dnd_enabled"] = bool(d.get("dnd_enabled", 0))
            try:
                d["priority_contacts"] = json.loads(d.get("priority_contacts", "[]"))
            except Exception:
                d["priority_contacts"] = []
            try:
                d["muted_senders"] = json.loads(d.get("muted_senders", "[]"))
            except Exception:
                d["muted_senders"] = []
            return d

    def save_preferences(self, user_id: str, prefs: Dict[str, Any]) -> Dict[str, Any]:
        """Updates user preferences."""
        priority_json = json.dumps(prefs.get("priority_contacts", []))
        muted_json = json.dumps(prefs.get("muted_senders", []))
        dnd_enabled = 1 if prefs.get("dnd_enabled") else 0
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO preferences (
                    user_id, dnd_enabled, dnd_start, dnd_end, priority_contacts,
                    muted_senders, sensitivity, digest_schedule, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET
                    dnd_enabled=excluded.dnd_enabled,
                    dnd_start=excluded.dnd_start,
                    dnd_end=excluded.dnd_end,
                    priority_contacts=excluded.priority_contacts,
                    muted_senders=excluded.muted_senders,
                    sensitivity=excluded.sensitivity,
                    digest_schedule=excluded.digest_schedule,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    user_id,
                    dnd_enabled,
                    prefs.get("dnd_start", "22:00"),
                    prefs.get("dnd_end", "07:00"),
                    priority_json,
                    muted_json,
                    prefs.get("sensitivity", "standard"),
                    prefs.get("digest_schedule", "3x_daily"),
                ),
            )
            conn.commit()
            return self.get_preferences(user_id)

    def save_feedback(self, feedback: Dict[str, Any]) -> Dict[str, Any]:
        """Stores user corrections to feed into future calibration/retraining."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO feedback (
                    message_id, original_action, corrected_action,
                    original_type, corrected_type, user_comment
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    feedback["message_id"],
                    feedback["original_action"],
                    feedback["corrected_action"],
                    feedback.get("original_type", ""),
                    feedback.get("corrected_type", ""),
                    feedback.get("user_comment", ""),
                ),
            )
            # Also update decision table if matching record exists
            cursor.execute(
                """
                UPDATE decisions
                SET action = ?, message_type = coalesce(nullif(?, ''), message_type)
                WHERE message_id = ?
                """,
                (
                    feedback["corrected_action"],
                    feedback.get("corrected_type", ""),
                    feedback["message_id"],
                ),
            )
            conn.commit()
            return feedback


_GLOBAL_STORE = StorageEngine()


def get_store() -> StorageEngine:
    return _GLOBAL_STORE
