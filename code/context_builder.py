"""
SENTINEL - Context Assembly & Compression Module
Assembles sanitized multimodal context packets and applies Headroom token compression safely.
"""

import json
import logging
from typing import Any, Dict, Optional

import config
from knowledge_builder import KnowledgeStore
from language import detect_language
from media_processor import MediaProcessor
from prism import sanitize

logger = logging.getLogger("SENTINEL.context")

try:
    import headroom

    _HAS_HEADROOM = True
except ImportError:
    _HAS_HEADROOM = False


class ContextBuilder:
    """Assembles and compresses message context packets."""

    def __init__(self, store: KnowledgeStore, media_processor: MediaProcessor):
        self.store = store
        self.media_processor = media_processor

    def build_context(self, msg: dict) -> Dict[str, Any]:
        """Assembles sanitized context for an incoming message."""
        msg_id = msg["message_id"]
        user_id = msg["user_id"]
        conv_type = msg["conversation_type"]
        group_id = msg.get("group_id", "")
        business_id = msg.get("business_id", "")
        sender_id = msg.get("sender_user_id", "")
        created_at = msg.get("created_at", "")
        raw_text = msg.get("message_text", "")
        media_type = msg.get("media_type", "")
        media_id = msg.get("media_id", "")
        forwarded_count = int(msg.get("forwarded_count", 0))

        # 1. Sanitize raw text via PRISM
        sanitized_res = sanitize(raw_text)
        language = detect_language(raw_text)

        # 2. Extract media content if present
        media_description = "None"
        if media_type == "image" and media_id:
            rel_path = f"media/images/{media_id}.jpg"
            media_res = self.media_processor.process_image(media_id, rel_path)
            media_description = media_res.description
        elif media_type == "voice" and media_id:
            rel_path = f"media/audio/{media_id}.mp3"
            media_res = self.media_processor.process_voice_note(media_id, rel_path)
            media_description = media_res.description
            if media_res.language:
                language = media_res.language

        # 3. User Profile Context
        u_prof = self.store.users.get(user_id)
        user_context = {}
        if u_prof:
            user_context = {
                "dnd_window": u_prof.dnd_window,
                "opened_30d": u_prof.opened_30d,
                "replied_30d": u_prof.replied_30d,
                "dismissed_30d": u_prof.dismissed_30d,
                "reported_30d": u_prof.reported_30d,
            }

        # 4. Group Context
        group_context = {}
        if conv_type == "group" and group_id:
            g = self.store.groups.get(group_id)
            gm = self.store.group_members.get((group_id, user_id))
            if g:
                group_context = {
                    "group_name": g.group_name,
                    "group_type": g.group_type,
                    "member_count": g.member_count,
                    "messages_30d": g.messages_30d,
                    "user_role": gm.role if gm else "member",
                    "group_muted_by_user": gm.group_muted if gm else False,
                }

        # 5. Business Context
        business_context = {}
        if conv_type == "business" and business_id:
            b = self.store.businesses.get(business_id)
            ub = self.store.user_business.get((user_id, business_id))
            if b:
                business_context = {
                    "display_name": b.display_name,
                    "brand_name": b.brand_name,
                    "category": b.category,
                    "verified": b.verified,
                    "domain_match": b.official_domain == b.domain_used,
                    "user_relationship": ub.why_known if ub else "unknown",
                    "allows_promotions": ub.allows_promotions if ub else True,
                    "recent_activity_count": ub.activity_count_180d if ub else 0,
                }

        # 6. Evidence IDs
        evidence_ids = self.store.find_evidence_message_ids(msg)

        # Assemble full packet
        packet = {
            "message_id": msg_id,
            "user_id": user_id,
            "conversation_type": conv_type,
            "created_at": created_at,
            "sanitized_text": sanitized_res.sanitized_text,
            "language": language,
            "media_type": media_type,
            "media_description": media_description,
            "forwarded_count": forwarded_count,
            "user_context": user_context,
            "group_context": group_context,
            "business_context": business_context,
            "evidence_message_ids": evidence_ids,
        }

        return packet

    def format_prompt(self, packet: Dict[str, Any]) -> str:
        """Formats the context packet as a clean prompt string."""
        json_str = json.dumps(packet, indent=2)

        if config.HEADROOM_ENABLED and _HAS_HEADROOM:
            try:
                # If headroom provides string compression or object, extract string safely
                res = headroom.compress([{"role": "user", "content": json_str}])
                if hasattr(res, "content"):
                    return str(res.content)
                elif hasattr(res, "text"):
                    return str(res.text)
                elif isinstance(res, str):
                    return res
            except Exception as e:
                logger.debug(f"Headroom compression fallback: {e}")

        return json_str
