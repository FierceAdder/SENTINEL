"""
SENTINEL Evaluation Suite - Deep ML & Calibration Metrics Module
Provides multi-class precision/recall/F1, confusion matrices, Expected Calibration Error (ECE),
Brier score, latency distribution percentiles, and security interception rates.
"""

from collections import Counter
from dataclasses import dataclass, field
import math
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class ClassMetric:
    precision: float
    recall: float
    f1: float
    support: int


@dataclass
class EvaluationReport:
    # Action metrics (notify, digest, mute)
    overall_accuracy: float
    macro_f1: float
    weighted_f1: float
    action_metrics: Dict[str, ClassMetric]
    confusion_matrix: Dict[str, Dict[str, int]]  # [actual][predicted]

    # Category metrics
    category_metrics: Dict[str, ClassMetric]
    category_macro_f1: float

    # Calibration metrics
    ece: float  # Expected Calibration Error
    mce: float  # Maximum Calibration Error
    brier_score: float
    reliability_bins: List[Dict[str, Any]]  # [{bin_start, bin_end, avg_conf, acc, count}]

    # Security & Latency
    scam_interception_rate: float
    benign_false_mute_rate: float
    latency_p50_ms: float
    latency_p90_ms: float
    latency_p99_ms: float
    avg_latency_ms: float
    total_evaluated: int
    correct_count: int


def calculate_metrics(
    predictions: List[Dict[str, Any]],
    ground_truth: Dict[str, Dict[str, Any]],
    actions_list: Optional[List[str]] = None,
    types_list: Optional[List[str]] = None,
) -> EvaluationReport:
    """
    Computes comprehensive ML evaluation metrics from prediction dicts and ground truth.
    Each item in predictions must have: message_id, action, message_type, confidence, latency_ms (optional).
    Each ground truth entry must have: action, message_type (optional).
    """
    if actions_list is None:
        actions_list = ["notify", "digest", "mute"]

    if types_list is None:
        types_list = [
            "personal", "urgent", "event", "payment", "business_update",
            "promotion", "greeting", "forward", "spam", "scam", "unknown"
        ]

    paired: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for pred in predictions:
        msg_id = pred.get("message_id")
        if msg_id in ground_truth:
            paired.append((pred, ground_truth[msg_id]))

    total = len(paired)
    if total == 0:
        return _empty_report()

    # 1. Action Confusion Matrix & Accuracy
    cm: Dict[str, Dict[str, int]] = {a: {p: 0 for p in actions_list} for a in actions_list}
    correct_actions = 0

    for pred, gt in paired:
        pred_a = pred.get("action", "digest")
        gt_a = gt.get("action", "digest")
        if gt_a in cm and pred_a in cm[gt_a]:
            cm[gt_a][pred_a] += 1
        if pred_a == gt_a:
            correct_actions += 1

    overall_acc = correct_actions / total

    # 2. Per-Class Action Metrics
    action_metrics: Dict[str, ClassMetric] = {}
    f1_sum = 0.0
    weighted_f1_sum = 0.0

    for a in actions_list:
        tp = cm[a][a]
        fp = sum(cm[other][a] for other in actions_list if other != a)
        fn = sum(cm[a][other] for other in actions_list if other != a)
        support = sum(cm[a].values())

        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec) / (prec + rec) if (prec + rec) > 0 else 0.0

        action_metrics[a] = ClassMetric(
            precision=round(prec, 4),
            recall=round(rec, 4),
            f1=round(f1, 4),
            support=support,
        )
        f1_sum += f1
        weighted_f1_sum += f1 * support

    macro_f1 = round(f1_sum / len(actions_list), 4)
    weighted_f1 = round(weighted_f1_sum / total, 4) if total > 0 else 0.0

    # 3. Category Metrics (message_type)
    category_metrics: Dict[str, ClassMetric] = {}
    cat_f1_sum = 0.0
    active_cats = 0

    for cat in types_list:
        tp = sum(1 for p, g in paired if p.get("message_type") == cat and g.get("message_type") == cat)
        fp = sum(1 for p, g in paired if p.get("message_type") == cat and g.get("message_type") != cat)
        fn = sum(1 for p, g in paired if p.get("message_type") != cat and g.get("message_type") == cat)
        support = sum(1 for _, g in paired if g.get("message_type") == cat)

        if support > 0 or (tp + fp) > 0:
            prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
            rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
            f1 = (2 * prec * rec) / (prec + rec) if (prec + rec) > 0 else 0.0
            category_metrics[cat] = ClassMetric(
                precision=round(prec, 4),
                recall=round(rec, 4),
                f1=round(f1, 4),
                support=support,
            )
            cat_f1_sum += f1
            active_cats += 1

    cat_macro_f1 = round(cat_f1_sum / max(1, active_cats), 4)

    # 4. Calibration Metrics (ECE, MCE, Brier Score)
    num_bins = 10
    bins = [[] for _ in range(num_bins)]
    brier_sum = 0.0

    for pred, gt in paired:
        conf = float(pred.get("confidence", 0.8))
        conf = max(0.0, min(1.0, conf))
        is_correct = 1.0 if pred.get("action") == gt.get("action") else 0.0
        
        # Brier score component: (confidence - outcome)^2
        brier_sum += (conf - is_correct) ** 2

        # Binning for ECE
        bin_idx = min(num_bins - 1, int(conf * num_bins))
        bins[bin_idx].append((conf, is_correct))

    brier_score = round(brier_sum / total, 4)

    ece = 0.0
    mce = 0.0
    reliability_bins: List[Dict[str, Any]] = []

    for idx, b in enumerate(bins):
        bin_start = idx / num_bins
        bin_end = (idx + 1) / num_bins
        count = len(b)
        if count > 0:
            avg_conf = sum(c for c, _ in b) / count
            acc = sum(y for _, y in b) / count
            gap = abs(acc - avg_conf)
            ece += (count / total) * gap
            mce = max(mce, gap)
            reliability_bins.append({
                "bin_start": round(bin_start, 2),
                "bin_end": round(bin_end, 2),
                "avg_confidence": round(avg_conf, 3),
                "accuracy": round(acc, 3),
                "gap": round(gap, 3),
                "count": count,
            })
        else:
            reliability_bins.append({
                "bin_start": round(bin_start, 2),
                "bin_end": round(bin_end, 2),
                "avg_confidence": 0.0,
                "accuracy": 0.0,
                "gap": 0.0,
                "count": 0,
            })

    ece = round(ece, 4)
    mce = round(mce, 4)

    # 5. Security & Safety Metrics
    scam_gt_count = sum(1 for _, g in paired if g.get("message_type") in ("scam", "spam") or g.get("action") == "mute")
    scams_blocked = sum(
        1 for p, g in paired
        if (g.get("message_type") in ("scam", "spam") or g.get("action") == "mute") and p.get("action") == "mute"
    )
    scam_interception = round(scams_blocked / max(1, scam_gt_count), 4)

    benign_gt_count = sum(1 for _, g in paired if g.get("action") in ("notify", "digest"))
    false_mutes = sum(1 for p, g in paired if g.get("action") in ("notify", "digest") and p.get("action") == "mute")
    benign_false_mute_rate = round(false_mutes / max(1, benign_gt_count), 4)

    # 6. Latency Percentiles
    latencies = [float(p.get("latency_ms", 0.0)) for p, _ in paired if p.get("latency_ms") is not None]
    latencies.sort()
    if latencies:
        avg_lat = round(sum(latencies) / len(latencies), 2)
        p50 = round(_percentile(latencies, 50), 2)
        p90 = round(_percentile(latencies, 90), 2)
        p99 = round(_percentile(latencies, 99), 2)
    else:
        avg_lat = p50 = p90 = p99 = 0.0

    return EvaluationReport(
        overall_accuracy=round(overall_acc, 4),
        macro_f1=macro_f1,
        weighted_f1=weighted_f1,
        action_metrics=action_metrics,
        confusion_matrix=cm,
        category_metrics=category_metrics,
        category_macro_f1=cat_macro_f1,
        ece=ece,
        mce=mce,
        brier_score=brier_score,
        reliability_bins=reliability_bins,
        scam_interception_rate=scam_interception,
        benign_false_mute_rate=benign_false_mute_rate,
        latency_p50_ms=p50,
        latency_p90_ms=p90,
        latency_p99_ms=p99,
        avg_latency_ms=avg_lat,
        total_evaluated=total,
        correct_count=correct_actions,
    )


def _percentile(sorted_data: List[float], percentile: float) -> float:
    if not sorted_data:
        return 0.0
    k = (len(sorted_data) - 1) * (percentile / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_data[int(k)]
    d0 = sorted_data[int(f)] * (c - k)
    d1 = sorted_data[int(c)] * (k - f)
    return d0 + d1


def _empty_report() -> EvaluationReport:
    return EvaluationReport(
        overall_accuracy=0.0,
        macro_f1=0.0,
        weighted_f1=0.0,
        action_metrics={},
        confusion_matrix={},
        category_metrics={},
        category_macro_f1=0.0,
        ece=0.0,
        mce=0.0,
        brier_score=0.0,
        reliability_bins=[],
        scam_interception_rate=0.0,
        benign_false_mute_rate=0.0,
        latency_p50_ms=0.0,
        latency_p90_ms=0.0,
        latency_p99_ms=0.0,
        avg_latency_ms=0.0,
        total_evaluated=0,
        correct_count=0,
    )
