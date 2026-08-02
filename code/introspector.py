"""
SENTINEL - Introspection & Cross-Decision Consistency Module
Analyzes Decision Journal entries across all routed messages to catch and fix inconsistencies.
"""

import logging
from typing import Any, Dict, List, Set

from models import RoutingDecision

logger = logging.getLogger("SENTINEL.introspector")


class DecisionIntrospector:
    """Introspects Decision Journal for cross-decision consistency."""

    def introspect(self, decisions: List[RoutingDecision]) -> List[RoutingDecision]:
        """Analyzes decisions for contradictions and returns cleaned decision list."""
        if not decisions:
            return decisions

        type_groups: Dict[str, List[RoutingDecision]] = {}
        for d in decisions:
            type_groups.setdefault(d.message_type, []).append(d)

        flagged_count = 0
        refined_decisions = []

        for d in decisions:
            if d.message_type in ("scam", "spam") and d.action != "mute":
                logger.warning(
                    f"Introspection override for {d.message_id}: {d.message_type} must be action=mute (was {d.action})"
                )
                d.action = "mute"
                d.reason = f"Security risk override: {d.message_type} content must be muted."
                d.confidence = max(d.confidence, 0.85)
                flagged_count += 1

            if d.message_type == "urgent" and d.action == "mute":
                logger.warning(
                    f"Introspection override for {d.message_id}: urgent message cannot be action=mute (adjusting to digest)"
                )
                d.action = "digest"
                d.confidence = 0.81
                flagged_count += 1

            if not d.evidence_message_ids:
                d.evidence_message_ids = "none"

            refined_decisions.append(d)

        logger.info(
            f"Introspection complete: checked {len(decisions)} decisions, "
            f"applied {flagged_count} consistency fixes."
        )

        return refined_decisions
