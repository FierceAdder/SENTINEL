"""
Unit tests for Evaluation Suite & ML Metrics (metrics.py & reporter.py).
"""

import pytest
from evaluation.metrics import calculate_metrics, EvaluationReport
from evaluation.reporter import EvaluationReporter


def test_calculate_metrics_perfect_predictions():
    ground_truth = {
        "m1": {"action": "notify", "message_type": "urgent"},
        "m2": {"action": "digest", "message_type": "personal"},
        "m3": {"action": "mute", "message_type": "scam"},
    }
    predictions = [
        {"message_id": "m1", "action": "notify", "message_type": "urgent", "confidence": 0.95, "latency_ms": 10.0},
        {"message_id": "m2", "action": "digest", "message_type": "personal", "confidence": 0.80, "latency_ms": 15.0},
        {"message_id": "m3", "action": "mute", "message_type": "scam", "confidence": 0.90, "latency_ms": 2.0},
    ]

    report = calculate_metrics(predictions, ground_truth)
    assert report.overall_accuracy == 1.0
    assert report.macro_f1 == 1.0
    assert report.weighted_f1 == 1.0
    assert report.scam_interception_rate == 1.0
    assert report.benign_false_mute_rate == 0.0
    assert report.ece <= 0.20
    assert report.latency_p50_ms == 10.0


def test_calculate_metrics_with_errors():
    ground_truth = {
        "m1": {"action": "notify", "message_type": "urgent"},
        "m2": {"action": "notify", "message_type": "personal"},
        "m3": {"action": "mute", "message_type": "scam"},
        "m4": {"action": "digest", "message_type": "promotion"},
    }
    predictions = [
        {"message_id": "m1", "action": "notify", "message_type": "urgent", "confidence": 0.90},
        {"message_id": "m2", "action": "digest", "message_type": "personal", "confidence": 0.70},  # Error
        {"message_id": "m3", "action": "mute", "message_type": "scam", "confidence": 0.95},
        {"message_id": "m4", "action": "digest", "message_type": "promotion", "confidence": 0.85},
    ]

    report = calculate_metrics(predictions, ground_truth)
    assert report.overall_accuracy == 0.75  # 3/4 correct
    assert report.action_metrics["notify"].recall == 0.50  # 1/2 correct notify
    assert report.action_metrics["digest"].precision == 0.50  # 1 true digest out of 2 predicted
    assert report.confusion_matrix["notify"]["digest"] == 1


def test_reporter_terminal_and_markdown_generation():
    ground_truth = {
        "m1": {"action": "notify", "message_type": "urgent"},
        "m2": {"action": "digest", "message_type": "personal"},
    }
    predictions = [
        {"message_id": "m1", "action": "notify", "message_type": "urgent", "confidence": 0.90, "latency_ms": 5.0},
        {"message_id": "m2", "action": "digest", "message_type": "personal", "confidence": 0.80, "latency_ms": 8.0},
    ]

    report = calculate_metrics(predictions, ground_truth)
    
    # Terminal text
    term_text = EvaluationReporter.render_terminal(report)
    assert "Overall Accuracy" in term_text
    assert "CONFUSION MATRIX" in term_text
    assert "CONFIDENCE CALIBRATION" in term_text

    # Markdown document
    md_text = EvaluationReporter.render_markdown(report)
    assert "# SENTINEL Model Evaluation" in md_text
    assert "Overall Accuracy" in md_text
    assert "Per-Class Action Performance" in md_text
