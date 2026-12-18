"""Build the compact dashboard bundle from the farm runtime outputs.

The dashboard never reads the raw per-field rasters, scenes or raw tables while
it runs.  This module turns the approved runtime artefacts into small,
self-describing CSV/GeoJSON/JSON/PNG files under:

    <runtime>/data-pipeline/growers/<grower>/farms/<farm>/derived/dashboards/row-crop-intelligence/
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio

from config import (
    CAMPAIGN_END_MONTH,
    CAMPAIGN_START_MONTH,
    CORE_MIN_CROP_SHARE_PCT,
    DECISION_GUARDRAIL,
    DECISION_HORIZON_OFFSET_YEARS,
    DECISION_NARRATIVE,
    DECISION_QUESTION_TEMPLATE,
    DRY_DAY_MM,
    GDD_BASE_C,
    HEAT_STRESS_C,
    HEAT_THRESHOLD_C,
    PACKAGE_VERSION,
    SENTINEL_MIN_VALID_FRACTION,
    SKILL_NAME,
    SKILL_VERSION,
)
from metrics import add_field_year_scores, formula_manifest, soil_component_scores


class BundleError(RuntimeError):
    """Raised when required runtime inputs are missing."""


def pipeline_root() -> Path:
    raw = os.environ.get("DATA_PIPELINE_DATA_ROOT", "~/my-farm-advisor-runtime")
    return Path(raw).expanduser().resolve() / "data-pipeline"


def resolve_farm(grower_slug: str, farm_slug: str | None = None) -> Path:
    farms_root = pipeline_root() / "growers" / grower_slug / "farms"
    if not farms_root.exists():
        raise BundleError(f"Grower tree not found: {farms_root}")
    if farm_slug:
        farm = farms_root / farm_slug
        if not farm.exists():
            raise BundleError(f"Farm not found: {farm}")
        return farm
    farms = [p for p in sorted(farms_root.iterdir()) if (p / "fields").exists()]
    if not farms:
        raise BundleError(f"No farms with fields under {farms_root}")
    return farms[0]


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def _write_geojson(path: Path, gdf: gpd.GeoDataFrame) -> None:
    payload = json.loads(gdf.to_crs(4326).to_json(drop_id=True))
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")


def _find_one(directory: Path, pattern: str, label: str) -> Path:
    matches = sorted(glob.glob(str(directory / pattern)))
    if not matches:
        raise BundleError(f"Missing {label}: no file matching {directory / pattern}")
    return Path(matches[0])


def _read_field_meta(farm_dir: Path) -> pd.DataFrame:
    rows = []
    for field_dir in sorted((farm_dir / "fields").iterdir()):
        field_json = field_dir / "field.json"
        if not field_dir.is_dir() or not field_json.exists():
            continue
        meta = json.loads(field_json.read_text(encoding="utf-8"))
        rows.append(
            {
                "field_id": meta.get("field_id") or meta.get("field_slug") or field_dir.name,
                "display_name": meta.get("display_name") or field_dir.name,
                "field_json_crop": meta.get("crop_name") if meta.get("crop_name") not in (None, "", "Unknown") else None,
                "area_acres": meta.get("area_acres"),
                "area_ha": meta.get("area_ha"),
                "country": meta.get("country"),
                "state": meta.get("state"),
            }
        )
    if not rows:
        raise BundleError(f"No field.json files under {farm_dir / 'fields'}")
    return pd.DataFrame(rows)


def _load_crop_history(farm_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    path = _find_one(
        farm_dir / "derived" / "tables",
        "*_cdl_2021_2025_full_composition.csv",
        "farm crop composition table",
    )
    raw = pd.read_csv(path)
    if "field_id" not in raw.columns or "year" not in raw.columns:
        raise BundleError(f"Unexpected crop composition schema in {path}")

    seasons = raw["season"].astype(str).str.lower() if "season" in raw.columns else pd.Series("", index=raw.index)
    if (seasons == "summer").any():
        raw = raw.loc[seasons == "summer"].copy()

    def crop_class(name: object) -> str:
        text = str(name).strip().lower()
        if "non-agric" in text or text in {"non_crop", "noncrop", "pasture"}:
            return "Non-agricultural"
        if text in {"corn", "maize"}:
            return "Corn"
        if text in {"soybean", "soybeans", "soy"}:
            return "Soybeans"
        return "Other"

    raw["crop_class"] = raw["crop_name"].map(crop_class)
    raw["pct"] = pd.to_numeric(raw["pct"], errors="coerce").fillna(0.0)

    wide = (
        raw.groupby(["field_id", "year", "crop_class"], as_index=False)["pct"]
        .sum()
        .pivot(index=["field_id", "year"], columns="crop_class", values="pct")
        .fillna(0.0)
        .reset_index()
    )
    for col in ("Corn", "Soybeans", "Other", "Non-agricultural"):
        if col not in wide.columns:
            wide[col] = 0.0
    wide = wide[["field_id", "year", "Corn", "Soybeans", "Other", "Non-agricultural"]]
    wide["year"] = wide["year"].astype(int)
    wide["managed_crop_share_pct"] = (100.0 - wide["Non-agricultural"]).clip(0.0, 100.0).round(1)

    long_parts = []
    for cls in ("Corn", "Soybeans", "Other", "Non-agricultural"):
        part = wide[["field_id", "year", cls]].rename(columns={cls: "pct"})
        part["crop_class"] = cls
        long_parts.append(part)
    long_df = pd.concat(long_parts, ignore_index=True)[["field_id", "year", "crop_class", "pct"]]
    long_df["pct"] = long_df["pct"].round(2)
    long_df = long_df.sort_values(["field_id", "year", "crop_class"]).reset_index(drop=True)

    crop_year_rows = []
    for (field_id, year), group in wide.groupby(["field_id", "year"], sort=True):
        classes = ["Corn", "Soybeans", "Other", "Non-agricultural"]
        values = {c: float(group.iloc[0][c]) for c in classes}
        dominant = max(classes, key=lambda c: values[c])
        crop_year_rows.append(
            {
                "field_id": field_id,
                "year": int(year),
                "dominant_crop": dominant,
                "dominant_share_pct": round(values[dominant], 1),
                "managed_crop_share_pct": round(float(group.iloc[0]["managed_crop_share_pct"]), 1),
                "corn_pct": round(values["Corn"], 1),
                "soybean_pct": round(values["Soybeans"], 1),
                "other_crop_pct": round(values["Other"], 1),
                "non_agricultural_pct": round(values["Non-agricultural"], 1),
            }
        )
    crop_year = pd.DataFrame(crop_year_rows).sort_values(["field_id", "year"]).reset_index(drop=True)
    source = ",".join(sorted(set(raw.get("crop_source", pd.Series(dtype=str)).dropna().astype(str))))
    return long_df, crop_year, source


def _read_rotation(farm_dir: Path) -> pd.DataFrame:
    path = _find_one(farm_dir / "derived" / "tables", "*_crop_rotation.csv", "crop rotation table")
    rot = pd.read_csv(path)
    for col in ("field_id", "rotation_sequence", "crop_diversity", "rotation_confidence"):
        if col not in rot.columns:
            rot[col] = np.nan
    keep = [
        c
        for c in (
            "field_id",
            "rotation_sequence",
            "crop_diversity",
            "rotation_confidence",
            "current_crop",
            "cropland_years",
            "non_crop_years",
            "non_agricultural_years",
            "predicted_next_crop",
            "rotation_outlook",
        )
        if c in rot.columns
    ]
    return rot[keep].copy()


def _read_soil_summary(farm_dir: Path) -> pd.DataFrame:
    path = _find_one(farm_dir / "derived" / "tables", "*_ssurgo_summary.csv", "farm soil summary table")
    soil = pd.read_csv(path)
    if "field_id" not in soil.columns:
        raise BundleError(f"Soil summary table lacks field_id: {path}")
    return soil


def _ndvi_composite_stats(path: Path) -> dict:
    with rasterio.open(path) as ds:
        arr = ds.read(1, masked=True).astype("float64")
        values = np.asarray(arr.compressed(), dtype="float64")
    values = values[np.isfinite(values) & (values >= -1.0) & (values <= 1.0)]
    if values.size == 0:
        return {
            "ndvi_mean": np.nan,
            "ndvi_p10": np.nan,
            "ndvi_p50": np.nan,
            "ndvi_p90": np.nan,
            "ndvi_p95": np.nan,
            "ndvi_std": np.nan,
            "ndvi_cv": np.nan,
            "ndvi_valid_pixels": 0,
        }
    mean = float(values.mean())
    std = float(values.std(ddof=0))
    p10, p50, p90, p95 = np.percentile(values, [10, 50, 90, 95])
    return {
        "ndvi_mean": round(mean, 4),
        "ndvi_p10": round(float(p10), 4),
        "ndvi_p50": round(float(p50), 4),
        "ndvi_p90": round(float(p90), 4),
        "ndvi_p95": round(float(p95), 4),
        "ndvi_std": round(std, 4),
        "ndvi_cv": round(std / mean, 4) if mean else np.nan,
        "ndvi_valid_pixels": int(values.size),
    }


def _load_ndvi_yearly(farm_dir: Path, fields: list[str]) -> pd.DataFrame:
    rows = []
    for field_id in fields:
        features = farm_dir / "fields" / field_id / "derived" / "features"
        for path in sorted(features.glob("ndvi_year_*_composite.tif")):
            try:
                year = int(path.stem.split("_")[2])
            except (IndexError, ValueError):
                continue
            stats = _ndvi_composite_stats(path)
            rows.append(
                {
                    "field_id": field_id,
                    "year": year,
                    **stats,
                    "composite_relpath": str(path.relative_to(pipeline_root())),
                }
            )
    if not rows:
        raise BundleError("No NDVI yearly composites found for the selected fields")
    return pd.DataFrame(rows).sort_values(["field_id", "year"]).reset_index(drop=True)


def _scene_field_mean(path: Path) -> tuple[float, float]:
    with rasterio.open(path) as ds:
        band = ds.read(1).astype("float32")
        if ds.nodata is not None and np.isfinite(ds.nodata):
            band[band == ds.nodata] = np.nan
    band[~np.isfinite(band)] = np.nan
    band[(band < -1.0) | (band > 1.0)] = np.nan
    total = band.size
    valid = int(np.count_nonzero(~np.isnan(band)))
    fraction = valid / total if total else 0.0
    mean = float(np.nanmean(band)) if valid else float("nan")
    return mean, fraction


def _load_sentinel_timeseries(farm_dir: Path, fields: list[str]) -> pd.DataFrame:
    root = pipeline_root()
    rows = []
    for field_id in fields:
        manifest_path = farm_dir / "fields" / field_id / "satellite" / "sentinel" / "manifest.json"
        if not manifest_path.exists():
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for year_entry in manifest.get("years", []):
            for scene in year_entry.get("scenes", []):
                scene_date = scene.get("scene_date")
                ndvi_rel = scene.get("ndvi_tif")
                if not scene_date or not ndvi_rel:
                    continue
                path = root / ndvi_rel
                if not path.exists():
                    continue
                mean, fraction = _scene_field_mean(path)
                if not np.isfinite(mean) or fraction < SENTINEL_MIN_VALID_FRACTION:
                    continue
                rows.append(
                    {
                        "field_id": field_id,
                        "date": pd.Timestamp(scene_date).date().isoformat(),
                        "year": int(year_entry.get("year") or pd.Timestamp(scene_date).year),
                        "ndvi": round(mean, 4),
                        "valid_fraction": round(fraction, 4),
                        "cloud_cover_pct": round(float(scene.get("cloud_cover") or 0.0), 2),
                    }
                )
    if not rows:
        return pd.DataFrame(columns=["field_id", "date", "year", "ndvi", "valid_fraction", "cloud_cover_pct"])
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    # Collapse duplicate dates per field (e.g. overlapping tiles) to a mean scene mean.
    out = (
        df.groupby(["field_id", "date"], as_index=False)
        .agg(
            ndvi=("ndvi", "mean"),
            valid_fraction=("valid_fraction", "max"),
            cloud_cover_pct=("cloud_cover_pct", "min"),
        )
        .sort_values(["field_id", "date"])
    )
    out["year"] = out["date"].dt.year
    out["ndvi"] = out["ndvi"].round(4)
    out["valid_fraction"] = out["valid_fraction"].round(4)
    out["date"] = out["date"].dt.date.astype(str)
    return out[["field_id", "date", "year", "ndvi", "valid_fraction", "cloud_cover_pct"]]


def _longest_dry_spell(rain: pd.Series) -> int:
    longest = 0
    current = 0
    for value in pd.to_numeric(rain, errors="coerce").fillna(0.0):
        if value < DRY_DAY_MM:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return int(longest)


def _load_weather(farm_dir: Path) -> dict[str, pd.DataFrame]:
    path = _find_one(
        farm_dir / "derived" / "tables",
        "*_weather_2021_2025.csv",
        "farm daily weather table",
    )
    raw = pd.read_csv(path)
    raw["date"] = pd.to_datetime(raw["date"])
    fields = sorted(raw["field_id"].dropna().astype(str).unique()) if "field_id" in raw.columns else []
    source_field = fields[0] if fields else ""
    daily = raw[raw["field_id"].astype(str) == source_field].copy() if source_field else raw.copy()
    daily = daily.sort_values("date").reset_index(drop=True)

    # Verify whether all fields share one weather series.
    uniform = True
    if fields and "PRECTOTCORR" in raw.columns and len(fields) > 1:
        pivot = raw.pivot_table(index="date", columns="field_id", values="PRECTOTCORR", aggfunc="mean")
        uniform = bool(np.nanmax(np.nanmax(pivot, axis=1) - np.nanmin(pivot, axis=1)) == 0)

    cols = [
        "date",
        "T2M",
        "T2M_MAX",
        "T2M_MIN",
        "PRECTOTCORR",
        "ALLSKY_SFC_SW_DWN",
        "RH2M",
        "WS10M",
    ]
    daily = daily[[c for c in cols if c in daily.columns]].copy()
    for col in cols[1:]:
        if col in daily:
            daily[col] = pd.to_numeric(daily[col], errors="coerce")
    daily["year"] = daily["date"].dt.year

    daily["gdd"] = (daily["T2M"] - GDD_BASE_C).clip(lower=0.0)

    annual_rows = []
    monthly_rows = []
    for year, part in daily.groupby("year", sort=True):
        annual_rows.append(
            {
                "year": int(year),
                "rain_mm": round(float(part["PRECTOTCORR"].sum()), 1),
                "tmean_c": round(float(part["T2M"].mean()), 2),
                "tmax_mean_c": round(float(part["T2M_MAX"].mean()), 2),
                "tmin_mean_c": round(float(part["T2M_MIN"].mean()), 2),
                "gdd_base10": round(float(part["gdd"].sum()), 1),
                "heat_days_32": int((part["T2M_MAX"] >= HEAT_THRESHOLD_C).sum()),
                "heat_days_35": int((part["T2M_MAX"] >= HEAT_STRESS_C).sum()),
                "dry_spell_max_days": _longest_dry_spell(part["PRECTOTCORR"]),
                "wet_days": int((part["PRECTOTCORR"] >= 1.0).sum()),
            }
        )
        part = part.copy()
        part["month"] = part["date"].dt.month
        for month, group in part.groupby("month", sort=True):
            monthly_rows.append(
                {
                    "year": int(year),
                    "month": int(month),
                    "rain_mm": round(float(group["PRECTOTCORR"].sum()), 1),
                    "tmean_c": round(float(group["T2M"].mean()), 2),
                    "tmax_mean_c": round(float(group["T2M_MAX"].mean()), 2),
                    "tmin_mean_c": round(float(group["T2M_MIN"].mean()), 2),
                    "gdd_base10": round(float(group["gdd"].sum()), 1),
                }
            )

    annual = pd.DataFrame(annual_rows)
    monthly = pd.DataFrame(monthly_rows)

    min_date = daily["date"].min()
    max_date = daily["date"].max()
    campaign_rows = []
    campaign_daily_parts = []
    for crop_year in sorted(daily["year"].unique()):
        nominal_start = pd.Timestamp(year=int(crop_year) - 1, month=CAMPAIGN_START_MONTH, day=1)
        nominal_end = pd.Timestamp(year=int(crop_year), month=CAMPAIGN_END_MONTH, day=30)
        start = max(nominal_start, min_date)
        end = min(nominal_end, max_date)
        complete = bool(start == nominal_start and end == nominal_end)
        part = daily[(daily["date"] >= start) & (daily["date"] <= end)].copy()
        if part.empty:
            continue
        part = part.sort_values("date")
        part["gdd_cum"] = part["gdd"].cumsum()
        part["rain_cum"] = part["PRECTOTCORR"].cumsum()
        label = f"{int(crop_year) - 1}/{str(int(crop_year))[-2:]}"

        # Anchor dates on a common Oct->Apr axis for comparable campaign curves.
        def anchor(ts: pd.Timestamp) -> pd.Timestamp:
            anchor_year = 2004 if ts.month <= CAMPAIGN_END_MONTH else 2003
            return pd.Timestamp(year=anchor_year, month=ts.month, day=ts.day)

        part["anchor_date"] = part["date"].map(anchor)
        part["crop_year"] = int(crop_year)
        part["campaign"] = label
        part["complete"] = complete
        campaign_rows.append(
            {
                "crop_year": int(crop_year),
                "campaign": label,
                "start": start.date().isoformat(),
                "end": end.date().isoformat(),
                "complete": complete,
                "days": int(len(part)),
                "rain_mm": round(float(part["PRECTOTCORR"].sum()), 1),
                "tmean_c": round(float(part["T2M"].mean()), 2),
                "gdd_base10": round(float(part["gdd"].sum()), 1),
                "heat_days_32": int((part["T2M_MAX"] >= HEAT_THRESHOLD_C).sum()),
                "heat_days_35": int((part["T2M_MAX"] >= HEAT_STRESS_C).sum()),
                "dry_spell_max_days": _longest_dry_spell(part["PRECTOTCORR"]),
            }
        )
        campaign_daily_parts.append(
            part[
                [
                    "date",
                    "anchor_date",
                    "crop_year",
                    "gdd",
                    "gdd_cum",
                    "PRECTOTCORR",
                    "rain_cum",
                    "T2M",
                    "T2M_MAX",
                    "T2M_MIN",
                    "campaign",
                    "complete",
                ]
            ]
        )

    campaign = pd.DataFrame(campaign_rows)
    campaign_daily = (
        pd.concat(campaign_daily_parts, ignore_index=True)
        if campaign_daily_parts
        else pd.DataFrame()
    )
    if not campaign_daily.empty:
        campaign_daily["date"] = campaign_daily["date"].dt.date.astype(str)
        campaign_daily["anchor_date"] = campaign_daily["anchor_date"].dt.date.astype(str)

    return {
        "daily": daily.drop(columns=["year", "gdd"], errors="ignore").assign(source_field=source_field),
        "annual": annual,
        "monthly": monthly,
        "campaign": campaign,
        "campaign_daily": campaign_daily,
        "uniform_across_fields": uniform,
        "source_field": source_field,
        "source_path": path,
    }


def _load_soilgrids(farm_dir: Path, fields: list[str]) -> pd.DataFrame:
    root = pipeline_root()
    path = root / "shared" / "soilgrids" / "tables" / "soilgrids_field_stats.parquet"
    if not path.exists():
        return pd.DataFrame(columns=["field_id"])
    stats = pd.read_parquet(path)
    keep_bands = ["phh2o", "clay", "sand", "silt", "cec", "bdod"]
    depth_weight = {"0-5cm": 5.0, "5-15cm": 10.0, "15-30cm": 15.0}
    sub = stats[stats["field_id"].isin(fields) & stats["band"].isin(keep_bands)].copy()
    sub = sub[sub["depth"].isin(depth_weight)]
    if sub.empty:
        return pd.DataFrame(columns=["field_id"])
    sub["weight"] = sub["depth"].map(depth_weight)
    sub["mean"] = pd.to_numeric(sub["mean"], errors="coerce")
    rows = []
    for (field_id, band), group in sub.groupby(["field_id", "band"]):
        valid = group.dropna(subset=["mean"])
        if valid.empty:
            continue
        weighted = float(np.average(valid["mean"], weights=valid["weight"]))
        rows.append(
            {
                "field_id": field_id,
                "band": band,
                "unit": str(valid["unit"].iloc[0]) if "unit" in valid.columns else "",
                "mean_0_30cm": round(weighted, 2),
            }
        )
    long = pd.DataFrame(rows)
    if long.empty:
        return pd.DataFrame(columns=["field_id"])
    wide = long.pivot(index="field_id", columns="band", values="mean_0_30cm").reset_index()
    rename = {
        "phh2o": "sg_ph",
        "clay": "sg_clay_pct",
        "sand": "sg_sand_pct",
        "silt": "sg_silt_pct",
        "cec": "sg_cec",
        "bdod": "sg_bdod",
    }
    wide = wide.rename(columns=rename)
    for col in rename.values():
        if col not in wide.columns:
            wide[col] = np.nan
    return wide[["field_id", *rename.values()]]


def _soil_polygons(farm_dir: Path, fields: list[str]) -> gpd.GeoDataFrame:
    parts = []
    for field_id in fields:
        path = farm_dir / "fields" / field_id / "soil" / "ssurgo_soil_types.geojson"
        if not path.exists():
            continue
        gdf = gpd.read_file(path, engine="pyogrio")
        if gdf.empty:
            continue
        gdf = gdf.to_crs(4326)
        slim = gpd.GeoDataFrame(geometry=gdf.geometry.copy(), crs=gdf.crs)
        slim["poly_id"] = [f"{field_id}_{i}" for i in range(len(gdf))]
        slim["field_id"] = field_id
        for target, candidates in {
            "muname": ["muname", "map_unit_name"],
            "mukey": ["mukey", "map_unit_key"],
            "map_unit_share_pct": ["map_unit_share_pct"],
            "om_r": ["om_r"],
            "ph_r": ["ph1to1h2o_r", "ph_r"],
            "clay_r": ["claytotal_r", "clay_r"],
            "sand_r": ["sandtotal_r", "sand_r"],
            "awc_r": ["awc_r"],
            "drainagecl": ["drainagecl"],
            "soil_source": ["soil_source"],
        }.items():
            value_col = next((c for c in candidates if c in gdf.columns), None)
            slim[target] = gdf[value_col] if value_col else None
        parts.append(slim)
    if not parts:
        return gpd.GeoDataFrame(
            columns=["poly_id", "field_id", "geometry"],
            geometry="geometry",
            crs=4326,
        )
    return gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), geometry="geometry", crs=4326)


def _corn_zones(farm_dir: Path, fields: list[str]) -> gpd.GeoDataFrame:
    empty = gpd.GeoDataFrame({"zone_id": []}, geometry=gpd.GeoSeries([], crs=4326), crs=4326)
    matches = sorted(glob.glob(str(farm_dir / "derived" / "zones" / "*_field_zones.gpkg")))
    if not matches:
        return empty
    gdf = gpd.read_file(matches[0], engine="pyogrio").to_crs(4326)
    if "field_id" not in gdf.columns:
        return empty
    gdf = gdf[gdf["field_id"].isin(fields)].copy()
    keep = [
        c
        for c in (
            "field_id",
            "corn_year",
            "campaign",
            "zone_id",
            "zone",
            "k",
            "area_ha",
            "area_pct",
            "mean_ndvi",
            "min_ndvi",
            "max_ndvi",
            "n_scenes",
            "method",
        )
        if c in gdf.columns
    ]
    return gdf[keep + ["geometry"]].reset_index(drop=True)


def _render_ndvi_maps(farm_dir: Path, fields: list[str], out_dir: Path) -> list[str]:
    """Render small fixed-scale NDVI PNGs for the field detail panel."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon as MplPolygon

    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for field_id in fields:
        boundary_path = farm_dir / "fields" / field_id / "boundary" / "field_boundary.geojson"
        boundary = gpd.read_file(boundary_path, engine="pyogrio").to_crs(4326) if boundary_path.exists() else None
        features = farm_dir / "fields" / field_id / "derived" / "features"
        for path in sorted(features.glob("ndvi_year_*_composite.tif")):
            try:
                year = int(path.stem.split("_")[2])
            except (IndexError, ValueError):
                continue
            with rasterio.open(path) as ds:
                arr = ds.read(1, masked=True).astype("float64")
                data = np.ma.masked_invalid(arr.filled(np.nan))
                bounds = ds.bounds
            fig, ax = plt.subplots(figsize=(4.2, 3.4), dpi=110)
            im = ax.imshow(
                data,
                extent=(bounds.left, bounds.right, bounds.bottom, bounds.top),
                origin="upper",
                cmap="RdYlGn",
                vmin=0.0,
                vmax=0.9,
                aspect="auto",
            )
            if boundary is not None and not boundary.empty:
                for geom in boundary.geometry:
                    geoms = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
                    for poly in geoms:
                        xs, ys = poly.exterior.xy
                        ax.plot(xs, ys, color="#1f2937", linewidth=0.9)
            cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.03)
            cbar.set_label("NDVI", fontsize=7)
            cbar.ax.tick_params(labelsize=6)
            ax.set_title(f"{field_id} — {year}", fontsize=9)
            ax.tick_params(labelsize=6)
            ax.set_xlabel("Longitude", fontsize=6)
            ax.set_ylabel("Latitude", fontsize=6)
            fig.tight_layout()
            out_path = out_dir / f"{field_id}_{year}.png"
            fig.savefig(out_path, bbox_inches="tight")
            plt.close(fig)
            try:
                rel_path = str(out_path.relative_to(pipeline_root()))
            except ValueError:
                rel_path = str(out_path.relative_to(out_dir.parent))
            written.append(rel_path)
    return written


SOIL_SURVEY_TITLES = {
    "inta_entre_rios_100k": "INTA Entre Ríos 1:100k",
    "usda-sda": "USDA SSURGO",
}
SOIL_IMAGE_PANELS = {
    "component_map": "Predominant soil component map over Esri satellite imagery",
    "horizon_detail": "Soil horizon detail and depth profiles",
    "texture_triangle": "Topsoil texture triangle",
    "soil_properties": "Soil profile summary",
}


def _soil_survey_title(source: str | None) -> str:
    if not source:
        return "soil survey"
    return SOIL_SURVEY_TITLES.get(source, source.replace("_", " "))


def _soil_renderer_script() -> Path | None:
    """Locate the existing schema-compatible soil figure renderer."""
    candidates = [
        Path(__file__).resolve().parents[3]
        / "data-pipeline"
        / "src"
        / "scripts"
        / "reporting"
        / "generate_soil_texture_triangles.py",
        pipeline_root() / "src" / "scripts" / "reporting" / "generate_soil_texture_triangles.py",
    ]
    return next((path for path in candidates if path.exists()), None)


def _export_soil_image(src: Path, dst: Path, max_width: int) -> None:
    """Downscale and optimize a soil PNG so the compact bundle stays small."""
    from PIL import Image

    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as image:
        image.load()
        if image.mode in ("RGBA", "LA") or image.mode == "P":
            rgba = image.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, (255, 255, 255))
            canvas.paste(rgba, mask=rgba.split()[-1])
            out = canvas
        elif image.mode != "RGB":
            out = image.convert("RGB")
        else:
            out = image.copy()
        if out.width > max_width:
            new_height = max(1, round(out.height * max_width / out.width))
            out = out.resize((max_width, new_height), Image.Resampling.LANCZOS)
        out.save(dst, "PNG", optimize=True)


def _run_soil_figure(
    script: Path,
    csv_path: Path,
    label: str,
    out_path: Path,
    source_title: str,
    *,
    horizon: bool,
) -> bool:
    command = [
        sys.executable,
        str(script),
        "--soil-csv",
        str(csv_path),
        "--label",
        label,
        "--source",
        source_title,
        "--out",
        str(out_path),
    ]
    if horizon:
        command.append("--horizon-table")
    result = subprocess.run(
        command,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0 or not out_path.exists():
        print(
            f"  (soil figure skipped for {label} / {out_path.name}: "
            f"{result.stderr.strip() or 'renderer returned no file'})"
        )
        return False
    return True


def _prepare_soil_images(
    farm_dir: Path,
    fields: list[str],
    out_dir: Path,
    soil_summary: pd.DataFrame | None = None,
) -> dict:
    """Copy/regenerate labelled INTA soil figures into the compact bundle."""
    soil_dir = out_dir / "soil_images"
    if soil_dir.exists():
        shutil.rmtree(soil_dir)
    soil_dir.mkdir(parents=True, exist_ok=True)

    source_by_field: dict[str, str] = {}
    if soil_summary is not None and {"field_id", "soil_source"}.issubset(soil_summary.columns):
        source_by_field = {
            str(row["field_id"]): str(row["soil_source"])
            for _, row in soil_summary.dropna(subset=["soil_source"]).iterrows()
        }

    script = _soil_renderer_script()
    direct_specs = [
        ("component_map", "derived/features/soil_component_map.png", 1300),
        ("soil_properties", "derived/summaries/soil_properties.png", 1400),
    ]
    rendered_specs = [
        ("horizon_detail", "derived/features/soil_horizon_table.png", 2000, True),
        ("texture_triangle", "derived/features/soil_texture_triangle.png", 1400, False),
    ]
    by_field: dict[str, dict[str, str]] = {}

    with tempfile.TemporaryDirectory(prefix="row-crop-soil-figures-") as tmp:
        tmp_dir = Path(tmp)
        for field_id in fields:
            field_dir = farm_dir / "fields" / field_id
            source = source_by_field.get(field_id)
            source_title = _soil_survey_title(source)
            field_out = soil_dir / field_id
            entries: dict[str, str] = {}

            for key, rel_source, max_width in direct_specs:
                source_png = field_dir / rel_source
                if not source_png.exists():
                    continue
                dst = field_out / f"{key}.png"
                try:
                    _export_soil_image(source_png, dst, max_width)
                except Exception as exc:  # noqa: BLE001 — image is optional for the map app
                    print(f"  (soil image skipped for {field_id} / {key}: {exc})")
                    continue
                entries[key] = str(dst.relative_to(out_dir))

            for key, rel_source, max_width, horizon in rendered_specs:
                source_png = field_dir / rel_source
                csv_path = field_dir / "soil" / "ssurgo_full.csv"
                dst = field_out / f"{key}.png"
                done = False
                if script is not None and csv_path.exists():
                    tmp_png = tmp_dir / f"{field_id}_{key}.png"
                    if _run_soil_figure(
                        script,
                        csv_path,
                        field_id,
                        tmp_png,
                        source_title,
                        horizon=horizon,
                    ):
                        try:
                            _export_soil_image(tmp_png, dst, max_width)
                            done = True
                        except Exception as exc:  # noqa: BLE001
                            print(f"  (soil image skipped for {field_id} / {key}: {exc})")
                if not done and source_png.exists():
                    # Fallback preserves the figure when the renderer is unavailable.
                    try:
                        _export_soil_image(source_png, dst, max_width)
                        done = True
                    except Exception as exc:  # noqa: BLE001
                        print(f"  (soil image skipped for {field_id} / {key}: {exc})")
                if done:
                    entries[key] = str(dst.relative_to(out_dir))

            if entries:
                by_field[field_id] = entries

    return {
        "source_title": ", ".join(sorted({_soil_survey_title(source_by_field.get(f)) for f in fields})),
        "panels": SOIL_IMAGE_PANELS,
        "by_field": by_field,
    }


def build_bundle(
    grower_slug: str,
    farm_slug: str | None = None,
    out_dir: Path | None = None,
) -> dict:
    """Build the dashboard bundle and return its manifest."""
    root = pipeline_root()
    farm_dir = resolve_farm(grower_slug, farm_slug)
    farm_slug = farm_dir.name
    if out_dir is None:
        out_dir = farm_dir / "derived" / "dashboards" / SKILL_NAME
    out_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("ndvi_maps",):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)

    fields_meta = _read_field_meta(farm_dir)
    field_ids = fields_meta["field_id"].tolist()

    boundary_path = farm_dir / "boundary" / "field_boundaries.geojson"
    boundaries = gpd.read_file(boundary_path, engine="pyogrio").to_crs(4326)
    if "field_id" not in boundaries.columns:
        raise BundleError(f"Farm boundary lacks field_id: {boundary_path}")
    boundaries["field_id"] = boundaries["field_id"].astype(str)
    centroids = boundaries.copy()
    centroids_projected = centroids.to_crs(3857)
    centroid_points = centroids_projected.geometry.centroid.to_crs(4326)
    centroid_df = pd.DataFrame(
        {
            "field_id": centroids["field_id"].values,
            "centroid_lat": centroid_points.y.round(6).values,
            "centroid_lon": centroid_points.x.round(6).values,
        }
    )

    crop_long, crop_year, crop_source = _load_crop_history(farm_dir)
    rotation = _read_rotation(farm_dir)
    soil_raw = _read_soil_summary(farm_dir)

    latest_year = int(crop_year["year"].max()) if not crop_year.empty else int(datetime.now().year)
    latest_crop = crop_year[crop_year["year"] == latest_year].copy()

    # Build all-field inventory with explicit eligibility reasons.
    inv = fields_meta.merge(latest_crop, on="field_id", how="left")
    inv = inv.merge(centroid_df, on="field_id", how="left")
    inv["soil_summary_available"] = inv["field_id"].isin(soil_raw["field_id"].astype(str))
    inv["latest_ndvi_available"] = inv["field_id"].map(
        lambda fid: (farm_dir / "fields" / fid / "derived" / "features" / f"ndvi_year_{latest_year}_composite.tif").exists()
    )
    inv["latest_crop"] = inv["dominant_crop"].fillna("Unknown")
    inv["latest_managed_crop_share_pct"] = pd.to_numeric(inv.get("managed_crop_share_pct"), errors="coerce").fillna(0.0)

    def exclusion(row: pd.Series) -> str:
        if row["latest_managed_crop_share_pct"] < CORE_MIN_CROP_SHARE_PCT:
            return (
                f"Non-agricultural in {latest_year} "
                f"({row['latest_managed_crop_share_pct']:.1f}% managed crop share)"
            )
        if not bool(row["soil_summary_available"]):
            return "Missing soil survey summary (INTA/SSURGO)"
        if not bool(row["latest_ndvi_available"]):
            return f"Missing {latest_year} NDVI composite"
        return ""

    inv["exclusion_reason"] = inv.apply(exclusion, axis=1)
    inv["in_core"] = inv["exclusion_reason"] == ""
    inv["crop_label_conflict"] = inv.apply(
        lambda r: bool(
            r.get("field_json_crop")
            and str(r.get("field_json_crop")).strip().lower() not in {"", "unknown"}
            and str(r.get("field_json_crop")).strip().lower() != str(r.get("latest_crop")).strip().lower()
        ),
        axis=1,
    )
    core_fields = inv.loc[inv["in_core"], "field_id"].tolist()
    if not core_fields:
        raise BundleError("No fields passed the core eligibility rules")

    # Keep core-field ordering as it appears in the farm boundary file.
    boundary_order = boundaries["field_id"].tolist()
    core_fields = [f for f in boundary_order if f in set(core_fields)]
    inv["_order"] = inv["field_id"].map({f: i for i, f in enumerate(boundary_order)})
    inv = inv.sort_values("_order").drop(columns=["_order"]).reset_index(drop=True)

    # Soil scores for core fields.
    soil_core = soil_raw[soil_raw["field_id"].isin(core_fields)].copy()
    # Make sure every numeric column has a usable dtype.
    for col in ("avg_om_pct", "avg_ph", "total_aws_inches", "avg_cec", "avg_clay_pct", "avg_sand_pct"):
        if col not in soil_core.columns:
            soil_core[col] = np.nan
        soil_core[col] = pd.to_numeric(soil_core[col], errors="coerce")
    if "drainage_class" not in soil_core.columns:
        soil_core["drainage_class"] = "Unknown"
    if "erosion_risk" not in soil_core.columns:
        soil_core["erosion_risk"] = "Unknown"
    soil_core = soil_component_scores(soil_core)
    soil_core = soil_core.sort_values(
        "field_id", key=lambda s: s.map({f: i for i, f in enumerate(core_fields)})
    ).reset_index(drop=True)
    soil_out = soil_core.copy()

    # NDVI yearly composite metrics.
    ndvi_yearly = _load_ndvi_yearly(farm_dir, core_fields)
    ndvi_yearly = ndvi_yearly[ndvi_yearly["year"] >= ndvi_yearly["year"].min()]

    # Merge crop + NDVI + rotation for every core field-year.
    years = sorted(crop_year["year"].unique().tolist())
    field_year = crop_year[crop_year["field_id"].isin(core_fields)].copy()
    field_year = field_year.merge(
        ndvi_yearly[
            [
                "field_id",
                "year",
                "ndvi_mean",
                "ndvi_p10",
                "ndvi_p50",
                "ndvi_p90",
                "ndvi_p95",
                "ndvi_std",
                "ndvi_cv",
                "ndvi_valid_pixels",
                "composite_relpath",
            ]
        ],
        on=["field_id", "year"],
        how="left",
    )
    rot_cols = [c for c in ("field_id", "rotation_sequence", "crop_diversity", "rotation_confidence", "predicted_next_crop") if c in rotation.columns]
    field_year = field_year.merge(rotation[rot_cols], on="field_id", how="left")
    field_year = field_year.merge(
        inv[["field_id", "area_acres", "area_ha", "centroid_lat", "centroid_lon", "field_json_crop"]],
        on="field_id",
        how="left",
    )
    field_year = add_field_year_scores(field_year, soil_out)
    field_year = field_year.sort_values(["year", "field_id"]).reset_index(drop=True)
    field_year.to_csv(out_dir / "field_year_metrics.csv", index=False)

    # Latest-year summary table for the core fields.
    latest_summary = field_year[field_year["year"] == latest_year].copy()
    latest_summary = latest_summary.sort_values("intelligence_score", ascending=False).reset_index(drop=True)
    latest_summary.to_csv(out_dir / "field_summary.csv", index=False)

    inv.to_csv(out_dir / "field_inventory.csv", index=False)
    crop_long.to_csv(out_dir / "crop_history_long.csv", index=False)
    crop_year.to_csv(out_dir / "crop_year.csv", index=False)
    rotation.to_csv(out_dir / "rotation.csv", index=False)
    soil_out.to_csv(out_dir / "soil_summary.csv", index=False)

    # Weather, soilgrids and geographies.
    weather = _load_weather(farm_dir)
    weather["daily"].to_csv(out_dir / "weather_daily.csv", index=False)
    weather["annual"].to_csv(out_dir / "weather_annual.csv", index=False)
    weather["monthly"].to_csv(out_dir / "weather_monthly.csv", index=False)
    weather["campaign"].to_csv(out_dir / "weather_campaign.csv", index=False)
    weather["campaign_daily"].to_csv(out_dir / "weather_campaign_daily.csv", index=False)

    soilgrids = _load_soilgrids(farm_dir, core_fields)
    soilgrids.to_csv(out_dir / "soilgrids_crosscheck.csv", index=False)

    # Sentinel NDVI time series (Sentinel only; Landsat is excluded by design).
    ndvi_ts = _load_sentinel_timeseries(farm_dir, core_fields)
    ndvi_ts.to_csv(out_dir / "ndvi_timeseries.csv", index=False)

    # Map layers.
    map_fields = boundaries.copy()
    inv_cols = [
        c
        for c in (
            "field_id",
            "in_core",
            "exclusion_reason",
            "latest_crop",
            "latest_managed_crop_share_pct",
            "area_acres",
            "area_ha",
            "soil_summary_available",
        )
        if c in inv.columns
    ]
    map_fields = map_fields.drop(columns=[c for c in map_fields.columns if c != "geometry" and c in inv_cols and c != "field_id"], errors="ignore")
    map_fields = map_fields.merge(inv[inv_cols], on="field_id", how="left")
    _write_geojson(out_dir / "map_fields.geojson", map_fields)

    soil_polygons = _soil_polygons(farm_dir, core_fields)
    _write_geojson(out_dir / "soil_polygons.geojson", soil_polygons)

    corn_zones = _corn_zones(farm_dir, core_fields)
    _write_geojson(out_dir / "corn_zones.geojson", corn_zones)

    # Pre-rendered NDVI screenshots for the selected field-year panel.
    rendered = _render_ndvi_maps(farm_dir, core_fields, out_dir / "ndvi_maps")
    soil_images = _prepare_soil_images(farm_dir, core_fields, out_dir, soil_out)

    # Manifest.
    input_candidates = [
        path
        for path in [
            boundary_path,
            farm_dir / "derived" / "tables",
            farm_dir / "manifests" / "inta_soil_provenance.json",
            farm_dir / "derived" / "summaries" / "mnc_provenance.json",
            root / "shared" / "soilgrids" / "tables" / "soilgrids_field_stats.parquet",
        ]
        if path.exists()
    ]
    inputs: dict[str, str] = {}
    for item in input_candidates:
        if item.is_dir():
            for child in sorted(item.glob("*")):
                if child.is_file() and child.suffix in {".csv", ".parquet"}:
                    inputs[str(child.relative_to(root))] = "farm derived table"
        else:
            inputs[str(item.relative_to(root))] = "source input"

    manifest = {
        "skill": SKILL_NAME,
        "skill_version": SKILL_VERSION,
        "package_version": PACKAGE_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "grower_slug": grower_slug,
        "farm_slug": farm_slug,
        "runtime_root": str(root),
        "bundle_dir": str(out_dir),
        "latest_year": latest_year,
        "years": [int(y) for y in years],
        "crop_source": crop_source or "unknown",
        "decision": {
            "narrative": DECISION_NARRATIVE,
            "question_template": DECISION_QUESTION_TEMPLATE,
            "horizon_offset_years": DECISION_HORIZON_OFFSET_YEARS,
            "guardrail": DECISION_GUARDRAIL,
            "evidence_note": (
                "Evidence is the selected crop year in this bundle; the decision horizon is the "
                "following season. Runtime data ends at latest_year, so the horizon is a planning "
                "horizon, not observed data."
            ),
        },
        "core_fields": core_fields,
        "excluded_fields": {
            row["field_id"]: row["exclusion_reason"]
            for _, row in inv[~inv["in_core"]].iterrows()
        },
        "core_total_acres": round(float(inv.loc[inv["in_core"], "area_acres"].fillna(0).sum()), 1),
        "weather": {
            "uniform_across_fields": bool(weather["uniform_across_fields"]),
            "source_field": weather["source_field"],
            "source_path": str(weather["source_path"].relative_to(root)),
            "note": "All fields share one daily series when uniform_across_fields is true; weather is farm-level context.",
        },
        "ndvi": {
            "yearly_composites": "per-field-year composite rasters (all core fields, 5 years)",
            "time_series_sensor": "sentinel",
            "time_series_note": "Sentinel-2 only; Landsat NDVI is not mixed because the runtime's Landsat NDVI has a documented offset.",
            "peak_proxy": "p95 of valid pixels in the yearly composite",
        },
        "soil": {
            "primary_source": sorted(set(soil_out.get("soil_source", pd.Series(dtype=str)).dropna().astype(str)))
            or [crop_source],
            "crosscheck": "SoilGrids 250 m field stats, thickness-weighted 0-30 cm mean; units in soilgrids_crosscheck.csv / shared stats",
        },
        "soil_images": {
            **soil_images,
            "note": (
                "Soil figures are prepared from the primary INTA 1:100,000 soil table for each core field. "
                "The runtime filenames and legacy schema fields containing 'ssurgo' are US-schema-compatible "
                "names only; no USDA SSURGO data are used for Argentine fields."
            ),
        },
        "formulas": formula_manifest(),
        "data_caveats": [
            "Crop identity comes from the MNC/CDL composition table, not the boundary crop hint.",
            "OTA field.json crop labels can be stale; conflicts are flagged in field_inventory.csv (crop_label_conflict).",
            "Weather is farm-level: all AR fields share one daily series, so it cannot explain within-farm field differences.",
            "INTA soil is a 1:100,000 survey and all core fields share the same drainage and erosion categories; the soil score mainly reflects OM, pH, AWC and CEC.",
            "SoilGrids is a coarser cross-check, not a replacement for INTA.",
            "No yield or economic data are present in the runtime; the dashboard does not claim yield outcomes.",
            "Terrain hydrology conditioning is disabled in the runtime; terrain is not used for scoring.",
        ],
        "inputs": inputs,
        "outputs": {
            "files": sorted(
                str(p.relative_to(out_dir))
                for p in out_dir.rglob("*")
                if p.is_file() and p.name != "manifest.json"
            ),
            "ndvi_maps_rendered": rendered,
        },
    }
    _write_json(out_dir / "manifest.json", manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the row-crop intelligence dashboard bundle")
    parser.add_argument("--grower", required=True, help="Grower slug, e.g. ar-grower")
    parser.add_argument("--farm", default=None, help="Farm slug; defaults to the first farm")
    parser.add_argument("--out", default=None, help="Bundle output directory")
    args = parser.parse_args(argv)

    manifest = build_bundle(
        args.grower,
        args.farm,
        Path(args.out).expanduser().resolve() if args.out else None,
    )
    print(f"Built {manifest['skill']} bundle at {manifest['bundle_dir']}")
    print(f"Core fields ({len(manifest['core_fields'])}): {', '.join(manifest['core_fields'])}")
    excluded = manifest.get("excluded_fields", {})
    if excluded:
        print("Excluded fields:")
        for fid, reason in excluded.items():
            print(f"  {fid}: {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
