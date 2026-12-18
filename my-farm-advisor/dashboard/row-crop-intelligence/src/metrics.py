"""Transparent metric formulas for the row-crop intelligence dashboard.

Every score in the dashboard is derived here so the bundle, the app and the
documentation share one definition.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from config import (
    DRAINAGE_SCORES,
    EROSION_SCORES,
    INTELLIGENCE_WEIGHTS,
    PH_OPTIMUM,
    PH_PENALTY_RANGE,
    ROTATION_CONFIDENCE_SCORES,
    SOIL_WEIGHTS,
    VIGOR_WEIGHTS,
)


def minmax_score(series: pd.Series) -> pd.Series:
    """Scale a series to 0-100 relative to the values passed in.

    A constant series returns the neutral value 50 so a non-discriminating
    indicator neither rewards nor penalizes any field.
    """
    values = pd.to_numeric(series, errors="coerce")
    low = values.min()
    high = values.max()
    if pd.isna(low) or pd.isna(high):
        return pd.Series(np.nan, index=series.index, dtype="float64")
    if high == low:
        return values.where(values.isna(), 50.0)
    return ((values - low) / (high - low) * 100.0).clip(0.0, 100.0)


def ph_absolute_score(ph: pd.Series) -> pd.Series:
    """Absolute pH suitability score (100 at pH 6.8, falling linearly to 0 at +/-2)."""
    values = pd.to_numeric(ph, errors="coerce")
    distance = (values - PH_OPTIMUM).abs() / PH_PENALTY_RANGE
    return ((1.0 - distance).clip(0.0, 1.0) * 100.0).round(1)


def soil_component_scores(soil: pd.DataFrame) -> pd.DataFrame:
    """Add INTA/SSURGO-based soil health component scores and total (0-100)."""
    out = soil.copy()
    out["om_score"] = minmax_score(out["avg_om_pct"]).round(1)
    out["ph_score"] = ph_absolute_score(out["avg_ph"])
    out["awc_score"] = minmax_score(out["total_aws_inches"]).round(1)
    out["cec_score"] = minmax_score(out["avg_cec"]).round(1)

    drainage = out["drainage_class"].astype(str).str.strip().str.lower().map(DRAINAGE_SCORES).fillna(50.0)
    erosion = out["erosion_risk"].astype(str).str.strip().str.lower().map(EROSION_SCORES).fillna(50.0)
    out["drainage_score"] = drainage.round(1)
    out["erosion_score"] = erosion.round(1)
    out["conservation_score"] = ((drainage + erosion) / 2.0).round(1)

    total = (
        out["om_score"] * SOIL_WEIGHTS["om"]
        + out["ph_score"] * SOIL_WEIGHTS["ph"]
        + out["awc_score"] * SOIL_WEIGHTS["awc"]
        + out["cec_score"] * SOIL_WEIGHTS["cec"]
        + out["conservation_score"] * SOIL_WEIGHTS["conservation"]
    )
    out["soil_health_score"] = total.round(1)
    return out


def add_field_year_scores(
    field_year: pd.DataFrame,
    soil_scores: pd.DataFrame,
) -> pd.DataFrame:
    """Compute vigor, management and overall intelligence scores per field-year.

    Vigor components are normalized relative to the core fields present in
    the same year. Soil is attached from the per-field soil score table.
    Management uses the selected crop year's managed-crop share plus the
    field-level rotation diversity and confidence from the rotation table.
    """
    df = field_year.merge(
        soil_scores[
            [
                "field_id",
                "soil_health_score",
                "om_score",
                "ph_score",
                "awc_score",
                "cec_score",
                "conservation_score",
            ]
        ],
        on="field_id",
        how="left",
    )

    scored_parts: list[pd.DataFrame] = []
    for year, part in df.groupby("year", sort=True):
        part = part.copy()
        part["ndvi_mean_score"] = minmax_score(part["ndvi_mean"]).round(1)
        part["ndvi_peak_score"] = minmax_score(part["ndvi_p95"]).round(1)
        part["ndvi_stability_score"] = minmax_score(-part["ndvi_cv"]).round(1)
        part["vigor_score"] = (
            part["ndvi_mean_score"] * VIGOR_WEIGHTS["mean"]
            + part["ndvi_peak_score"] * VIGOR_WEIGHTS["peak"]
            + part["ndvi_stability_score"] * VIGOR_WEIGHTS["stability"]
        ).round(1)

        diversity = pd.to_numeric(part.get("crop_diversity"), errors="coerce")
        part["diversity_score"] = ((diversity.clip(lower=1) - 1.0) / 2.0 * 100.0).clip(0, 100).fillna(0.0).round(1)
        confidence = (
            part.get("rotation_confidence", pd.Series(index=part.index, dtype=object))
            .astype(str)
            .str.strip()
            .str.lower()
            .map(ROTATION_CONFIDENCE_SCORES)
            .fillna(0.0)
        )
        part["rotation_confidence_score"] = confidence.round(1)
        part["management_score"] = (
            part["managed_crop_share_pct"].clip(0, 100) * 0.50
            + part["diversity_score"] * 0.30
            + part["rotation_confidence_score"] * 0.20
        ).round(1)

        part["intelligence_score"] = (
            part["vigor_score"] * INTELLIGENCE_WEIGHTS["vigor"]
            + part["soil_health_score"].fillna(50.0) * INTELLIGENCE_WEIGHTS["soil"]
            + part["management_score"] * INTELLIGENCE_WEIGHTS["management"]
        ).round(1)
        scored_parts.append(part)

    result = pd.concat(scored_parts, ignore_index=True)
    return result.sort_values(["year", "field_id"]).reset_index(drop=True)


def formula_manifest() -> dict:
    """JSON-serialisable description of every score definition."""
    return {
        "core_field_rule": {
            "requires": [
                "managed crop share >= 50% in the latest MNC/CDL year",
                "soil survey summary row available (INTA/SSURGO farm table)",
                "latest-year NDVI year composite available",
            ],
            "min_managed_crop_share_pct": 50.0,
        },
        "soil_health_score": {
            "scale": "0-100",
            "weights": SOIL_WEIGHTS,
            "components": {
                "om_score": "min-max normalized avg organic matter % across core fields",
                "ph_score": "absolute score: 100 at pH 6.8, falling linearly to 0 at pH 4.8 or 8.8",
                "awc_score": "min-max normalized total available water storage (inches) across core fields",
                "cec_score": "min-max normalized avg CEC across core fields",
                "conservation_score": "mean of drainage and erosion categorical scores",
            },
            "drainage_scores": DRAINAGE_SCORES,
            "erosion_scores": EROSION_SCORES,
            "constant_series_rule": "min-max helper returns neutral 50 when all values are equal",
        },
        "vigor_score": {
            "scale": "0-100",
            "weights": VIGOR_WEIGHTS,
            "components": {
                "ndvi_mean_score": "min-max normalized composite NDVI mean across core fields in the same year",
                "ndvi_peak_score": "min-max normalized composite NDVI p95 (peak proxy) across core fields in the same year",
                "ndvi_stability_score": "min-max normalized inverse within-field NDVI CV (lower CV is better)",
            },
        },
        "management_score": {
            "scale": "0-100",
            "weights": {"managed_crop_share": 0.50, "diversity": 0.30, "rotation_confidence": 0.20},
            "components": {
                "managed_crop_share": "100 - non-agricultural share in the selected MNC/CDL crop year",
                "diversity_score": "linear 0-100 from crop diversity 1 to 3 (rotation table)",
                "rotation_confidence_score": ROTATION_CONFIDENCE_SCORES,
            },
        },
        "intelligence_score": {
            "scale": "0-100",
            "weights": INTELLIGENCE_WEIGHTS,
            "components": {
                "vigor_score": "2025/selected-year crop vigor score",
                "soil_health_score": "INTA/SSURGO soil health score",
                "management_score": "cropland share, crop diversity and rotation confidence",
            },
        },
        "weather_metrics": {
            "gdd": "daily max(T2M - 10, 0), summed; daily mean T2M as in eda-field-comparison",
            "heat_days": "days with T2M_MAX >= 32 C (stress days >= 35 C also counted)",
            "dry_spell": "longest run of consecutive days with PRECTOTCORR < 1 mm",
            "campaign": "Oct 1 prior year - Apr 30 crop year; 2020/21 partial because weather starts 2021-01-01",
        },
    }
