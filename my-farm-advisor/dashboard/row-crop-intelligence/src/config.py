"""Shared configuration for the row-crop intelligence dashboard."""

from __future__ import annotations

SKILL_NAME = "row-crop-intelligence"
SKILL_VERSION = "0.3.0"
PACKAGE_VERSION = "v3"

# One-decision framing shown at the top of the dashboard and recorded in the bundle manifest.
DECISION_NARRATIVE = "Integrated field intelligence — field inspection prioritization"
DECISION_QUESTION_TEMPLATE = (
    "Which core field should the grower inspect or prioritize first "
    "for the {decision_year} season — and what is driving that priority?"
)
DECISION_HORIZON_OFFSET_YEARS = 1
DECISION_GUARDRAIL = (
    "Screening and prioritization aid — not a yield prediction, economic forecast, or prescription."
)

# Core-field eligibility.
CORE_MIN_CROP_SHARE_PCT = 50.0

# NDVI scene filtering.
SENTINEL_MIN_VALID_FRACTION = 0.30

# Weather definitions (aligned with the existing EDA subskills).
GDD_BASE_C = 10.0
HEAT_THRESHOLD_C = 32.0
HEAT_STRESS_C = 35.0
DRY_DAY_MM = 1.0
CAMPAIGN_START_MONTH = 10
CAMPAIGN_END_MONTH = 4

# Score weights (all component scores are 0-100).
SOIL_WEIGHTS = {
    "om": 0.25,
    "ph": 0.20,
    "awc": 0.20,
    "cec": 0.15,
    "conservation": 0.20,
}
VIGOR_WEIGHTS = {
    "mean": 0.60,
    "peak": 0.25,
    "stability": 0.15,
}
INTELLIGENCE_WEIGHTS = {
    "vigor": 0.50,
    "soil": 0.30,
    "management": 0.20,
}

# Soil categorical scores.
DRAINAGE_SCORES = {
    "well drained": 100.0,
    "moderately well drained": 70.0,
    "somewhat poorly drained": 40.0,
    "poorly drained": 10.0,
    "excessively drained": 70.0,
}
EROSION_SCORES = {
    "low": 100.0,
    "moderate": 60.0,
    "high": 20.0,
}
ROTATION_CONFIDENCE_SCORES = {
    "high": 100.0,
    "medium": 70.0,
    "low": 40.0,
    "not_applicable": 0.0,
}

# Soil pH optimum used by the absolute pH component score.
PH_OPTIMUM = 6.8
PH_PENALTY_RANGE = 2.0

CURRENT_CROP_COLORS = {
    "Corn": "#f2c14e",
    "Soybeans": "#6a994e",
    "Other": "#8d99ae",
    "Non-agricultural": "#d9d9d9",
}
