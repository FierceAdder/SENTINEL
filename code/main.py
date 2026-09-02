"""
SENTINEL - Main Entry Point & Orchestrator
Builds and runs the full 6-phase AI Message Notification Router pipeline.
"""

import argparse
import csv
import logging
import sys
from pathlib import Path

# Insert code directory into sys.path to allow direct imports
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

import config
from calibrator import SelfCalibrator
from confidence import ConfidenceCalibrator
from context_builder import ContextBuilder
from guardrails import GuardrailsEngine
from introspector import DecisionIntrospector
from knowledge_builder import KnowledgeStore
from media_processor import MediaProcessor
from models import RoutingDecision
from providers import get_provider, get_provider_stats
from router import RouterEngine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("SENTINEL.main")


def run_pipeline(validate_only: bool = False, skip_calibration: bool = False):
    logger.info("==================================================")
    logger.info("      SENTINEL Message Notification Router        ")
    logger.info("==================================================")

    # 1. Load Knowledge Base & Media Processor
    logger.info("[Phase 0] Initializing Knowledge Base & Local Media Processors...")
    store = KnowledgeStore()
    media_processor = MediaProcessor()
    guardrails = GuardrailsEngine(valid_historical_message_ids=store.valid_evidence_ids)
    context_builder = ContextBuilder(store, media_processor)
    provider = get_provider()
    router = RouterEngine(provider, guardrails)

    # 2. Phase 1: Self-Calibration on 30 Samples
    if not skip_calibration and config.ENABLE_SELF_CALIBRATION:
        logger.info("[Phase 1] Executing Self-Calibration on Sample Ground Truth...")
        sample_msgs = []
        if config.SAMPLE_MESSAGES_CSV.exists():
            with open(config.SAMPLE_MESSAGES_CSV, "r", encoding="utf-8") as f:
                sample_msgs = list(csv.DictReader(f))

        if sample_msgs:
            sample_decisions = []
            for s_msg in sample_msgs:
                ctx_str = context_builder.format_prompt(context_builder.build_context(s_msg))
                dec = router.route_message(s_msg, ctx_str)
                sample_decisions.append(dec)

            calibrator = SelfCalibrator()
            accuracy, meta_rules = calibrator.calibrate(sample_decisions)
            logger.info(f"Self-Calibration complete. Accuracy on samples: {accuracy:.2%}")
            router.set_meta_rules(meta_rules)

    if validate_only:
        logger.info("Validation mode complete. Exiting without overwriting output.csv.")
        return

    # 3. Phase 2: Main Routing on dataset/messages.csv
    logger.info("[Phase 2] Routing incoming messages in dataset/messages.csv...")
    if not config.MESSAGES_CSV.exists():
        logger.error(f"Input messages file not found at {config.MESSAGES_CSV}")
        sys.exit(1)

    messages = []
    with open(config.MESSAGES_CSV, "r", encoding="utf-8") as f:
        messages = list(csv.DictReader(f))

    logger.info(f"Found {len(messages)} messages to route.")
    raw_decisions = []

    for idx, msg in enumerate(messages, 1):
        ctx_str = context_builder.format_prompt(context_builder.build_context(msg))
        dec = router.route_message(msg, ctx_str)
        raw_decisions.append(dec)
        if idx % 25 == 0 or idx == len(messages):
            logger.info(f"Routed {idx}/{len(messages)} messages...")

    # 4. Phase 3: Introspection & Cross-Decision Consistency
    logger.info("[Phase 3] Running Introspection Pass for Cross-Decision Consistency...")
    introspector = DecisionIntrospector()
    refined_decisions = introspector.introspect(raw_decisions)

    # 5. Phase 4: Confidence Recalibration
    logger.info("[Phase 4] Recalibrating Confidence Score Distributions...")
    conf_calibrator = ConfidenceCalibrator()
    final_decisions = conf_calibrator.calibrate_decisions(refined_decisions)

    # 6. Phase 5: Writing Predictions to dataset/output.csv
    logger.info(f"[Phase 5] Writing predictions to {config.OUTPUT_CSV}...")
    fieldnames = [
        "message_id",
        "action",
        "message_type",
        "reason",
        "confidence",
        "evidence_message_ids",
    ]

    with open(config.OUTPUT_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for d in final_decisions:
            writer.writerow(
                {
                    "message_id": d.message_id,
                    "action": d.action,
                    "message_type": d.message_type,
                    "reason": d.reason,
                    "confidence": f"{d.confidence:.2f}",
                    "evidence_message_ids": d.evidence_message_ids,
                }
            )

    logger.info(f"Successfully generated {len(final_decisions)} prediction rows.")

    # 7. Verification & Post-Checks
    logger.info(f"[Phase 6] Verifying Output Contract & Quality Criteria...")
    verify_output(len(messages), store.valid_evidence_ids)

    # 8. Audit Summary
    stats = get_provider_stats()
    total_calls = stats["llm_success"] + stats["llm_fallback"]
    pct = 100 * stats["llm_success"] / total_calls if total_calls else 0
    logger.info("==================================================")
    logger.info("                AUDIT SUMMARY                    ")
    logger.info("==================================================")
    logger.info(f"  Total routing calls : {total_calls}")
    logger.info(f"  LLM successes       : {stats['llm_success']}  ({pct:.1f}%)")
    logger.info(f"  Fallback calls      : {stats['llm_fallback']}  ({100-pct:.1f}%)")
    logger.info(f"  LLM errors counted  : {stats['llm_error']}")
    logger.info("==================================================")


def verify_output(expected_rows: int, valid_evidence_ids: set):
    """Rigorous verification of generated output.csv against contract."""
    with open(config.OUTPUT_CSV, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    assert (
        len(rows) == expected_rows
    ), f"Expected {expected_rows} rows, got {len(rows)}"

    required_cols = [
        "message_id",
        "action",
        "message_type",
        "reason",
        "confidence",
        "evidence_message_ids",
    ]
    for idx, r in enumerate(rows, 1):
        for col in required_cols:
            assert r.get(col) is not None, f"Row {idx} missing column {col}"

        assert (
            r["action"] in config.ALLOWED_ACTIONS
        ), f"Invalid action {r['action']} in row {idx}"
        assert (
            r["message_type"] in config.ALLOWED_MESSAGE_TYPES
        ), f"Invalid message_type {r['message_type']} in row {idx}"

        conf = float(r["confidence"])
        assert (
            0.0 <= conf <= 1.0
        ), f"Confidence out of range {conf} in row {idx}"

        ev_ids = r["evidence_message_ids"].split(";")
        for eid in ev_ids:
            if eid != "none":
                assert (
                    eid in valid_evidence_ids
                ), f"Invalid evidence_message_id {eid} in row {idx}"

    logger.info("SUCCESS: output.csv fully verified against all contract rules!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SENTINEL Message Router")
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Start SENTINEL as a real-time FastAPI server & WebSocket gateway",
    )
    parser.add_argument(
        "--host",
        type=str,
        default="0.0.0.0",
        help="Host interface for server (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port for server (default: 8000)",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reload for server development",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Run self-calibration on sample messages without writing output.csv",
    )
    parser.add_argument(
        "--skip-calibration",
        action="store_true",
        help="Skip self-calibration phase for faster execution",
    )
    args = parser.parse_args()

    if args.serve:
        import uvicorn

        logger.info(f"Launching SENTINEL Server on http://{args.host}:{args.port}...")
        uvicorn.run("server:app", host=args.host, port=args.port, reload=args.reload)
    else:
        run_pipeline(
            validate_only=args.validate_only,
            skip_calibration=args.skip_calibration,
        )

