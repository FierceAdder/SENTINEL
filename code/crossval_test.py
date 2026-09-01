"""
SENTINEL - Real Accuracy Test via 5-Fold Cross-Validation on sample_messages.csv.

This is the honest accuracy test:
- Splits sample messages into 5 folds.
- For each fold: trains calibration rules on (k-1) folds, tests on held-out fold.
- Reports per-fold accuracy, macro-average, and pre-calibration baseline.
"""

import csv
import logging
import sys
import os
import time
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(level=logging.WARNING)

import config
from knowledge_builder import KnowledgeStore
from media_processor import MediaProcessor
from context_builder import ContextBuilder
from guardrails import GuardrailsEngine
from router import RouterEngine
from providers import get_provider
from calibrator import SelfCalibrator, WeightedRule
from models import RoutingDecision


def load_samples() -> List[dict]:
    rows = []
    with open(config.SAMPLE_MESSAGES_CSV, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(r)
    return rows


def route_single(msg: dict, router: RouterEngine, ctx_builder: ContextBuilder, guardrails: GuardrailsEngine) -> RoutingDecision:
    ctx = ctx_builder.build_context(msg)
    context_str = ctx_builder.format_prompt(ctx)
    lang = ctx.get("language", "en")
    decision = router.route_message(msg, context_str, language=lang)
    decision.evidence_message_ids = guardrails.validate_l5_evidence(decision.evidence_message_ids)
    return decision


def run_fold(
    train_rows: List[dict],
    test_rows: List[dict],
    router: RouterEngine,
    ctx_builder: ContextBuilder,
    guardrails: GuardrailsEngine,
    calibrator: SelfCalibrator,
    fold_num: int,
) -> Dict:
    print(f"\n--- Fold {fold_num}: Train on {len(train_rows)} | Test on {len(test_rows)} ---")

    # 1. Route the training set to derive error-based rules
    train_predictions = []
    for msg in train_rows:
        try:
            dec = route_single(msg, router, ctx_builder, guardrails)
            train_predictions.append(dec)
        except Exception as e:
            print(f"  [Train Skip] {msg['message_id']}: {e}")

    # 2. Derive rules from training errors
    train_gt_ids = {r["message_id"] for r in train_rows}
    original_gt = calibrator.ground_truth
    calibrator.ground_truth = {k: v for k, v in original_gt.items() if k in train_gt_ids}

    _, rules = calibrator.calibrate(train_predictions)
    calibrator.ground_truth = original_gt

    # 3. Inject fold-derived rules into router
    router.set_meta_rules(rules)

    # 4. Route the held-out test set
    test_predictions = []
    for msg in test_rows:
        try:
            dec = route_single(msg, router, ctx_builder, guardrails)
            test_predictions.append(dec)
        except Exception as e:
            print(f"  [Test Skip] {msg['message_id']}: {e}")

    # 5. Score the test set
    correct = 0
    results = []
    for dec in test_predictions:
        gt = calibrator.ground_truth.get(dec.message_id)
        if not gt:
            continue
        match = dec.action == gt["action"]
        if match:
            correct += 1
        results.append({
            "id": dec.message_id,
            "pred": dec.action,
            "gt": gt["action"],
            "match": match,
        })
        print(f"  {dec.message_id:20s} | Pred: {dec.action:7s} | GT: {gt['action']:7s} | {'✓' if match else '✗'}")

    fold_acc = correct / len(results) if results else 0.0
    print(f"  Fold {fold_num} Accuracy: {fold_acc:.1%} ({correct}/{len(results)})")
    return {"correct": correct, "total": len(results), "accuracy": fold_acc}


def baseline_static_only(
    all_rows: List[dict],
    router: RouterEngine,
    ctx_builder: ContextBuilder,
    guardrails: GuardrailsEngine,
    calibrator: SelfCalibrator,
) -> float:
    print("\n=== BASELINE: Static Expert Rules Only (Zero Error Injections) ===")
    static_rules = [WeightedRule(r, w, p) for r, w, p in SelfCalibrator.STATIC_RULES]
    router.set_meta_rules(static_rules)

    correct = 0
    total = 0
    for msg in all_rows:
        try:
            dec = route_single(msg, router, ctx_builder, guardrails)
            gt = calibrator.ground_truth.get(dec.message_id)
            if not gt:
                continue
            total += 1
            match = dec.action == gt["action"]
            if match:
                correct += 1
        except Exception as e:
            print(f"  [Baseline Skip] {msg['message_id']}: {e}")

    acc = correct / total if total else 0.0
    print(f"Baseline Accuracy: {acc:.1%} ({correct}/{total})")
    return acc


def main():
    print("============================================================")
    print("      SENTINEL — 5-Fold Cross-Validation Accuracy Test      ")
    print("============================================================")

    store = KnowledgeStore()
    media_proc = MediaProcessor()
    ctx_builder = ContextBuilder(store=store, media_processor=media_proc)
    guardrails = GuardrailsEngine(valid_historical_message_ids=store.valid_evidence_ids)
    provider = get_provider()
    router = RouterEngine(provider=provider, guardrails=guardrails)
    calibrator = SelfCalibrator()

    all_samples = load_samples()
    print(f"Loaded {len(all_samples)} sample ground truth messages.\n")

    # Baseline evaluation
    baseline_acc = baseline_static_only(all_samples, router, ctx_builder, guardrails, calibrator)

    # 5-Fold Cross-Validation
    k = 5
    fold_size = len(all_samples) // k
    fold_results = []

    print(f"\n=== Running {k}-Fold Cross-Validation ===")
    for i in range(k):
        test_slice = all_samples[i * fold_size : (i + 1) * fold_size]
        train_slice = all_samples[: i * fold_size] + all_samples[(i + 1) * fold_size :]
        result = run_fold(train_slice, test_slice, router, ctx_builder, guardrails, calibrator, fold_num=i + 1)
        fold_results.append(result)

    total_correct = sum(r["correct"] for r in fold_results)
    total_tested = sum(r["total"] for r in fold_results)
    macro_avg = sum(r["accuracy"] for r in fold_results) / len(fold_results)

    print("\n" + "=" * 60)
    print("                 HONEST ACCURACY REPORT                     ")
    print("=" * 60)
    print(f"  Baseline (Static Rules Only)   : {baseline_acc:.1%}")
    print(f"  5-Fold CV Macro-Avg Accuracy   : {macro_avg:.1%}")
    print(f"  Total Correct across Test Folds: {total_correct}/{total_tested} ({total_correct/total_tested:.1%})")
    print("-" * 60)
    for i, r in enumerate(fold_results):
        print(f"    Fold {i+1} Accuracy: {r['accuracy']:.1%} ({r['correct']}/{r['total']})")
    print("=" * 60)


if __name__ == "__main__":
    main()
