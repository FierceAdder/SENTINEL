"""
SENTINEL Evaluation Suite - Evaluator Engine
Coordinates model prediction evaluation against ground truth or runs k-fold cross-validation.
"""

import csv
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import config
from context_builder import ContextBuilder
from guardrails import GuardrailsEngine
from knowledge_builder import KnowledgeStore
from media_processor import MediaProcessor
from models import RoutingDecision
from providers import get_provider
from router import RouterEngine
from evaluation.metrics import EvaluationReport, calculate_metrics
from evaluation.reporter import EvaluationReporter

logger = logging.getLogger("SENTINEL.evaluator")


class EvaluatorEngine:
    """Evaluates SENTINEL routing engine against labeled datasets."""

    def __init__(self):
        self.store = KnowledgeStore()
        self.media_processor = MediaProcessor()
        self.guardrails = GuardrailsEngine(valid_historical_message_ids=self.store.valid_evidence_ids)
        self.context_builder = ContextBuilder(self.store, self.media_processor)
        self.provider = get_provider()
        self.router = RouterEngine(self.provider, self.guardrails)

    def evaluate_dataset(
        self,
        samples_path: Path = config.SAMPLE_MESSAGES_CSV,
        limit: Optional[int] = None,
    ) -> Tuple[EvaluationReport, List[Dict[str, Any]]]:
        """
        Runs full pipeline predictions on sample dataset and computes deep metrics against ground truth.
        """
        if not samples_path.exists():
            raise FileNotFoundError(f"Sample dataset not found at {samples_path}")

        samples: List[Dict[str, Any]] = []
        ground_truth: Dict[str, Dict[str, Any]] = {}

        with open(samples_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                samples.append(row)
                ground_truth[row["message_id"]] = {
                    "action": row["action"],
                    "message_type": row.get("message_type", "personal"),
                }

        if limit:
            samples = samples[:limit]

        predictions: List[Dict[str, Any]] = []
        failure_cases: List[Dict[str, Any]] = []

        logger.info(f"Starting evaluation across {len(samples)} labeled messages...")

        for msg in samples:
            msg_id = msg["message_id"]
            gt = ground_truth[msg_id]

            start_t = time.perf_counter()
            try:
                # 1. Build Context
                context_packet = self.context_builder.build_context(msg)
                prompt_str = self.context_builder.format_prompt(context_packet)
                lang = context_packet.get("language", "en")

                # 2. Route via Router Engine
                decision: RoutingDecision = self.router.route_message(msg, prompt_str, language=lang)
                latency_ms = round((time.perf_counter() - start_t) * 1000, 2)

                pred_dict = {
                    "message_id": decision.message_id,
                    "action": decision.action,
                    "message_type": decision.message_type,
                    "reason": decision.reason,
                    "confidence": decision.confidence,
                    "evidence_message_ids": decision.evidence_message_ids,
                    "latency_ms": latency_ms,
                }
                predictions.append(pred_dict)

                # Error categorization
                if decision.action != gt["action"]:
                    err_cat = "Action Mismatch"
                    if gt["action"] == "notify" and decision.action == "digest":
                        err_cat = "Missed Notify (Under-prioritized)"
                    elif gt["action"] == "mute" and decision.action != "mute":
                        err_cat = "Missed Threat/Spam"
                    elif gt["action"] != "mute" and decision.action == "mute":
                        err_cat = "False Positive Mute"

                    failure_cases.append({
                        "message_id": msg_id,
                        "pred_action": decision.action,
                        "actual_action": gt["action"],
                        "pred_type": decision.message_type,
                        "actual_type": gt["message_type"],
                        "confidence": decision.confidence,
                        "category": err_cat,
                        "reason": decision.reason,
                        "raw_text": msg.get("message_text", "")[:80],
                    })

            except Exception as e:
                logger.error(f"Error evaluating message {msg_id}: {e}")

        # Compute full metrics
        report = calculate_metrics(predictions, ground_truth)
        return report, failure_cases

    def evaluate_predictions_file(
        self,
        predictions_csv: Path,
        ground_truth_csv: Path = config.SAMPLE_MESSAGES_CSV,
    ) -> Tuple[EvaluationReport, List[Dict[str, Any]]]:
        """Evaluates an existing output.csv against ground truth without re-running models."""
        ground_truth: Dict[str, Dict[str, Any]] = {}
        with open(ground_truth_csv, "r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                ground_truth[row["message_id"]] = {
                    "action": row["action"],
                    "message_type": row.get("message_type", "personal"),
                }

        predictions: List[Dict[str, Any]] = []
        failure_cases: List[Dict[str, Any]] = []

        with open(predictions_csv, "r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                msg_id = row["message_id"]
                if msg_id in ground_truth:
                    predictions.append(row)
                    gt = ground_truth[msg_id]
                    if row.get("action") != gt["action"]:
                        failure_cases.append({
                            "message_id": msg_id,
                            "pred_action": row.get("action"),
                            "actual_action": gt["action"],
                            "pred_type": row.get("message_type", ""),
                            "actual_type": gt["message_type"],
                            "confidence": float(row.get("confidence", 0.8)),
                            "category": "Action Mismatch",
                            "reason": row.get("reason", ""),
                        })

        report = calculate_metrics(predictions, ground_truth)
        return report, failure_cases
