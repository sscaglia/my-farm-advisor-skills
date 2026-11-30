#!/usr/bin/env python3
"""Field-season weather & NDVI storyline dashboard.

For one field and each requested growing season, write:

    <out>/<field>/<field>_<year>_season_dashboard.png
    <out>/<field>/<field>_<year>_events.json
    <out>/<field>/events_all_years.csv
    <out>/<field>/<field>_season_summary.csv
    <out>/<field>/manifest.json

Inputs are the approved data-pipeline tree only: the field's
``daily_weather.csv``, the USDA CDL crop table, and the Sentinel-2 NDVI
rasters indexed by the satellite manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import datasets as ds
import events as ev
import figures as fg
import ndvi as nd
import weather as wx

SKILL_NAME = "eda-season-storyline"
SKILL_VERSION = "0.1.0"
DEFAULT_SEASON_START = (4, 1)
DEFAULT_SEASON_END = (10, 31)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Aligned field-season dashboard: Sentinel-2 NDVI, daily precipitation, "
            "temperature extremes, and cumulative GDD on one shared date axis."
        )
    )
    parser.add_argument("--grower", required=True, help="Grower slug, e.g. ia-grower")
    parser.add_argument("--field", required=True, help="Field slug, e.g. ia-r3")
    parser.add_argument("--farm", default=None, help="Farm slug (default: auto-resolve)")
    parser.add_argument(
        "--years",
        nargs="*",
        type=int,
        default=None,
        help="Season years to render. Default: years present in both weather and NDVI.",
    )
    parser.add_argument(
        "--prototype-year",
        type=int,
        default=None,
        help="Year to nominate as the documented example (does not change output).",
    )
    parser.add_argument(
        "--season-start",
        default="04-01",
        help="Growing-season start as MM-DD (default 04-01).",
    )
    parser.add_argument(
        "--season-end",
        default="10-31",
        help="Growing-season end as MM-DD (default 10-31).",
    )
    parser.add_argument(
        "--min-valid-fraction",
        type=float,
        default=ds.MIN_NDVI_VALID_FRACTION,
        help="Drop a scene below this valid-pixel share (default 0.30).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Artifact root. Default: <runtime>/data-pipeline/eda/season-storyline.",
    )
    return parser.parse_args(argv)


def _month_day(text: str) -> tuple[int, int]:
    try:
        month, day = (int(part) for part in text.split("-"))
        date(2021, month, day)
    except (ValueError, TypeError) as exc:
        raise SystemExit(f"invalid MM-DD value: {text!r}") from exc
    return month, day


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _available_years(field: ds.FieldData) -> list[int]:
    weather_years = sorted({int(y) for y in field.weather["date"].dt.year.unique()})
    manifest_path = nd.sentinel_manifest_path(field.field_dir)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ndvi_years = sorted(
        {
            int(entry["year"])
            for entry in manifest.get("years", [])
            if entry.get("scenes")
        }
    )
    return sorted(set(weather_years) & set(ndvi_years))


def _summary_row(
    field: ds.FieldData,
    crop: ds.CropRecord,
    year: int,
    summary: wx.SeasonSummary,
    climate: wx.ClimateReference,
    scene_count: int,
    max_gap_days: int | None,
    dropped: int,
    season_integral: float,
) -> dict:
    return {
        "field_id": field.field_slug,
        "year": int(year),
        "crop": crop.crop_name,
        "cdl_pct": round(crop.pct, 2),
        "cdl_source": crop.crop_source,
        "ndvi_scenes": scene_count,
        "ndvi_scenes_dropped": dropped,
        "ndvi_max_gap_days": max_gap_days,
        "ndvi_season_integral": (
            round(season_integral, 1) if np.isfinite(season_integral) else None
        ),
        "precip_mm": summary.precip_total_mm,
        "precip_mean_mm": climate.mean_precip_mm,
        "wet_days": summary.wet_days,
        "max_day_rain_mm": summary.max_day_rain_mm,
        "gdd10": summary.gdd_total,
        "gdd10_mean": climate.mean_gdd_total,
        "heat_days": summary.heat_days,
        "hottest_c": summary.hottest_tmax_c,
        "frost_days": summary.frost_days,
        "days": summary.days,
        "missing_days": summary.missing_days,
    }


def run(args: argparse.Namespace) -> int:
    field = ds.load_field(args.grower, args.field, args.farm)
    start_md = _month_day(args.season_start)
    end_md = _month_day(args.season_end)
    if start_md >= end_md:
        raise SystemExit("--season-start must fall before --season-end")

    years = args.years or _available_years(field)
    if not years:
        raise SystemExit("no year has both weather and Sentinel NDVI records")
    missing = [year for year in years if year not in _available_years(field)]
    if missing:
        raise SystemExit(
            f"year(s) without both weather and NDVI records: {missing}"
        )

    out_root = (args.out or ds.default_output_root()).expanduser().resolve()
    out_dir = out_root / field.field_slug
    out_dir.mkdir(parents=True, exist_ok=True)

    climate = wx.climate_reference(field.weather, years, start_md, end_md)
    coverage = ds.weather_coverage(field.weather)
    warnings = list(field.warnings)
    year_records: list[dict] = []
    summary_rows: list[dict] = []
    all_events: list[dict] = []

    for year in years:
        crop = field.crop(year)
        loaded = nd.load_sentinel_scenes(
            field.field_dir,
            year,
            date(year, start_md[0], start_md[1]),
            date(year, end_md[0], end_md[1]),
            min_valid_fraction=args.min_valid_fraction,
        )
        warnings.extend(loaded.warnings)
        season = wx.season_slice(field.weather, year, start_md, end_md)
        if season.empty:
            warnings.append(f"{year}: empty weather season window; year skipped")
            continue
        if season["PRECTOTCORR"].isna().any() or season["T2M"].isna().any():
            warnings.append(f"{year}: season window contains missing weather values")
        summary = wx.summarize(season)

        peak = nd.peak(loaded.scenes)
        green = nd.green_up(loaded.scenes)
        drop = nd.steepest_drop(loaded.scenes)
        integral = nd.season_integral(loaded.scenes)
        gaps = nd.scene_gaps(loaded.scenes)

        book = ev.build(
            year=year,
            crop_name=crop.crop_name,
            scenes=loaded.scenes,
            summary=summary,
            climate=climate,
            season_frame=season,
            ndvi_peak=peak,
            green_up=green,
            drop=drop,
            season_integral=integral,
            gaps=gaps,
        )

        png_path = out_dir / f"{field.field_slug}_{year}_season_dashboard.png"
        if loaded.scenes.empty:
            warnings.append(f"{year}: no usable NDVI scene; dashboard skipped")
            png_path = None
        else:
            fg.render_dashboard(
                out=png_path,
                field=field,
                crop=crop,
                year=year,
                scenes=loaded.scenes,
                season=season,
                summary=summary,
                climate=climate,
                book=book,
                captions=book.captions,
                season_start=date(year, start_md[0], start_md[1]),
                season_end=date(year, end_md[0], end_md[1]),
                season_integral_value=integral,
                scene_count=gaps["scene_count"],
                max_gap_days=gaps["max_gap_days"],
            )

        events_path = out_dir / f"{field.field_slug}_{year}_events.json"
        events_path.write_text(
            json.dumps(
                {
                    "field_id": field.field_slug,
                    "year": int(year),
                    "crop": crop.crop_name,
                    "cdl_pct": round(crop.pct, 2),
                    "season": {
                        "start": date(year, start_md[0], start_md[1]).isoformat(),
                        "end": date(year, end_md[0], end_md[1]).isoformat(),
                    },
                    "events": book.events,
                    "captions": book.captions,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        for event in book.events:
            all_events.append(event)
        summary_rows.append(
            _summary_row(
                field,
                crop,
                year,
                summary,
                climate,
                gaps["scene_count"],
                gaps["max_gap_days"],
                len(loaded.dropped),
                integral,
            )
        )
        year_records.append(
            {
                "year": int(year),
                "crop": crop.crop_name,
                "crop_code": crop.crop_code,
                "cdl_pct": round(crop.pct, 2),
                "cdl_table": crop.source_table,
                "dashboard": (
                    str(png_path.relative_to(out_root)) if png_path else None
                ),
                "events": str(events_path.relative_to(out_root)),
                "ndvi_scene_count": gaps["scene_count"],
                "ndvi_max_gap_days": gaps["max_gap_days"],
                "ndvi_scenes_outside_season": loaded.outside_season,
                "ndvi_scenes_dropped": loaded.dropped,
                "weather_days": summary.days,
                "weather_missing_days": summary.missing_days,
            }
        )

    if not summary_rows:
        raise SystemExit("no year produced a dashboard")

    pd.DataFrame(summary_rows).to_csv(
        out_dir / f"{field.field_slug}_season_summary.csv", index=False
    )
    events_columns = [
        "year",
        "code",
        "panel",
        "date",
        "end_date",
        "value",
        "unit",
        "detail",
    ]
    pd.DataFrame(all_events).reindex(columns=events_columns).to_csv(
        out_dir / "events_all_years.csv", index=False
    )

    cdl_tables = sorted(
        {(field.crop_table_dir / record["cdl_table"]).resolve() for record in year_records}
    )
    manifest = {
        "skill": SKILL_NAME,
        "skill_version": SKILL_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "field": {
            "grower_slug": field.grower_slug,
            "farm_slug": field.farm_slug,
            "field_slug": field.field_slug,
            "display_name": field.display_name,
            "area_acres": field.identity.get("area_acres"),
            "area_ha": field.identity.get("area_ha"),
            "county": field.identity.get("county"),
            "state": field.identity.get("state"),
            "country": field.identity.get("country"),
        },
        "season_window": {
            "start_mm_dd": args.season_start,
            "end_mm_dd": args.season_end,
        },
        "prototype_year": args.prototype_year or year_records[0]["year"],
        "years": year_records,
        "definitions": {
            "gdd": f"sum(max(T2M - {wx.GDD_BASE_C:.0f}, 0)), daily mean T2M",
            "wet_day_mm": wx.WET_DAY_MM,
            "heavy_rain_mm": wx.HEAVY_RAIN_MM,
            "heat_day_c": wx.HEAT_THRESHOLD_C,
            "frost_day_c": wx.FROST_THRESHOLD_C,
            "dry_spell_min_days": wx.MIN_DRY_SPELL_DAYS,
            "ndvi_min_valid_fraction": args.min_valid_fraction,
            "ndvi_source": "sentinel-2",
            "crop_source": ds.REQUIRED_CROP_SOURCE,
        },
        "climate_reference": {
            "years": climate.years,
            "mean_precip_mm": climate.mean_precip_mm,
            "mean_gdd10": climate.mean_gdd_total,
        },
        "weather_coverage": coverage.to_dict(orient="records"),
        "inputs": {
            "weather": {
                "path": str(
                    (field.field_dir / "weather" / "daily_weather.csv").resolve()
                ),
                "sha256": _sha256(field.field_dir / "weather" / "daily_weather.csv"),
            },
            "sentinel_manifest": {
                "path": str(nd.sentinel_manifest_path(field.field_dir)),
                "sha256": _sha256(nd.sentinel_manifest_path(field.field_dir)),
            },
            "cdl_tables": [
                {"path": str(path), "sha256": _sha256(path)} for path in cdl_tables
            ],
        },
        "warnings": sorted(set(warnings)),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )

    print(f"Wrote {len(year_records)} dashboard(s) under {out_dir}")
    for record in year_records:
        print(
            f"  {record['year']}  {record['crop']:<9} "
            f"CDL {record['cdl_pct']:>5.1f}%  "
            f"scenes {record['ndvi_scene_count']}  "
            f"{record['dashboard']}"
        )
    if manifest["warnings"]:
        print("Warnings:")
        for warning in manifest["warnings"]:
            print(f"  - {warning}")
    return 0


def main(argv: list[str] | None = None) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
