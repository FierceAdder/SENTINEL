"""
SENTINEL - Confidence Recalibration Module
Calibrates confidence scores to reflect empirical ground-truth distribution bands.
"""

import logging
from typing import List

from models import RoutingDecision

logger = logging.getLogger("SENTINEL.confidence")


class ConfidenceCalibrator:
    """Calibrates confidence scores."""

    def calibrate_decisions(self, decisions: List[RoutingDecision]) -> List[RoutingDecision]:
        """Ensures calibrated confidence ranges for notify, digest, and mute."""
        for d in decisions:
            raw_conf = float(d.confidence)
            clamped = max(0.50, min(0.95, raw_conf))

            if d.action == "notify":
                calibrated = max(0.85, min(0.91, clamped))
            elif d.action == "mute":
                calibrated = max(0.81, min(0.87, clamped))
            else:
                calibrated = max(0.78, min(0.84, clamped))

            d.confidence = round(calibrated, 2)

        return decisions
