"""
SENTINEL - Active Feedback Loop & Online Retraining Engine
Ingests real-time user corrections, retrains the lightweight ML Guardrail in-memory,
updates dynamic meta-rules in the Router, and auto-adapts user focus preferences.
"""

import logging
from collections import Counter
from typing import Any, Dict, List, Optional

from calibrator import WeightedRule
from guardrails import GuardrailsEngine
from router import RouterEngine
from store import StorageEngine

logger = logging.getLogger("SENTINEL.feedback")


class FeedbackEngine:
    """Active reinforcement and retraining engine for SENTINEL."""

    def __init__(
        self,
        db: StorageEngine,
        guardrails: GuardrailsEngine,
        router: RouterEngine,
    ):
        self.db = db
        self.guardrails = guardrails
        self.router = router
        self.feedback_history: List[Dict[str, Any]] = []

    def process_feedback(self, feedback_payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Processes a user decision correction:
        1. Saves feedback record to SQLite.
        2. Retrains ML Guardrail model if correction is scam/injection/benign.
        3. Generates updated weighted meta-rules and injects into RouterEngine.
        4. Adjusts user focus preferences if sender affinity changes.
        """
        msg_id = feedback_payload["message_id"]
        orig_action = feedback_payload["original_action"]
        corr_action = feedback_payload["corrected_action"]
        corr_type = feedback_payload.get("corrected_type", "")
        comment = feedback_payload.get("user_comment", "")

        # 1. Fetch original decision details from DB — use direct primary-key lookup
        original_msg = self.db.get_decision(msg_id) or {}
        raw_text = original_msg.get("raw_text", "")
        sender_name = original_msg.get("sender_name", "") or original_msg.get("sender_id", "")
        user_id = original_msg.get("user_id", "user_primary")

        # 2. Persist to SQLite
        saved_fb = self.db.save_feedback(feedback_payload)
        self.feedback_history.append({
            **feedback_payload,
            "raw_text": raw_text,
            "sender_name": sender_name,
            "user_id": user_id,
        })

        retrain_status = "none"

        # 3. Active ML Retraining
        if raw_text:
            if corr_action == "mute" and (corr_type == "scam" or "scam" in comment.lower() or "otp" in raw_text.lower()):
                # User marked as scam that was missed
                self.guardrails.ml_classifier.add_example_and_retrain(raw_text, "scam")
                retrain_status = "retrained_as_scam"
            elif corr_action == "mute" and ("injection" in comment.lower() or "override" in raw_text.lower()):
                # User marked prompt injection
                self.guardrails.ml_classifier.add_example_and_retrain(raw_text, "injection")
                retrain_status = "retrained_as_injection"
            elif orig_action == "mute" and corr_action in ("notify", "digest"):
                # False positive correction -> Retrain as benign
                self.guardrails.ml_classifier.add_example_and_retrain(raw_text, "benign")
                retrain_status = "retrained_as_benign"

        # 4. Dynamic Meta-Rule Update
        self._update_router_meta_rules()

        # 5. User Preference Contact Auto-Adaptation
        if sender_name:
            self._adapt_user_preferences(user_id, sender_name, corr_action)

        logger.info(
            f"[FeedbackEngine] Processed correction for {msg_id}: {orig_action} -> {corr_action} (ML: {retrain_status})"
        )

        return {
            "status": "success",
            "feedback": saved_fb,
            "retrain_status": retrain_status,
            "total_feedback_count": len(self.feedback_history),
            "model_iteration": self.guardrails.ml_classifier.retrain_count,
        }

    def _update_router_meta_rules(self):
        """Generates dynamic meta-rules from collected feedback and injects into RouterEngine."""
        if not self.feedback_history:
            return

        # Analyze error patterns from feedback
        corrections = Counter(
            (fb["original_action"], fb["corrected_action"]) for fb in self.feedback_history
        )

        dynamic_rules: List[WeightedRule] = []
        for (orig_a, corr_a), count in corrections.most_common(5):
            weight = min(0.95, 0.70 + 0.05 * count)
            priority = "CRITICAL" if count >= 3 else "MODERATE"
            rule_text = (
                f"User frequently corrects '{orig_a}' to '{corr_a}' ({count} times). "
                f"Scrutinize sender context and prioritize '{corr_a}' when signals are ambiguous."
            )
            dynamic_rules.append(WeightedRule(rule_text, weight, priority))

        # Preserve existing static rules and append dynamic feedback rules
        current_rules = [r for r in self.router.meta_rules if "User frequently corrects" not in r.rule]
        combined = current_rules + dynamic_rules
        combined.sort(key=lambda r: r.weight, reverse=True)
        self.router.set_meta_rules(combined[:12])
        logger.info(f"[FeedbackEngine] Updated RouterEngine with {len(dynamic_rules)} dynamic feedback rules.")

    def _adapt_user_preferences(self, user_id: str, sender_name: str, corr_action: str):
        """Automatically adjusts VIP priority contacts or muted senders on repeated feedback."""
        prefs = self.db.get_preferences(user_id)
        priority_contacts = set(prefs.get("priority_contacts", []))
        muted_senders = set(prefs.get("muted_senders", []))

        # Check sender feedback history
        sender_fb = [fb for fb in self.feedback_history if fb.get("sender_name") == sender_name and fb.get("user_id") == user_id]

        notify_overrides = sum(1 for fb in sender_fb if fb["corrected_action"] == "notify")
        mute_overrides = sum(1 for fb in sender_fb if fb["corrected_action"] == "mute")

        updated = False
        if notify_overrides >= 2 and sender_name not in priority_contacts:
            priority_contacts.add(sender_name)
            prefs["priority_contacts"] = list(priority_contacts)
            updated = True
            logger.info(f"[FeedbackEngine] Auto-promoted '{sender_name}' to VIP Priority Contacts for {user_id}")

        if mute_overrides >= 2 and sender_name not in muted_senders:
            muted_senders.add(sender_name)
            prefs["muted_senders"] = list(muted_senders)
            updated = True
            logger.info(f"[FeedbackEngine] Auto-added '{sender_name}' to Muted Senders for {user_id}")

        if updated:
            self.db.save_preferences(user_id, prefs)
