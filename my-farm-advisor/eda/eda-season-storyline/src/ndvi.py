"""Sentinel-2 NDVI scene loading and season-shape metrics.

The pipeline clips every scene to the field polygon, masks off-field pixels to
nodata, and writes ``*_ndvi.tif`` beside the red/NIR/SCL rasters.  The field
mean is therefore the mean of the finite pixels in that raster; no extra
zonal mask is needed (the polygon share of the clip window is already nodata).

Only Sentinel-2 is read.  The runtime also carries Landsat NDVI rasters, but
they do not reproduce from their own red/NIR bands — on ``ia-r3`` 2024-07-12
the stored Landsat NDVI is 0.859 while ``(NIR-R)/(NIR+R)`` on the paired bands
gives 0.439, and the same near-2x offset appears on ``il-r1`` and ``ne-r1``.
Mixing the two sensors would inject that offset into the season curve, so the
workflow stays on the assignment's recommended source.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from datasets import pipeline_root

#: Sentinel-2 scenes below this valid-pixel share are dropped as unusable.
DEFAULT_MIN_VALID_FRACTION = 0.30

#: A "scene" cloud-cover share above this is flagged on the panel.  The value
#: is tile-level metadata, not a per-field cloud measurement.
CLOUD_FLAG_PCT = 20.0


@dataclass
class SceneLoad:
    """In-season scenes plus the audit trail of what was excluded."""

    scenes: pd.DataFrame
    outside_season: list[dict] = field(default_factory=list)
    dropped: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    manifest_path: Path | None = None
    years_in_manifest: list[int] = field(default_factory=list)


def sentinel_manifest_path(field_dir: Path) -> Path:
    path = field_dir / "satellite" / "sentinel" / "manifest.json"
    if not path.exists():
        raise FileNotFoundError(
            f"Sentinel manifest not found: {path}; run the satellite step first"
        )
    return path


def _field_mean(path: Path) -> tuple[float, float]:
    """Return ``(mean NDVI, valid fraction)`` for a polygon-masked scene."""
    import rasterio

    with rasterio.open(path) as dataset:
        band = dataset.read(1).astype("float32")
        if dataset.nodata is not None and np.isfinite(dataset.nodata):
            band[band == dataset.nodata] = np.nan
    band[~np.isfinite(band)] = np.nan
    band[(band < -1.0) | (band > 1.0)] = np.nan
    total = band.size
    valid = int(np.count_nonzero(~np.isnan(band)))
    valid_fraction = valid / total if total else 0.0
    mean = float(np.nanmean(band)) if valid else float("nan")
    return mean, valid_fraction


def load_sentinel_scenes(
    field_dir: Path,
    year: int,
    season_start: date,
    season_end: date,
    min_valid_fraction: float = DEFAULT_MIN_VALID_FRACTION,
) -> SceneLoad:
    """Load one year of Sentinel-2 NDVI field means, filtered to the season."""
    manifest_path = sentinel_manifest_path(field_dir)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = [y for y in manifest.get("years", []) if int(y.get("year", -1)) == int(year)]
    if not entries:
        raise FileNotFoundError(
            f"{manifest_path}: no Sentinel year entry for {year}"
        )

    root = pipeline_root()  # scene paths in the manifest are runtime-relative
    rows: list[dict] = []
    outside: list[dict] = []
    dropped: list[dict] = []
    warnings: list[str] = []

    for scene in entries[0].get("scenes", []):
        raw_date = scene.get("scene_date")
        ndvi_rel = scene.get("ndvi_tif")
        if not raw_date or not ndvi_rel:
            warnings.append(f"{year}: scene without date or NDVI path skipped")
            continue
        scene_date = pd.Timestamp(raw_date).normalize()
        payload = {
            "scene_id": scene.get("scene_id", ""),
            "scene_date": scene_date.date().isoformat(),
            "cloud_cover": float(scene.get("cloud_cover") or 0.0),
        }
        in_season = season_start <= scene_date.date() <= season_end
        if not in_season:
            outside.append(payload)
            continue
        path = root / ndvi_rel
        if not path.exists():
            dropped.append({**payload, "reason": "ndvi raster missing"})
            continue
        mean, valid_fraction = _field_mean(path)
        if not np.isfinite(mean) or valid_fraction < min_valid_fraction:
            dropped.append(
                {
                    **payload,
                    "reason": (
                        f"valid pixels {valid_fraction:.1%} < "
                        f"{min_valid_fraction:.0%} of the clip"
                    ),
                    "valid_fraction": round(valid_fraction, 4),
                }
            )
            continue
        rows.append(
            {
                **payload,
                "scene_date": scene_date,
                "ndvi": round(mean, 4),
                "valid_fraction": round(valid_fraction, 4),
                "path": ndvi_rel,
            }
        )

    scenes = pd.DataFrame(rows)
    if not scenes.empty:
        scenes = scenes.sort_values("scene_date").reset_index(drop=True)
    else:
        warnings.append(
            f"{year}: no usable Sentinel-2 scene inside "
            f"{season_start.isoformat()}..{season_end.isoformat()}"
        )
    return SceneLoad(
        scenes=scenes,
        outside_season=outside,
        dropped=dropped,
        warnings=warnings,
        manifest_path=manifest_path,
        years_in_manifest=[
            int(y.get("year")) for y in manifest.get("years", []) if y.get("year")
        ],
    )


def season_integral(scenes: pd.DataFrame) -> float:
    """Trapezoidal NDVI integral over the observed season, in NDVI·days."""
    if len(scenes) < 2:
        return float("nan")
    dates = scenes["scene_date"]
    values = scenes["ndvi"].to_numpy(dtype="float64")
    days = (dates.iloc[1:].reset_index(drop=True) - dates.iloc[:-1].reset_index(drop=True)).dt.days
    areas = (values[1:] + values[:-1]) / 2.0 * days.to_numpy(dtype="float64")
    return float(areas.sum())


def peak(scenes: pd.DataFrame) -> dict | None:
    if scenes.empty:
        return None
    index = scenes["ndvi"].idxmax()
    row = scenes.loc[index]
    return {
        "date": row["scene_date"].date().isoformat(),
        "ndvi": float(row["ndvi"]),
        "scene_id": row.get("scene_id", ""),
    }


def _pair_rates(scenes: pd.DataFrame) -> pd.DataFrame:
    if len(scenes) < 2:
        return pd.DataFrame(columns=["start", "end", "delta", "days", "rate"])
    left = scenes.iloc[:-1].reset_index(drop=True)
    right = scenes.iloc[1:].reset_index(drop=True)
    frame = pd.DataFrame(
        {
            "start": left["scene_date"],
            "end": right["scene_date"],
            "start_ndvi": left["ndvi"],
            "end_ndvi": right["ndvi"],
        }
    )
    frame["days"] = (frame["end"] - frame["start"]).dt.days
    frame["delta"] = frame["end_ndvi"] - frame["start_ndvi"]
    frame["rate"] = frame["delta"] / frame["days"].clip(lower=1)
    return frame


def green_up(scenes: pd.DataFrame) -> dict | None:
    """Fastest NDVI increase whose end date falls on or before 31 July."""
    rates = _pair_rates(scenes)
    if rates.empty:
        return None
    window = rates.loc[rates["end"].dt.month <= 7]
    if window.empty:
        return None
    row = window.loc[window["rate"].idxmax()]
    return {
        "start": row["start"].date().isoformat(),
        "end": row["end"].date().isoformat(),
        "start_ndvi": float(row["start_ndvi"]),
        "end_ndvi": float(row["end_ndvi"]),
        "delta": float(row["delta"]),
        "rate": float(row["rate"]),
        "days": int(row["days"]),
    }


def steepest_drop(scenes: pd.DataFrame) -> dict | None:
    """Fastest NDVI decline whose start date falls on or after 1 August."""
    rates = _pair_rates(scenes)
    if rates.empty:
        return None
    window = rates.loc[rates["start"].dt.month >= 8]
    if window.empty:
        return None
    row = window.loc[window["rate"].idxmin()]
    return {
        "start": row["start"].date().isoformat(),
        "end": row["end"].date().isoformat(),
        "start_ndvi": float(row["start_ndvi"]),
        "end_ndvi": float(row["end_ndvi"]),
        "delta": float(row["delta"]),
        "rate": float(row["rate"]),
        "days": int(row["days"]),
    }


def scene_gaps(scenes: pd.DataFrame) -> dict:
    """Scene count and the longest gap between consecutive in-season scenes."""
    if len(scenes) < 2:
        return {"scene_count": int(len(scenes)), "max_gap_days": None, "max_gap": None}
    # ``.iloc`` slices keep their original labels, so subtracting them directly
    # would align row-for-row (every gap 0 days).  Compare positionally.
    dates = scenes["scene_date"].reset_index(drop=True)
    gaps = dates.iloc[1:].to_numpy() - dates.iloc[:-1].to_numpy()
    days = pd.Series(gaps).dt.days
    index = int(days.idxmax())
    return {
        "scene_count": int(len(scenes)),
        "max_gap_days": int(days.iloc[index]),
        "max_gap": {
            "start": dates.iloc[index].date().isoformat(),
            "end": dates.iloc[index + 1].date().isoformat(),
        },
    }
