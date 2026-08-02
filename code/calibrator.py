"""
SENTINEL - Self-Calibration Loop Module
Grades routing predictions on sample ground-truth messages, extracts WEIGHTED meta-rules
from errors, and self-improves by injecting prioritised corrections into the system prompt.
"""

import csv
import logging
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

import config
from models import RoutingDecision

logger = logging.getLogger("SENTINEL.calibrator")


class WeightedRule:
    """A meta-rule with a priority weight and human-readable label."""

    def __init__(self, rule: str, weight: float, priority: str):
        self.rule = rule
        self.weight = weight          # 0.0 – 1.0
        self.priority = priority      # CRITICAL | MODERATE | LOW

    def format_for_prompt(self) -> str:
        return f"[{self.priority}] {self.rule}"


class SelfCalibrator:
    """Self-calibration engine: evaluates sample ground truth and learns weighted meta-rules."""

    # Static domain-expert rules baked in regardless of sample results.
    # These are always injected with their assigned weights.
    STATIC_RULES: List[Tuple[str, float, str]] = [
        (
            "If forwarded_count >= 5 and sender has repeated dismissed history, route as mute/forward or mute/greeting.",
            0.85, "CRITICAL",
        ),
        (
            "Verified business notifications matching user active order/booking history should be routed as notify/business_update.",
            0.80, "CRITICAL",
        ),
        (
            "OTP, password verification, or account-blocking requests from non-verified domain senders must be routed as mute/scam.",
            0.90, "CRITICAL",
        ),
        (
            "Group messages from group admins containing explicit deadlines or action items should be notify.",
            0.75, "MODERATE",
        ),
        (
            "Direct personal messages addressed to the user with a question but no urgency signal are digest, not notify.",
            0.70, "MODERATE",
        ),
        (
            "Voice notes in family/social groups should not auto-upgrade to notify unless the sender is an immediate contact with a recent urgent history.",
            0.65, "MODERATE",
        ),
        (
            "Promotional messages from a business where the user has opted-out or consistently dismissed must be mute, not digest.",
            0.72, "MODERATE",
        ),
    ]

    def __init__(self, sample_csv_path: Path = config.SAMPLE_MESSAGES_CSV):
        self.sample_csv_path = sample_csv_path
        self.ground_truth: Dict[str, dict] = {}
        self._load_ground_truth()

    def _load_ground_truth(self):
        if not self.sample_csv_path.exists():
            return
        with open(self.sample_csv_path, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                self.ground_truth[r["message_id"]] = {
                    "action": r["action"],
                    "message_type": r["message_type"],
                    "reason": r.get("reason", ""),
                    "confidence": float(r.get("confidence", 0.8)),
                    "evidence_message_ids": r.get("evidence_message_ids", "none"),
                }

    def calibrate(
        self, sample_predictions: List[RoutingDecision]
    ) -> Tuple[float, List[WeightedRule]]:
        """Compares predictions against ground truth and generates weighted meta-rules."""
        if not self.ground_truth:
            static_rules = [WeightedRule(r, w, p) for r, w, p in self.STATIC_RULES]
            return 0.0, static_rules

        correct_action = 0
        total = 0
        errors: List[Tuple[RoutingDecision, dict]] = []

        for pred in sample_predictions:
            gt = self.ground_truth.get(pred.message_id)
            if not gt:
                continue
            total += 1
            if pred.action == gt["action"]:
                correct_action += 1
            else:
                errors.append((pred, gt))

        accuracy = (correct_action / total) if total > 0 else 0.0
        logger.info(
            f"Self-Calibration Sample Accuracy: {accuracy:.2%} ({correct_action}/{total})"
        )

        # --- Build weighted error-derived rules ---
        # Group errors by (predicted_action → gt_action) transition type
        transition_counter: Counter = Counter(
            (pred.action, gt["action"]) for pred, gt in errors
        )

        error_rules: List[WeightedRule] = []
        for (pred_action, gt_action), count in transition_counter.most_common():
            # Weight scales with frequency of the error relative to total
            weight = min(0.95, 0.55 + 0.15 * count)
            priority = "CRITICAL" if count >= 2 else ("MODERATE" if count == 1 else "LOW")

            # Find representative examples for this transition
            examples = [
                gt["reason"][:100]
                for pred, gt in errors
                if pred.action == pred_action and gt["action"] == gt_action
            ][:2]

            rule = (
                f"Avoid routing as '{pred_action}' when the correct answer is '{gt_action}'. "
                f"Context clues from misses: {'; '.join(examples)}"
            )
            error_rules.append(WeightedRule(rule, weight, priority))

        # --- Combine: static rules first, then error-derived, capped at 10 ---
        static_weighted = [WeightedRule(r, w, p) for r, w, p in self.STATIC_RULES]
        all_rules = static_weighted + error_rules

        # Sort by weight descending and cap at 10
        all_rules.sort(key=lambda x: x.weight, reverse=True)
        top_rules = all_rules[:10]

        logger.info(
            f"Generated {len(error_rules)} error-derived rules, "
            f"combined with {len(static_weighted)} static rules → top {len(top_rules)} injected."
        )

        return accuracy, top_rules
