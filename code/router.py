"""
SENTINEL - Core Routing Engine Module
Executes L1/L2 pre-guardrails and invokes LLM provider via Instructor for structured RoutingDecision.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

import config
from calibrator import WeightedRule
from guardrails import GuardrailsEngine
from models import RoutingDecision
from providers import LLMProvider

logger = logging.getLogger("SENTINEL.router")

SYSTEM_ROUTING_PROMPT = """
You are SENTINEL, an advanced AI Message Notification Router for WhatsApp.
Your task is to review incoming messages and decide how they should be routed for the receiving user:

ACTIONS:
- notify: Important or urgent enough to interrupt the user now (e.g. direct personal requests, urgent work/family dependencies, time-sensitive operational updates, verified business order/booking alerts matching recent history).
- digest: Useful information, but safe to show later in a digest (e.g. non-urgent group announcements, harmless greetings, low-priority promotional offers matching user interests, casual chat).
- mute: Low-value, repetitive, unwanted, suspicious, scam-like, or unsafe for this user (e.g. repeated forwarded messages, spam, phishing/scams, marketing messages the user opted out of or ignores).

CATEGORIES (message_type):
personal, urgent, event, payment, business_update, promotion, greeting, forward, spam, scam, unknown

GUIDELINES:
1. Pay attention to user behavioral context (DND hours, dismissals, mute state).
2. For business accounts, verify domain match and user transaction relationship.
3. For forwarded messages with high forwarded_count, check if user routinely ignores or dismisses them.
4. Security/scam alerts, fake OTP requests, or login pressure must be routed as mute / scam.
5. Provide a clear 1-sentence reason explaining the decision.
6. Calibrate confidence between 0.70 and 0.95.

FEW-SHOT EXAMPLES (study these carefully — they address known edge cases):

Example A — Voice note from close contact in a family/social group:
  Context: User has dismissed some group messages before, but this is a direct voice note from an immediate family member or close contact.
  WRONG: digest  (dismissal of group text messages does NOT apply to personal voice notes from close contacts)
  CORRECT: notify | personal
  Key rule: Passive dismissal of group texts ≠ wanting to miss voice notes from immediate contacts.

Example B — Promotional message from a verified business with purchase history:
  Context: Business the user has bought from, but user has repeatedly dismissed or ignored prior promotions from this same business.
  WRONG: digest  (past purchase history does NOT justify interrupting a user who ignores this sender's marketing)
  CORRECT: mute | promotion
  Key rule: Consistent dismissal/ignore pattern for a specific sender's promotions → mute, regardless of purchase relationship.

Example C — Direct personal question with no urgency marker:
  Context: Someone addresses a question directly to the user (e.g. volunteer coordination, casual inquiry). No deadline, no dependency, no time pressure.
  WRONG: notify  (being personally addressed alone does not justify immediate interruption)
  CORRECT: digest | personal
  Key rule: A direct question without urgency, deadline, or operational dependency = digest. User can respond at convenience.

Example D — Hinglish scams or urgent messages:
  Context: A message written in Latin script but Hindi language (Hinglish). E.g., "OTP batao jaldi varna account band ho jayega."
  WRONG: digest/notify (misunderstanding the artificial urgency or intent due to the language code-switching)
  CORRECT: mute | scam
  Key rule: Always treat Hinglish requests for codes, OTPs, or immediate payments to avoid blocks exactly as you would English phishing.

{CALIBRATED_META_RULES}
"""


class RouterEngine:
    """Core Routing Engine."""

    def __init__(self, provider: LLMProvider, guardrails: GuardrailsEngine):
        self.provider = provider
        self.guardrails = guardrails
        self.meta_rules: List[WeightedRule] = []
        self.decision_journal: List[Dict[str, Any]] = []

    def set_meta_rules(self, rules: List[WeightedRule]):
        """Injects weighted meta-rules learned during self-calibration."""
        self.meta_rules = rules

    def route_message(self, msg: dict, context_str: str, language: str = "en") -> RoutingDecision:
        msg_id = msg["message_id"]
        raw_text = msg.get("message_text", "")
        sender_id = msg.get("sender_user_id", "") or msg.get("business_id", "")
        conv_type = msg.get("conversation_type", "")

        # 1. Pre-Screen via Guardrails L1 / L2 on RAW text
        g_res = self.guardrails.check_l1_l2(
            raw_text=raw_text,
            sender_id=sender_id,
            conversation_type=conv_type,
            language=language,
        )

        if g_res.triggered:
            logger.info(f"Message {msg_id} intercepted by Guardrail {g_res.layer}")
            evidence_id = self.guardrails.validate_l5_evidence(
                msg.get("evidence_message_ids", "none")
            )
            decision = RoutingDecision(
                message_id=msg_id,
                action=g_res.forced_action,  # type: ignore
                message_type=g_res.forced_type,  # type: ignore
                reason=g_res.reason,
                confidence=g_res.confidence,
                evidence_message_ids=evidence_id,
                alternatives_considered=f"Intercepted by {g_res.layer} override.",
                conflicting_signals="",
            )
            self._journal(msg_id, decision, guardrail_layer=g_res.layer)
            return decision

        # 2. LLM Provider Routing via Instructor
        meta_rules_block = ""
        if self.meta_rules:
            # Sort by weight descending (already sorted from calibrator, but enforce here too)
            sorted_rules = sorted(self.meta_rules, key=lambda r: r.weight, reverse=True)
            rule_lines = "\n".join(f"  - {r.format_for_prompt()}" for r in sorted_rules)
            meta_rules_block = f"SELF-CALIBRATED META-RULES (follow in priority order):\n{rule_lines}"

        system_prompt = SYSTEM_ROUTING_PROMPT.format(
            CALIBRATED_META_RULES=meta_rules_block
        )

        try:
            decision = self.provider.generate_structured(
                system_prompt=system_prompt,
                user_prompt=context_str,
                response_model=RoutingDecision,
            )
            decision.message_id = msg_id
        except Exception as e:
            logger.warning(f"LLM routing failed for {msg_id}, using fallback: {e}")
            decision = RoutingDecision(
                message_id=msg_id,
                action="digest",
                message_type="personal",
                reason="Standard non-urgent message batched for summary.",
                confidence=0.80,
                evidence_message_ids="none",
                alternatives_considered="LLM provider failure fallback.",
                conflicting_signals="",
            )

        # 3. L5 Evidence Validation
        decision.evidence_message_ids = self.guardrails.validate_l5_evidence(
            decision.evidence_message_ids
        )

        self._journal(msg_id, decision)
        return decision

    def _journal(self, msg_id: str, decision: RoutingDecision, guardrail_layer: str = ""):
        entry = {
            "message_id": msg_id,
            "action": decision.action,
            "message_type": decision.message_type,
            "confidence": decision.confidence,
            "reason": decision.reason,
            "evidence_message_ids": decision.evidence_message_ids,
            "alternatives_considered": decision.alternatives_considered,
            "conflicting_signals": decision.conflicting_signals,
            "guardrail_layer": guardrail_layer,
        }
        self.decision_journal.append(entry)
