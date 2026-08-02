"""
SENTINEL - Knowledge Builder & Evidence Retrieval Module
Builds structured graph index over all context CSV files and retrieves historical evidence.
"""

import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import config

logger = logging.getLogger("SENTINEL.knowledge")


@dataclass
class UserProfile:
    user_id: str
    dnd_window: str
    opened_30d: int
    replied_30d: int
    dismissed_30d: int
    reported_30d: int


@dataclass
class GroupContext:
    group_id: str
    group_name: str
    group_type: str
    member_count: int
    admin_count: int
    messages_30d: int


@dataclass
class GroupMemberRelation:
    group_id: str
    user_id: str
    role: str
    group_muted: bool
    dismissed_30d: int


@dataclass
class BusinessTrust:
    business_id: str
    display_name: str
    brand_name: str
    category: str
    verified: bool
    official_domain: str
    domain_used: str
    account_age_days: int
    reports_30d: int


@dataclass
class UserBusinessRelation:
    user_id: str
    business_id: str
    why_known: str
    allows_promotions: bool
    activity_count_180d: int
    opened_30d: int
    dismissed_30d: int
    replied_30d: int


@dataclass
class HistoricalMessage:
    message_id: str
    user_id: str
    conversation_type: str
    group_id: str
    business_id: str
    sender_user_id: str
    created_at: str
    message_text: str
    media_type: str
    forwarded_count: int


@dataclass
class MessageEvent:
    user_id: str
    message_id: str
    opened: bool
    replied: bool
    dismissed: bool
    muted: bool
    reported: bool


class KnowledgeStore:
    """In-memory Graph & Behavioral Index for instant evidence matching."""

    def __init__(self, dataset_dir: Path = config.DATASET_DIR):
        self.dataset_dir = dataset_dir

        self.users: Dict[str, UserProfile] = {}
        self.groups: Dict[str, GroupContext] = {}
        self.group_members: Dict[Tuple[str, str], GroupMemberRelation] = {}
        self.businesses: Dict[str, BusinessTrust] = {}
        self.user_business: Dict[Tuple[str, str], UserBusinessRelation] = {}
        self.history: Dict[str, HistoricalMessage] = {}
        self.history_by_user: Dict[str, List[HistoricalMessage]] = {}
        self.events: Dict[Tuple[str, str], MessageEvent] = {}
        self.valid_evidence_ids: Set[str] = set()

        self._load_all()

    def _load_all(self):
        # 1. Users
        with open(config.USERS_CSV, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                u = UserProfile(
                    user_id=r["user_id"],
                    dnd_window=r.get("do_not_disturb_window", ""),
                    opened_30d=int(r.get("messages_opened_30d", 0)),
                    replied_30d=int(r.get("messages_replied_30d", 0)),
                    dismissed_30d=int(r.get("notifications_dismissed_30d", 0)),
                    reported_30d=int(r.get("messages_reported_30d", 0)),
                )
                self.users[u.user_id] = u

        # 2. Groups
        with open(config.GROUPS_CSV, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                g = GroupContext(
                    group_id=r["group_id"],
                    group_name=r.get("group_name", ""),
                    group_type=r.get("group_type", ""),
                    member_count=int(r.get("member_count", 0)),
                    admin_count=int(r.get("admin_count", 0)),
                    messages_30d=int(r.get("messages_30d", 0)),
                )
                self.groups[g.group_id] = g

        # 3. Group Members
        with open(config.GROUP_MEMBERS_CSV, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                gm = GroupMemberRelation(
                    group_id=r["group_id"],
                    user_id=r["user_id"],
                    role=r.get("role", "member"),
                    group_muted=r.get("group_muted_by_user", "0") == "1",
                    dismissed_30d=int(r.get("notifications_dismissed_30d", 0)),
                )
                self.group_members[(gm.group_id, gm.user_id)] = gm

        # 4. Business Accounts
        with open(config.BUSINESS_ACCOUNTS_CSV, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                b = BusinessTrust(
                    business_id=r["business_id"],
                    display_name=r.get("display_name", ""),
                    brand_name=r.get("brand_name", ""),
                    category=r.get("category", ""),
                    verified=r.get("verified", "0") == "1",
                    official_domain=r.get("official_domain", ""),
                    domain_used=r.get("domain_used_by_sender", ""),
                    account_age_days=int(r.get("account_age_days", 0)),
                    reports_30d=int(r.get("user_reports_30d", 0)),
                )
                self.businesses[b.business_id] = b

        # 5. User Business History
        with open(config.USER_BUSINESS_HISTORY_CSV, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                ub = UserBusinessRelation(
                    user_id=r["user_id"],
                    business_id=r["business_id"],
                    why_known=r.get("why_user_knows_account", ""),
                    allows_promotions=r.get("allows_promotions", "0") == "1",
                    activity_count_180d=int(r.get("activity_count_180d", 0)),
                    opened_30d=int(r.get("messages_opened_30d", 0)),
                    dismissed_30d=int(r.get("messages_dismissed_30d", 0)),
                    replied_30d=int(r.get("messages_replied_30d", 0)),
                )
                self.user_business[(ub.user_id, ub.business_id)] = ub

        # 6. Message History
        with open(config.MESSAGE_HISTORY_CSV, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                hm = HistoricalMessage(
                    message_id=r["message_id"],
                    user_id=r["user_id"],
                    conversation_type=r.get("conversation_type", ""),
                    group_id=r.get("group_id", ""),
                    business_id=r.get("business_id", ""),
                    sender_user_id=r.get("sender_user_id", ""),
                    created_at=r.get("created_at", ""),
                    message_text=r.get("message_text", ""),
                    media_type=r.get("media_type", ""),
                    forwarded_count=int(r.get("forwarded_count", 0)),
                )
                self.history[hm.message_id] = hm
                self.valid_evidence_ids.add(hm.message_id)
                self.history_by_user.setdefault(hm.user_id, []).append(hm)

        # 7. Message Events
        with open(config.MESSAGE_EVENTS_CSV, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                ev = MessageEvent(
                    user_id=r["user_id"],
                    message_id=r["message_id"],
                    opened=r.get("message_opened", "0") == "1",
                    replied=r.get("message_replied", "0") == "1",
                    dismissed=r.get("notification_dismissed", "0") == "1",
                    muted=r.get("muted_after_message", "0") == "1",
                    reported=r.get("message_reported", "0") == "1",
                )
                self.events[(ev.user_id, ev.message_id)] = ev

        logger.info(
            f"KnowledgeStore loaded: {len(self.users)} users, {len(self.groups)} groups, "
            f"{len(self.businesses)} businesses, {len(self.history)} historical msgs."
        )

    def find_evidence_message_ids(self, msg: dict) -> str:
        """Retrieves most relevant evidence message IDs for incoming message."""
        user_id = msg["user_id"]
        conv_type = msg["conversation_type"]
        group_id = msg.get("group_id", "")
        business_id = msg.get("business_id", "")
        sender_id = msg.get("sender_user_id", "")

        user_msgs = self.history_by_user.get(user_id, [])
        matches = []

        for hm in user_msgs:
            score = 0
            if conv_type == "group" and group_id and hm.group_id == group_id:
                score += 3
                if sender_id and hm.sender_user_id == sender_id:
                    score += 4
            elif conv_type == "business" and business_id and hm.business_id == business_id:
                score += 5
            elif conv_type == "personal" and sender_id and hm.sender_user_id == sender_id:
                score += 5

            if score > 0:
                matches.append((score, hm.message_id))

        if not matches:
            return "none"

        matches.sort(key=lambda x: x[0], reverse=True)
        top_ids = [m[1] for m in matches[:2]]
        return ";".join(top_ids)
