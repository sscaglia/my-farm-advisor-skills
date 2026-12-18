# Row Crop Intelligence Data Dashboard

**Decision this dashboard supports:** *Which core field should the grower
inspect or prioritize first for the next season — and what is driving that
priority?* The default view shows the latest available crop year (2025) as the
evidence base for the 2026 planning horizon; changing the sidebar crop year
updates both labels dynamically.

Reusable grower-level dashboard skill for **integrated field intelligence** on a
farm. It builds a compact, self-describing bundle from the runtime data tree,
then serves an interactive **Streamlit + Plotly** app with six tabs:

0. **Top decision banner** — states the single decision question, evidence
   year, decision horizon, scoring logic, and a dynamic current-view priority
   call (first field to inspect, weakest component, highest-ranked field).
1. **Overview** — styled KPI cards, selected-field hero and snapshot
   (NDVI/vigor, soil, crop/rotation, farm-level weather), selected-field mini
   map with boundaries, latest NDVI composite preview, plus the farm-wide
   field intelligence ranking, vigor-vs-soil scatter, and auto-generated
   interpretation.
2. **Farm map** — satellite-basemap choropleth of core fields (Esri World
   Imagery by default, switchable to streets), visible field boundary outlines,
   magenta highlight of the selected field, and zoom-to-field extent (with a
   whole-farm fit option and optional grey context for excluded fields).
3. **Crop health & rotation** — multi-year NDVI composites, Sentinel-2 scene
   time series, per-pixel NDVI preview, crop composition by year, and corn
   NDVI zones where available.
4. **Weather & climate** — farm-level rainfall, temperature, heat days, dry
   spells, and cumulative GDD by campaign.
5. **Soil & sustainability** — INTA soil properties, weighted soil-health
   score components, soil map units, INTA field soil imagery (component map,
   horizon detail, texture triangle, profile summary), and a SoilGrids 250 m
   cross-check.
6. **Field explorer** — per-field detail, comparison table, all-field coverage
   audit, and provenance/caveats.

It is designed to evaluate **all fields for a grower**, apply one transparent
eligibility rule, and explain why any field is excluded instead of silently
dropping it.

## Quick start

Install the dashboard dependencies into the runtime virtualenv once:

```bash
~/my-farm-advisor-runtime/data-pipeline/.venv/bin/pip install streamlit plotly
```

From the repository root:

```bash
export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/dashboard/run_row_crop_dashboard.py \
  --grower ar-grower --farm ar-farm
```

The command builds the bundle under:

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/<grower>/farms/<farm>/derived/dashboards/row-crop-intelligence/
```

and launches Streamlit at `http://localhost:8501` (override with `--port` and
`--address`). Build only without launching:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/dashboard/run_row_crop_dashboard.py \
  --grower ar-grower --farm ar-farm --build-only
```

Direct CLI (if the skill source is on `PYTHONPATH`):

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/dashboard/row-crop-intelligence/src/cli.py \
  --grower ar-grower --farm ar-farm
```

## Where to look in the runtime dataset

Root: `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/`

Reference farm folder: `growers/ar-grower/farms/ar-farm/`

| Input | Path under the farm folder | Used for |
| --- | --- | --- |
| Field metadata | `fields/<field>/field.json` | area, identity, human crop hint |
| Field boundaries | `boundary/field_boundaries.geojson` | map layers, field order, centroids |
| Crop composition | `derived/tables/*_cdl_2021_2025_full_composition.csv` | crop mix by field-year (INTA MNC for AR) |
| Crop rotation | `derived/tables/*_crop_rotation.csv` | rotation sequence, diversity, confidence, outlook |
| Soil summary | `derived/tables/*_ssurgo_summary.csv` | INTA/SSURGO properties and categories |
| Soil map units | `fields/<field>/soil/ssurgo_soil_types.geojson` | soil polygon map and INTA soil figures |
| Yearly NDVI composites | `fields/<field>/derived/features/ndvi_year_<year>_composite.tif` | composite NDVI statistics and previews |
| Sentinel-2 scenes | `fields/<field>/satellite/sentinel/manifest.json` + `*_ndvi.tif` | NDVI scene time series |
| Daily weather | `derived/tables/*_weather_2021_2025.csv` | rainfall, temperature, GDD, heat, dry spells |
| Corn NDVI zones | `derived/zones/*_field_zones.gpkg` | optional corn zone map |
| SoilGrids cross-check | `shared/soilgrids/tables/soilgrids_field_stats.parquet` | optional 250 m independent soil audit |

The built dashboard bundle is written outside the repository under:

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/ar-grower/farms/ar-farm/derived/dashboards/row-crop-intelligence/
```

## Reference farm: `ar-grower` / `ar-farm` (Entre Ríos, Argentina)

All 10 farm fields are evaluated against the core eligibility rule:

- managed crop share ≥ 50% in the latest MNC year (2025),
- soil survey summary row present (INTA),
- latest-year NDVI composite present.

| Result | Fields | Reason |
| --- | --- | --- |
| Core analytics (5 fields, 1,363.2 ac) | `ar-r1`, `ar-r2`, `ar-r3`, `ar-o5`, `ar-o7` | Pass all three checks |
| Excluded (non-agricultural in 2025) | `ar-o1` (8.1%), `ar-o2` (0.2%), `ar-o3` (1.1%) | Managed crop share below 50% |
| Excluded (missing INTA soil summary) | `ar-o4`, `ar-o6` | No soil survey summary row |

`ar-o7` is kept because it passes the rule at 55.6% managed crop in 2025, with
an explicit caveat that its NDVI includes non-crop vegetation and its rotation
confidence is low. `ar-r3` is flagged as a crop-label conflict: `field.json`
says Wheat, while INTA MNC 2025 says Soybeans (97.7%).

The Argentine soil figures are generated from the INTA Entre Ríos 1:100,000
soil table. Runtime filenames and some schema fields contain `ssurgo` only
because the runtime uses a US-compatible schema; no USDA SSURGO data are used
for these fields. The dashboard labels the soil imagery as INTA.

## Scoring summary

| Score | Weights / definition |
| --- | --- |
| Soil health | OM 25%, pH 20%, AWC 20%, CEC 15%, conservation (drainage + erosion) 20% |
| Crop vigor | composite NDVI mean 60%, p95 peak 25%, inverse NDVI CV 15%; min-max across core fields per year |
| Management | managed crop share 50%, crop diversity 30%, rotation confidence 20% |
| Field intelligence | vigor 50%, soil health 30%, management 20% |

Full definitions and caveats: [`GUIDE.md`](GUIDE.md). The final-project narrative,
dataset notes, dashboard walkthrough, interpretation and AI-usage record are in
[`docs/SUPPLEMENTARY_DASHBOARD_INFO.md`](docs/SUPPLEMENTARY_DASHBOARD_INFO.md).

## Package versions

Portable delivery packages are versioned per improvement cycle:

- v1: initial local dashboard package (unversioned ZIP, superseded).
- v2: `row-crop-intelligence-portable_v2.zip` — selected-field Overview
  snapshot, mini map and NDVI preview, and styled KPI/snapshot cards
  (`SKILL_VERSION = 0.2.0`, `PACKAGE_VERSION = v2`).
- v3: `row-crop-intelligence-portable_v3.zip` — one-decision framing at the
  top of the dashboard with dynamic evidence-year → decision-horizon wording
  and a current-view priority call; decision metadata recorded in
  `manifest.json` (`SKILL_VERSION = 0.3.0`, `PACKAGE_VERSION = v3`).

The skill source directory stays stable at
`my-farm-advisor/dashboard/row-crop-intelligence/`; only the distributed ZIP
and the `skill_version` / `package_version` metadata increment (`v4`, `v5`, …).

## Deliverable coverage

| Requirement | Where it appears |
| --- | --- |
| ≥ 2 exploratory visualizations | Field intelligence ranking bar chart, vigor-vs-soil scatter, multi-year NDVI lines, crop composition bars, soil component bars, SoilGrids cross-check bars |
| ≥ 1 geospatial map | Satellite-default farm map, selected-field Overview mini map, soil map-unit choropleth, NDVI previews, optional corn zone map |
| ≥ 1 weather/climate visualization | Annual rainfall bars, monthly rainfall + temperature dual-axis chart, cumulative GDD campaign curves, campaign metric cards |
| ≥ 1 soil health / sustainability metric | Weighted INTA soil health score with OM, pH, AWC, CEC, and conservation components |
| Single decision focus | Top decision banner and README decision statement: which core field to inspect first next season and why |

## Dependencies

- Runtime virtualenv packages: `streamlit`, `plotly`, plus the existing
  `pandas`, `numpy`, `geopandas`, `rasterio`, `matplotlib`, and `Pillow`
  already used by the data pipeline (`Pillow` is used at bundle build time to
  downscale soil figures; the soil figure renderer uses `matplotlib`).
- Runtime inputs come only from the approved `data-pipeline` tree; the app
  reads only the compact bundle. Map basemap tiles (Esri World Imagery or
  OpenStreetMap) are fetched by the browser, not by the app; field overlays and
  all charts still render if tiles are unavailable.

## Files

- [`SKILL.md`](SKILL.md) — compact routing entrypoint.
- [`GUIDE.md`](GUIDE.md) — method contract, score formulas, artifact contract.
- [`PROVENANCE.md`](PROVENANCE.md) — origin and reference dataset record.
- [`AGENTS.md`](AGENTS.md) — local invariants and validation commands.
- [`docs/SUPPLEMENTARY_DASHBOARD_INFO.md`](docs/SUPPLEMENTARY_DASHBOARD_INFO.md) — final-project supplementary write-up.
- `src/` — `config.py`, `metrics.py`, `build_bundle.py`, `app.py`, `cli.py`.
