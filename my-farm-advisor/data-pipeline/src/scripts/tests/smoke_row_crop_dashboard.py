#!/usr/bin/env python3
"""Offline smoke: row-crop intelligence dashboard bundle invariants.

Builds a tiny synthetic runtime and runs the real runtime wrapper
(``data-pipeline/src/scripts/dashboard/run_row_crop_dashboard.py``) against it.
The checks guard the contract that keeps the dashboard honest:

1. **All fields are evaluated** and the core rule is applied consistently:
   managed crop share >= 50% in the latest year, soil summary available, and
   latest-year NDVI composite available.
2. **Excluded fields carry explicit reasons** (non-agricultural, missing soil,
   missing NDVI) and boundary order is preserved for core fields.
3. **Crop identity comes from the crop table**, not ``field.json``; a label
   conflict is flagged.
4. **Scores follow the documented formulas**: pH optimum 6.8 and weighted soil
   health score are checked to exact expected values.
5. **Weather campaigns flag partial windows** (a record starting in January
   cannot claim a complete Oct-Apr campaign) and weather uniformity is detected.
6. **The Streamlit app renders without exceptions** when Streamlit is available.

Run with the runtime virtualenv:

    ${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python \
        my-farm-advisor/data-pipeline/src/scripts/tests/smoke_row_crop_dashboard.py
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
WRAPPER = SCRIPTS_DIR / "dashboard" / "run_row_crop_dashboard.py"
REPO_ROOT = Path(__file__).resolve().parents[5]
APP = REPO_ROOT / "my-farm-advisor" / "dashboard" / "row-crop-intelligence" / "src" / "app.py"

GROWER = "test-grower"
FARM = "test-farm"
YEARS = (2023, 2024)
LATEST = 2024

# field_id: (area_acres, field_json_crop, soil_present, latest_composite, boundary_order)
FIELDS = {
    "core-a": (100.0, "Wheat", True, True, 0),
    "nonag": (90.0, "Soybeans", True, True, 1),
    "core-b": (75.0, "Soybeans", True, True, 2),
    "nosoil": (60.0, "Corn", False, True, 3),
    "nondvi": (50.0, "Corn", True, False, 4),
}

# field_id -> {year: [(crop_class, pct), ...]}
CROPS = {
    "core-a": {2023: [("Soybeans", 100.0)], 2024: [("Corn", 80.0), ("Non-agricultural", 20.0)]},
    "core-b": {2023: [("Corn", 100.0)], 2024: [("Soybeans", 55.0), ("Non-agricultural", 45.0)]},
    "nonag": {2023: [("Soybeans", 50.0), ("Non-agricultural", 50.0)], 2024: [("Soybeans", 40.0), ("Non-agricultural", 60.0)]},
    "nosoil": {2023: [("Corn", 100.0)], 2024: [("Corn", 90.0), ("Non-agricultural", 10.0)]},
    "nondvi": {2023: [("Corn", 100.0)], 2024: [("Corn", 90.0), ("Non-agricultural", 10.0)]},
}

# field_id -> (OM %, pH, AWC in, CEC, clay %, sand %)
SOIL = {
    "core-a": (2.0, 6.8, 1.5, 25.0, 35.0, 8.0),
    "core-b": (4.0, 8.0, 1.0, 15.0, 40.0, 10.0),
    "nonag": (1.0, 7.0, 1.2, 20.0, 36.0, 9.0),
    "nondvi": (3.0, 6.5, 1.8, 30.0, 30.0, 12.0),
}

ROTATION = {
    "core-a": ("Soybeans -> Corn", 2, "high"),
    "core-b": ("Non-agricultural -> Soybeans", 2, "low"),
    "nonag": ("Soybeans -> Soybeans", 1, "low"),
    "nosoil": ("Corn -> Corn", 1, "medium"),
    "nondvi": ("Corn -> Corn", 1, "medium"),
}

# Constant NDVI composites make min-max and CV arithmetic exact.
NDVI_VALUES = {
    "core-a": {2023: 0.30, 2024: 0.60},
    "core-b": {2023: 0.40, 2024: 0.40},
    "nonag": {2023: 0.25, 2024: 0.35},
    "nosoil": {2023: 0.30, 2024: 0.30},
    "nondvi": {2023: 0.30},
}


class SmokeFailure(AssertionError):
    """Raised when a smoke check fails."""


def _polygon(lon: float, lat: float, size: float = 0.004) -> dict:
    ring = [
        [lon, lat],
        [lon + size, lat],
        [lon + size, lat + size],
        [lon, lat + size],
        [lon, lat],
    ]
    return {"type": "Polygon", "coordinates": [ring]}


def _write_tiny_png(path: Path) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), "white").save(path, "PNG")


def _write_boundaries(path: Path) -> None:
    features = []
    for index, (field_id, spec) in enumerate(sorted(FIELDS.items(), key=lambda kv: kv[1][4])):
        area_acres = spec[0]
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "field_id": field_id,
                    "area_acres": area_acres,
                    "area_ha": round(area_acres * 0.40468564224, 2),
                },
                "geometry": _polygon(-58.82 + index * 0.01, -33.17),
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, indent=2),
        encoding="utf-8",
    )


def _write_crop_tables(tables_dir: Path) -> None:
    tables_dir.mkdir(parents=True, exist_ok=True)
    path = tables_dir / "test_cdl_2021_2025_full_composition.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["field_id", "year", "season", "crop_name", "pct", "crop_source"])
        for field_id, years in CROPS.items():
            for year, rows in years.items():
                for crop_name, pct in rows:
                    writer.writerow([field_id, year, "summer", crop_name, pct, "mnc"])

    rotation_path = tables_dir / "test_crop_rotation.csv"
    with rotation_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "field_id",
                "rotation_sequence",
                "crop_diversity",
                "rotation_confidence",
                "predicted_next_crop",
            ]
        )
        for field_id, (sequence, diversity, confidence) in ROTATION.items():
            writer.writerow([field_id, sequence, diversity, confidence, "Soybeans"])

    soil_path = tables_dir / "test_ssurgo_summary.csv"
    with soil_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "field_id",
                "n_mukeys",
                "n_components",
                "n_horizons",
                "avg_om_pct",
                "avg_ph",
                "total_aws_inches",
                "avg_cec",
                "avg_clay_pct",
                "avg_sand_pct",
                "dominant_soil",
                "drainage_class",
                "erosion_risk",
                "soil_source",
            ]
        )
        for field_id, (om, ph, awc, cec, clay, sand) in SOIL.items():
            writer.writerow(
                [
                    field_id,
                    1,
                    1,
                    2,
                    om,
                    ph,
                    awc,
                    cec,
                    clay,
                    sand,
                    "Test Soil",
                    "Moderately well drained",
                    "moderate",
                    "inta_entre_rios_100k",
                ]
            )


def _write_weather(farm_dir: Path) -> None:
    path = farm_dir / "derived" / "tables" / "test_weather_2021_2025.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        "field_id",
        "date",
        "T2M",
        "T2M_MAX",
        "T2M_MIN",
        "PRECTOTCORR",
        "ALLSKY_SFC_SW_DWN",
        "RH2M",
        "WS10M",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        # Two identical series (like the real AR farm) to trigger uniformity detection.
        for field_id in ("core-a", "core-b"):
            for year in YEARS:
                day = date(year, 1, 1)
                end = date(year, 12, 31)
                day_number = 0
                while day <= end:
                    day_number += 1
                    rain = 1.0 if day_number <= 100 else 0.0
                    writer.writerow(
                        [
                            field_id,
                            day.isoformat(),
                            15.0,
                            30.0,
                            10.0,
                            rain,
                            18.0,
                            65.0,
                            3.0,
                        ]
                    )
                    day += timedelta(days=1)


def _write_raster(path: Path, value: float) -> None:
    import numpy as np
    import rasterio

    path.parent.mkdir(parents=True, exist_ok=True)
    array = np.full((8, 8), value, dtype="float32")
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=8,
        width=8,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=rasterio.transform.from_origin(-58.82, -33.16, 0.0005, 0.0005),
    ) as dataset:
        dataset.write(array, 1)


def _write_sentinel(field_dir: Path, pipeline: Path, field_id: str) -> None:
    iso = f"{LATEST}-01-15"
    scene_id = f"S2A_{iso.replace('-', '')}"
    raster = field_dir / "satellite" / "sentinel" / str(LATEST) / scene_id / f"sentinel_{iso.replace('-', '')}_ndvi.tif"
    _write_raster(raster, 0.5)
    manifest = {
        "years": [
            {
                "year": LATEST,
                "status": "complete",
                "scene_count": 1,
                "scenes": [
                    {
                        "scene_id": scene_id,
                        "scene_date": iso,
                        "cloud_cover": 1.0,
                        "status": "complete",
                        "ndvi_tif": str(raster.relative_to(pipeline)),
                    }
                ],
            }
        ]
    }
    manifest_path = field_dir / "satellite" / "sentinel" / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _write_soil_polygon(field_dir: Path) -> None:
    path = field_dir / "soil" / "ssurgo_soil_types.geojson"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "field_id": field_dir.name,
                    "muname": "Test Soil",
                    "mukey": "999999",
                    "map_unit_share_pct": 100.0,
                    "om_r": 2.0,
                    "ph1to1h2o_r": 6.8,
                    "claytotal_r": 35.0,
                    "sandtotal_r": 8.0,
                    "awc_r": 1.5,
                    "drainagecl": "Moderately well drained",
                    "soil_source": "inta_entre_rios_100k",
                },
                "geometry": _polygon(-58.82, -33.17),
            }
        ],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _build_runtime(root: Path) -> Path:
    pipeline = root / "data-pipeline"
    farm = pipeline / "growers" / GROWER / "farms" / FARM
    _write_boundaries(farm / "boundary" / "field_boundaries.geojson")
    _write_crop_tables(farm / "derived" / "tables")
    _write_weather(farm)

    for field_id, spec in FIELDS.items():
        area_acres, json_crop, soil_present, latest_composite, _ = spec
        field_dir = farm / "fields" / field_id
        field_dir.mkdir(parents=True, exist_ok=True)
        (field_dir / "field.json").write_text(
            json.dumps(
                {
                    "field_id": field_id,
                    "display_name": field_id,
                    "field_slug": field_id,
                    "crop_name": json_crop,
                    "area_acres": area_acres,
                    "area_ha": round(area_acres * 0.40468564224, 2),
                    "country": "AR",
                    "state": "Entre Ríos",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        for year, value in NDVI_VALUES[field_id].items():
            if year == LATEST and not latest_composite:
                continue
            _write_raster(
                field_dir / "derived" / "features" / f"ndvi_year_{year}_composite.tif",
                value,
            )
        if field_id == "core-a":
            _write_sentinel(field_dir, pipeline, field_id)
            _write_soil_polygon(field_dir)
            for name in ("soil_component_map.png", "soil_horizon_table.png", "soil_texture_triangle.png"):
                _write_tiny_png(field_dir / "derived" / "features" / name)
            _write_tiny_png(field_dir / "derived" / "summaries" / "soil_properties.png")
    return root


def _run_wrapper(root: Path, out_dir: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DATA_PIPELINE_DATA_ROOT"] = str(root)
    command = [
        sys.executable,
        str(WRAPPER),
        "--grower",
        GROWER,
        "--farm",
        FARM,
        "--out",
        str(out_dir),
        "--build-only",
    ]
    return subprocess.run(
        command,
        cwd=str(REPO_ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def _read_csv(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _check_bundle(out_dir: Path) -> None:
    if not (out_dir / "manifest.json").exists():
        raise SmokeFailure("manifest.json missing")
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))

    if manifest["core_fields"] != ["core-a", "core-b"]:
        raise SmokeFailure(f"expected core fields in boundary order, got {manifest['core_fields']}")
    if manifest["latest_year"] != LATEST:
        raise SmokeFailure(f"expected latest year {LATEST}, got {manifest['latest_year']}")
    if manifest.get("skill_version") != "0.3.0" or manifest.get("package_version") != "v3":
        raise SmokeFailure(
            f"unexpected version metadata: skill={manifest.get('skill_version')} "
            f"package={manifest.get('package_version')}"
        )
    decision = manifest.get("decision", {})
    if "inspect or prioritize first" not in decision.get("question_template", ""):
        raise SmokeFailure(f"decision question missing from manifest: {decision}")
    if "{decision_year}" not in decision.get("question_template", ""):
        raise SmokeFailure(f"decision horizon not templated: {decision}")
    if decision.get("horizon_offset_years") != 1:
        raise SmokeFailure("decision horizon must offset the evidence year by one season")
    if manifest["weather"]["uniform_across_fields"] is not True:
        raise SmokeFailure("uniform weather series was not detected")

    expected_excluded = {"nonag", "nosoil", "nondvi"}
    if set(manifest["excluded_fields"]) != expected_excluded:
        raise SmokeFailure(f"unexpected excluded fields: {manifest['excluded_fields']}")
    if "Non-agricultural" not in manifest["excluded_fields"]["nonag"]:
        raise SmokeFailure(f"wrong nonag reason: {manifest['excluded_fields']['nonag']}")
    if "soil" not in manifest["excluded_fields"]["nosoil"].lower():
        raise SmokeFailure(f"wrong nosoil reason: {manifest['excluded_fields']['nosoil']}")
    if "NDVI" not in manifest["excluded_fields"]["nondvi"]:
        raise SmokeFailure(f"wrong nondvi reason: {manifest['excluded_fields']['nondvi']}")

    inventory = {row["field_id"]: row for row in _read_csv(out_dir / "field_inventory.csv")}
    if set(inventory) != set(FIELDS):
        raise SmokeFailure(f"inventory did not evaluate all fields: {sorted(inventory)}")
    if inventory["core-a"]["in_core"].lower() != "true":
        raise SmokeFailure("core-a should be core")
    if inventory["core-a"]["crop_label_conflict"].lower() != "true":
        raise SmokeFailure("core-a Wheat/Corn label conflict was not flagged")
    if inventory["core-b"]["crop_label_conflict"].lower() != "false":
        raise SmokeFailure("core-b should not have a crop label conflict")

    soil = {row["field_id"]: row for row in _read_csv(out_dir / "soil_summary.csv")}
    if set(soil) != {"core-a", "core-b"}:
        raise SmokeFailure(f"soil summary should cover core fields only, got {sorted(soil)}")
    # min-max OM (core-a 0, core-b 100), pH absolute (core-a 100, core-b 40),
    # AWC (core-a 100, core-b 0), CEC (core-a 100, core-b 0), conservation 65.
    expected_core_a = 0.25 * 0 + 0.20 * 100 + 0.20 * 100 + 0.15 * 100 + 0.20 * 65
    expected_core_b = 0.25 * 100 + 0.20 * 40 + 0.20 * 0 + 0.15 * 0 + 0.20 * 65
    if abs(float(soil["core-a"]["soil_health_score"]) - expected_core_a) > 0.05:
        raise SmokeFailure(
            f"core-a soil score {soil['core-a']['soil_health_score']} != {expected_core_a}"
        )
    if abs(float(soil["core-b"]["soil_health_score"]) - expected_core_b) > 0.05:
        raise SmokeFailure(
            f"core-b soil score {soil['core-b']['soil_health_score']} != {expected_core_b}"
        )
    if abs(float(soil["core-a"]["ph_score"]) - 100.0) > 0.05:
        raise SmokeFailure("pH score at optimum 6.8 must be 100")
    if abs(float(soil["core-b"]["ph_score"]) - 40.0) > 0.05:
        raise SmokeFailure("pH score at 8.0 must be 40 (linear penalty from 6.8)")

    metrics = _read_csv(out_dir / "field_year_metrics.csv")
    latest = {row["field_id"]: row for row in metrics if int(row["year"]) == LATEST}
    if set(latest) != {"core-a", "core-b"}:
        raise SmokeFailure(f"latest field-year metrics unexpected: {sorted(latest)}")
    # Constant composites: CV=0 for both -> stability score 50; mean/p95 min-max
    # give 100 to core-a (0.60) and 0 to core-b (0.40).
    expected_vigor_a = 0.60 * 100 + 0.25 * 100 + 0.15 * 50
    expected_vigor_b = 0.60 * 0 + 0.25 * 0 + 0.15 * 50
    if abs(float(latest["core-a"]["vigor_score"]) - expected_vigor_a) > 0.05:
        raise SmokeFailure(f"core-a vigor {latest['core-a']['vigor_score']} != {expected_vigor_a}")
    if abs(float(latest["core-b"]["vigor_score"]) - expected_vigor_b) > 0.05:
        raise SmokeFailure(f"core-b vigor {latest['core-b']['vigor_score']} != {expected_vigor_b}")

    # Management: managed share * 0.5 + diversity score * 0.3 + confidence * 0.2.
    # core-a: 80% -> 40, diversity 2 -> 50*0.3=15, high 100*0.2=20 => 75.
    # core-b: 55% -> 27.5, diversity 2 -> 15, low 40*0.2=8 => 50.5.
    if abs(float(latest["core-a"]["management_score"]) - 75.0) > 0.05:
        raise SmokeFailure(f"core-a management {latest['core-a']['management_score']} != 75")
    if abs(float(latest["core-b"]["management_score"]) - 50.5) > 0.05:
        raise SmokeFailure(f"core-b management {latest['core-b']['management_score']} != 50.5")

    campaigns = {row["campaign"]: row for row in _read_csv(out_dir / "weather_campaign.csv")}
    if campaigns["2022/23"]["complete"].lower() != "false":
        raise SmokeFailure("2022/23 campaign should be partial (record starts 2023-01-01)")
    if campaigns["2023/24"]["complete"].lower() != "true":
        raise SmokeFailure("2023/24 campaign should be complete")
    if abs(float(campaigns["2023/24"]["rain_mm"]) - 100.0) > 0.05:
        raise SmokeFailure(f"2023/24 rain {campaigns['2023/24']['rain_mm']} != 100.0")

    annual = {row["year"]: row for row in _read_csv(out_dir / "weather_annual.csv")}
    if abs(float(annual["2023"]["rain_mm"]) - 100.0) > 0.05:
        raise SmokeFailure(f"2023 annual rain {annual['2023']['rain_mm']} != 100.0")
    if abs(float(annual["2024"]["rain_mm"]) - 100.0) > 0.05:
        raise SmokeFailure(f"2024 annual rain {annual['2024']['rain_mm']} != 100.0")

    ts = _read_csv(out_dir / "ndvi_timeseries.csv")
    if len(ts) != 1 or ts[0]["field_id"] != "core-a":
        raise SmokeFailure(f"unexpected sentinel time series rows: {ts}")

    for name in (
        "field_summary.csv",
        "crop_history_long.csv",
        "crop_year.csv",
        "rotation.csv",
        "map_fields.geojson",
        "soil_polygons.geojson",
        "corn_zones.geojson",
        "soilgrids_crosscheck.csv",
    ):
        if not (out_dir / name).exists():
            raise SmokeFailure(f"missing bundle output {name}")
    if not list((out_dir / "ndvi_maps").glob("*.png")):
        raise SmokeFailure("no NDVI preview PNGs were rendered")

    soil_images = manifest.get("soil_images", {})
    if soil_images.get("source_title") != "INTA Entre Ríos 1:100k":
        raise SmokeFailure(f"unexpected soil image source title: {soil_images.get('source_title')}")
    core_a_images = soil_images.get("by_field", {}).get("core-a", {})
    for panel in ("component_map", "horizon_detail", "texture_triangle", "soil_properties"):
        rel = core_a_images.get(panel)
        if not rel or not (out_dir / rel).exists():
            raise SmokeFailure(f"missing soil image panel {panel}: {rel}")


def _check_app(out_dir: Path) -> None:
    try:
        import plotly  # noqa: F401
        import streamlit  # noqa: F401
    except ImportError:
        print("SKIP: Streamlit/Plotly not installed; app render check skipped")
        return

    env = dict(os.environ)
    env["ROW_CROP_DASHBOARD_BUNDLE"] = str(out_dir)
    code = (
        "from streamlit.testing.v1 import AppTest\n"
        f"at = AppTest.from_file({str(APP)!r}, default_timeout=120)\n"
        "at.run()\n"
        "assert not at.exception, [e.value for e in at.exception]\n"
        "assert len(at.tabs) == 6, [t.label for t in at.tabs]\n"
        "assert at.radio[0].value == 'Satellite', at.radio[0].value\n"
        "html_text = ' '.join(m.value for m in at.markdown)\n"
        "assert 'DECISION THIS DASHBOARD SUPPORTS' in html_text\n"
        "assert '2025 season' in html_text\n"
        "assert 'Evidence year: 2024 (latest available)' in html_text\n"
        "assert 'Inspect core-b first' in html_text\n"
        "assert 'Selected field' in html_text and 'core-a' in html_text\n"
        "assert 'mean NDVI' in html_text and 'Weather' in html_text\n"
        "at.sidebar.selectbox[1].set_value('core-b').run()\n"
        "assert not at.exception, [e.value for e in at.exception]\n"
        "html_text = ' '.join(m.value for m in at.markdown)\n"
        "assert 'core-b' in html_text\n"
        "at.sidebar.multiselect[0].set_value(['Corn']).run()\n"
        "assert not at.exception, [e.value for e in at.exception]\n"
        "html_text = ' '.join(m.value for m in at.markdown)\n"
        "assert 'Filtered view' in html_text and 'Only core-a matches' in html_text, html_text[:500]\n"
        "at.radio[0].set_value('Streets').run()\n"
        "assert not at.exception, [e.value for e in at.exception]\n"
        "print('APP_OK')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0 or "APP_OK" not in result.stdout:
        raise SmokeFailure(
            f"Streamlit app failed on synthetic bundle:\n{result.stdout}\n{result.stderr}"
        )
    print("PASS: Streamlit app renders all tabs on the synthetic bundle")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="row-crop-dashboard-smoke-") as tmp:
        root = Path(tmp) / "runtime"
        _build_runtime(root)
        out_dir = Path(tmp) / "bundle"
        result = _run_wrapper(root, out_dir)
        if result.returncode != 0:
            raise SmokeFailure(
                f"wrapper failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
            )
        _check_bundle(out_dir)
        print("PASS: dashboard bundle invariants on synthetic runtime")
        _check_app(out_dir)
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SmokeFailure as error:
        print(f"FAIL: {error}", file=sys.stderr)
        raise SystemExit(1)
