#!/usr/bin/env python3
"""Offline smoke: season-storyline invariants on a synthetic runtime.

Four rules decide whether a dashboard tells the truth, so each gets a small
fixture that fails loudly:

1. **Scene gaps are measured positionally.**  ``scenes.iloc[1:] - scenes.iloc[:-1]``
   keeps the original labels, so pandas aligns row-for-row and every gap comes
   out as 0 days.  A 61-day fixture gap must survive.
2. **The season window filters scenes.**  A March scene is outside 1 Apr-31 Oct
   and must not change the peak or the scene count.
3. **Crop class comes from the CDL table.**  A table whose ``crop_source`` is
   ``mnc`` is rejected: an Argentine MNC table is not a USDA CDL table, however
   the file is named.
4. **The caption cannot drift from the panels.**  Captions are generated from
   the same event table the panels draw, so the stated rainfall total and GDD
   must equal the values in the summary CSV.

The runtime is built in a temp directory and the real runtime wrapper is run in
a subprocess (``reporting_bootstrap`` resolves ``DATA_PIPELINE_DATA_ROOT`` at
import time).

Run with the runtime virtualenv:

    ${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python \
        my-farm-advisor/data-pipeline/src/scripts/tests/smoke_season_storyline.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
WRAPPER = SCRIPTS_DIR / "eda" / "run_season_storyline.py"

FIELD = "ia-t1"
YEARS = (2022, 2023)
SEASON_DAYS = 214  # 1 Apr - 31 Oct inclusive

#: Deliberate 61-day gap between the first two scenes of 2022.
SCENES = {
    2022: [
        ("2022-03-20", 0.10),  # outside the season: must be ignored
        ("2022-04-15", 0.20),
        ("2022-06-15", 0.40),  # 61 days after the previous one
        ("2022-07-20", 0.80),
        ("2022-08-10", 0.60),
        ("2022-09-05", 0.30),
    ],
    2023: [
        ("2023-05-01", 0.30),
        ("2023-07-01", 0.70),
        ("2023-09-01", 0.40),
    ],
}

RAIN_DAYS = {date(2022, 5, 1): 10.0, date(2022, 5, 2): 10.0}


class SmokeFailure(RuntimeError):
    pass


def _weather_rows(year: int) -> list[dict]:
    rows = []
    day = date(year, 1, 1)
    end = date(year, 12, 31)
    index = 0
    while day <= end:
        # T2M 20 C -> 10 GDD/day; three hot days and two frosty April days.
        tmax = 35.0 if index in (120, 121, 122) else 28.0
        # 3-4 April (index 92-93 in a non-leap year): inside the season window.
        tmin = -1.0 if index in (92, 93) else 8.0
        rows.append(
            {
                "date": day.isoformat(),
                "T2M": 20.0,
                "T2M_MAX": tmax,
                "T2M_MIN": tmin,
                "PRECTOTCORR": RAIN_DAYS.get(day, 0.0),
                "ALLSKY_SFC_SW_DWN": 18.0,
                "RH2M": 65.0,
                "WS10M": 3.0,
            }
        )
        day += timedelta(days=1)
        index += 1
    return rows


def _write_weather(field_dir: Path) -> None:
    rows = _weather_rows(2022) + _weather_rows(2023)
    columns = list(rows[0])
    field_dir.joinpath("weather").mkdir(parents=True, exist_ok=True)
    path = field_dir / "weather" / "daily_weather.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(",".join(columns) + "\n")
        for row in rows:
            handle.write(",".join(str(row[c]) for c in columns) + "\n")


def _write_cdl(table_dir: Path, crop_source: str) -> None:
    table_dir.mkdir(parents=True, exist_ok=True)
    for year in YEARS:
        path = table_dir / f"ia_{year}_cdl.csv"
        path.write_text(
            "field_id,year,crop_name,crop_code,pct,pixel_count,crop_source\n"
            f"{FIELD},{year},Corn,1,100.0,2680,{crop_source}\n",
            encoding="utf-8",
        )


def _write_raster(path: Path, value: float) -> None:
    import numpy as np
    import rasterio

    path.parent.mkdir(parents=True, exist_ok=True)
    array = np.full((8, 8), value, dtype="float32")
    array[0, :] = np.nan  # a masked border row, as the polygon clip leaves it
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=8,
        width=8,
        count=1,
        dtype="float32",
        nodata=float("nan"),
        crs="EPSG:32615",
        transform=rasterio.transform.from_origin(500000, 4800000, 10, 10),
    ) as dataset:
        dataset.write(array, 1)


def _write_sentinel(field_dir: Path, pipeline: Path) -> None:
    years = []
    for year, scenes in SCENES.items():
        entries = []
        for iso, value in scenes:
            scene_id = f"S2A_{iso.replace('-', '')}"
            name = f"sentinel_{iso.replace('-', '')}_ndvi.tif"
            raster = field_dir / "satellite" / "sentinel" / str(year) / scene_id / name
            _write_raster(raster, value)
            entries.append(
                {
                    "scene_id": scene_id,
                    "scene_date": iso,
                    "cloud_cover": 0.0,
                    "status": "complete",
                    "ndvi_tif": str(raster.relative_to(pipeline)),
                }
            )
        years.append(
            {
                "year": year,
                "status": "complete",
                "scene_count": len(entries),
                "scenes": entries,
            }
        )
    manifest = field_dir / "satellite" / "sentinel" / "manifest.json"
    manifest.write_text(json.dumps({"years": years}, indent=2), encoding="utf-8")


def _build_runtime(root: Path, *, crop_source: str = "cdl") -> Path:
    pipeline = root / "data-pipeline"
    farm = pipeline / "growers" / "ia-grower" / "farms" / "ia-farm"
    field_dir = farm / "fields" / FIELD
    field_dir.mkdir(parents=True, exist_ok=True)
    (field_dir / "field.json").write_text(
        json.dumps(
            {
                "field_id": FIELD,
                "county": "Kossuth",
                "state": "Iowa",
                "country": "US",
                "area_acres": 661.9,
                "area_ha": 267.9,
            }
        ),
        encoding="utf-8",
    )
    _write_weather(field_dir)
    _write_cdl(farm / "derived" / "tables", crop_source)
    _write_sentinel(field_dir, pipeline)
    return root


def _run_cli(root: Path, out: Path, *extra: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DATA_PIPELINE_DATA_ROOT"] = str(root)
    command = [
        sys.executable,
        str(WRAPPER),
        "--grower",
        "ia-grower",
        "--field",
        FIELD,
        "--years",
        *[str(year) for year in YEARS],
        "--prototype-year",
        "2022",
        "--out",
        str(out),
        *extra,
    ]
    return subprocess.run(command, capture_output=True, text=True, env=env)


def _rows(path: Path) -> list[dict]:
    import csv

    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _check_artifacts(out: Path) -> None:
    field_out = out / FIELD
    for year in YEARS:
        png = field_out / f"{FIELD}_{year}_season_dashboard.png"
        if not png.exists() or png.stat().st_size < 50_000:
            raise SmokeFailure(f"missing or empty dashboard: {png}")
        events = field_out / f"{FIELD}_{year}_events.json"
        if not events.exists():
            raise SmokeFailure(f"missing event book: {events}")
    for name in (f"{FIELD}_season_summary.csv", "events_all_years.csv", "manifest.json"):
        if not (field_out / name).exists():
            raise SmokeFailure(f"missing artifact: {field_out / name}")


def _check_scenes(out: Path) -> None:
    rows = {row["year"]: row for row in _rows(out / FIELD / f"{FIELD}_season_summary.csv")}
    first = rows["2022"]
    # 5 in-season scenes: the March scene is excluded.
    if first["ndvi_scenes"] != "5":
        raise SmokeFailure(
            f"expected 5 in-season scenes in 2022, got {first['ndvi_scenes']}"
        )
    if first["ndvi_max_gap_days"] != "61":
        raise SmokeFailure(
            "scene gaps must be measured positionally; expected 61 days, got "
            f"{first['ndvi_max_gap_days']}"
        )
    if rows["2023"]["ndvi_max_gap_days"] != "62":
        raise SmokeFailure("2023 gap should be 62 days (1 Jul -> 1 Sep)")


def _check_captions(out: Path) -> None:
    rows = {row["year"]: row for row in _rows(out / FIELD / f"{FIELD}_season_summary.csv")}
    events = json.loads(
        (out / FIELD / f"{FIELD}_2022_events.json").read_text(encoding="utf-8")
    )
    peak = next(e for e in events["events"] if e["code"] == "ndvi_peak")
    if peak["date"] != "2022-07-20" or abs(peak["value"] - 0.8) > 1e-6:
        raise SmokeFailure(f"NDVI peak wrong: {peak}")

    rain = next(e for e in events["events"] if e["code"] == "rain_max")
    if rain["value"] != 10.0 or rain["date"] != "2022-05-01":
        raise SmokeFailure(f"heaviest rain wrong: {rain}")

    captions = " ".join(events["captions"])
    if "20 mm" not in captions:
        raise SmokeFailure(f"caption must state the 20 mm season total: {captions}")
    if "2,140" not in captions:
        raise SmokeFailure(f"caption must state the 2,140 GDD total: {captions}")

    if rows["2022"]["gdd10"] != "2140.0":
        raise SmokeFailure(f"GDD total is not 214 GDD days: {rows['2022']['gdd10']}")
    if rows["2022"]["precip_mm"] != "20.0":
        raise SmokeFailure(f"season rainfall is not 20 mm: {rows['2022']['precip_mm']}")
    if rows["2022"]["days"] != str(SEASON_DAYS):
        raise SmokeFailure(f"season window is not {SEASON_DAYS} days: {rows['2022']['days']}")
    if rows["2022"]["heat_days"] != "3" or rows["2022"]["frost_days"] != "2":
        raise SmokeFailure("heat/frost day counts changed")


def _check_crop_source_rejected(root: Path, out: Path) -> None:
    result = _run_cli(root, out)
    if result.returncode == 0:
        raise SmokeFailure("an MNC crop_source must be rejected, not rendered")
    combined = result.stdout + result.stderr
    if "not 'cdl'" not in combined:
        raise SmokeFailure(f"rejection message is not actionable:\n{combined}")


def main() -> int:
    if not WRAPPER.exists():
        raise SmokeFailure(f"runtime wrapper not found: {WRAPPER}")
    with tempfile.TemporaryDirectory(prefix="season-storyline-") as tmp:
        root = Path(tmp).resolve()
        out = root / "artifacts"
        _build_runtime(root)
        result = _run_cli(root, out)
        if result.returncode != 0:
            raise SmokeFailure(f"CLI failed:\n{result.stdout}\n{result.stderr}")
        _check_artifacts(out)
        _check_scenes(out)
        _check_captions(out)

        mnc_root = Path(tmp).resolve() / "mnc"
        _build_runtime(mnc_root, crop_source="mnc")
        _check_crop_source_rejected(mnc_root, mnc_root / "artifacts")
    print("PASS: season-storyline smoke (scenes, gaps, captions, crop source)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SmokeFailure as error:
        print(f"FAIL: {error}", file=sys.stderr)
        raise SystemExit(1)
