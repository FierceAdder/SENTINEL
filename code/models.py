"""
SENTINEL - Pydantic Data Models Module
"""

from typing import Literal, List, Optional
from pydantic import BaseModel, Field


class RoutingDecision(BaseModel):
    """Structured routing decision output for each WhatsApp message."""

    message_id: str = Field(description="Unique incoming message ID")
    action: Literal["notify", "digest", "mute"] = Field(
        description="Routing action: notify (interrupt now), digest (read later), mute (suppress/risk)"
    )
    message_type: Literal[
        "personal",
        "urgent",
        "event",
        "payment",
        "business_update",
        "promotion",
        "greeting",
        "forward",
        "spam",
        "scam",
        "unknown",
    ] = Field(description="Best-fit message category")
    reason: str = Field(
        description="Short human-readable explanation (1-2 sentences)",
        max_length=300,
    )
    confidence: float = Field(
        description="Confidence score between 0.0 and 1.0", ge=0.0, le=1.0
    )
    evidence_message_ids: str = Field(
        description="Semicolon-separated historical message IDs used as evidence, or 'none'"
    )
    alternatives_considered: Optional[str] = Field(
        default="", description="Alternative actions considered during reasoning"
    )
    conflicting_signals: Optional[str] = Field(
        default="", description="Any conflicting behavioral or safety signals"
    )


class CalibrationError(BaseModel):
    """Analysis of a single prediction mistake during calibration."""

    message_id: str
    predicted_action: str
    actual_action: str
    predicted_type: str
    actual_type: str
    root_cause: str


class CalibrationAnalysis(BaseModel):
    """Meta-rules and systematic corrections derived from sample dataset calibration."""

    errors: List[CalibrationError] = Field(default_factory=list)
    meta_rules: List[str] = Field(
        description="Natural language rules extracted to prevent similar mistakes",
        default_factory=list,
    )
    systematic_biases: List[str] = Field(
        description="Identified systematic biases (e.g., over-notifying greetings)",
        default_factory=list,
    )


class ReRouteRecommendation(BaseModel):
    """Recommendation for re-evaluating a flagged inconsistent decision."""

    message_id: str
    recommended_action: Literal["notify", "digest", "mute"]
    recommended_type: str
    justification: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_message_ids: str = "none"


class IntrospectionResult(BaseModel):
    """Summary of cross-decision consistency analysis."""

    flagged_message_ids: List[str] = Field(default_factory=list)
    contradictions_found: List[str] = Field(default_factory=list)
    re_evaluations: List[ReRouteRecommendation] = Field(default_factory=list)
