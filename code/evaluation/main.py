"""
SENTINEL Evaluation CLI Entry Point
Run automated model evaluations with precision/recall/F1, calibration analysis, and error breakdowns.

Usage:
  python3 code/evaluation/main.py                         # Evaluate sample_messages.csv
  python3 code/evaluation/main.py --smoke-test            # Quick smoke test on 3 samples
  python3 code/evaluation/main.py --predictions output.csv# Score predictions file
  python3 code/evaluation/main.py --markdown report.md    # Export to markdown
"""

import argparse
import logging
import sys
from pathlib import Path

# Ensure code directory is in sys.path
CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

import config
from evaluation.evaluator import EvaluatorEngine
from evaluation.reporter import EvaluationReporter

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("SENTINEL.eval_main")


def main():
    parser = argparse.ArgumentParser(description="SENTINEL ML Model Evaluation Suite")
    parser.add_argument(
        "--predictions",
        type=str,
        default=None,
        help="Path to an existing output.csv predictions file to evaluate against ground truth",
    )
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(config.SAMPLE_MESSAGES_CSV),
        help="Path to labeled dataset (default: dataset/sample_messages.csv)",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run a fast 3-sample smoke test to verify evaluation pipeline and exit",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit number of evaluation samples",
    )
    parser.add_argument(
        "--markdown",
        type=str,
        default=None,
        help="Path to export Markdown evaluation report (e.g. evaluation_report.md)",
    )

    args = parser.parse_args()

    engine = EvaluatorEngine()

    if args.smoke_test:
        logger.info("Executing evaluation smoke test on 3 samples...")
        report, failure_cases = engine.evaluate_dataset(Path(args.dataset), limit=3)
        print(EvaluationReporter.render_terminal(report, title="SENTINEL SMOKE TEST REPORT"))
        sys.exit(0)

    if args.predictions:
        pred_path = Path(args.predictions)
        if not pred_path.exists():
            logger.error(f"Predictions file not found: {pred_path}")
            sys.exit(1)
        logger.info(f"Evaluating predictions from {pred_path} against {args.dataset}...")
        report, failure_cases = engine.evaluate_predictions_file(pred_path, Path(args.dataset))
    else:
        logger.info(f"Running full model routing on {args.dataset}...")
        report, failure_cases = engine.evaluate_dataset(Path(args.dataset), limit=args.limit)

    # 1. Print Terminal Report
    term_report = EvaluationReporter.render_terminal(report)
    print(term_report)

    # 2. Export Markdown if requested
    if args.markdown:
        md_path = Path(args.markdown)
        md_content = EvaluationReporter.render_markdown(report, failure_cases=failure_cases)
        md_path.write_text(md_content, encoding="utf-8")
        logger.info(f"Exported Markdown evaluation report to {md_path}")


if __name__ == "__main__":
    main()
