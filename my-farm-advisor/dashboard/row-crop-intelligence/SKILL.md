---
name: row-crop-intelligence
description: Build and launch a decision-first grower-level Streamlit + Plotly row-crop intelligence dashboard answering which core field to inspect or prioritize first next season and why, with styled KPIs, selected-field Overview snapshot and mini map, integrated field ranking, farm satellite map, Sentinel-2 NDVI time series, crop rotation, weather/climate, INTA soil health, and all-field coverage audit.
version: 0.3.0
package_version: v3
tags: [dashboard, streamlit, plotly, row-crop, ndvi, weather, soil, rotation, argentina, desirability]
---

# Row Crop Intelligence Dashboard

**Decision supported:** *Which core field should the grower inspect or
prioritize first for the next season — and what is driving that priority?*
Evidence is the selected crop year (latest available: 2025); the decision
horizon is the following season (2026 by default).

Reusable grower-level dashboard skill. It builds a compact CSV/GeoJSON/JSON/PNG
bundle from the runtime data tree and serves an interactive Streamlit + Plotly
app. Every grower field is evaluated; core analytic fields are selected by an
explicit, documented rule and excluded fields are shown with reasons.

## When to use it

Use this skill when the user wants:

- one integrated dashboard for a grower/farm across crop vigor, rotation,
  weather/climate, and soil/sustainability;
- an all-field coverage audit with a transparent core-field rule;
- a locally runnable, reusable dashboard that can be pointed at another
  grower/farm in the runtime tree.

Do **not** use it for yield prediction, economic forecasting, or hosted
deployment — it is a locally runnable screening/decision-support dashboard.

## Quick start

```bash
export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/dashboard/run_row_crop_dashboard.py \
  --grower ar-grower --farm ar-farm
```

Add `--build-only` to build the bundle without launching Streamlit. Output goes
to `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/<grower>/farms/<farm>/derived/dashboards/row-crop-intelligence/`.

## Read next

- [`README.md`](README.md) — overview, reference farm, quick start.
- [`GUIDE.md`](GUIDE.md) — method contract, scoring formulas, artifact contract.
- [`docs/SUPPLEMENTARY_DASHBOARD_INFO.md`](docs/SUPPLEMENTARY_DASHBOARD_INFO.md) — overview, datasets, dashboard explanation, interpretation, AI usage.
- [`PROVENANCE.md`](PROVENANCE.md) — origin and reference dataset.
- [`AGENTS.md`](AGENTS.md) — local invariants and validation.

## Guardrails

- Crop identity comes from the INTA MNC composition table, not `field.json`
  hints; conflicts are flagged, not hidden.
- Weather is farm-level when all fields share one NASA POWER daily series.
- Sentinel-2 is the only NDVI time-series sensor; Landsat NDVI is not mixed
  because the runtime's Landsat NDVI has a documented offset.
- Scores are transparent screening indices, not yield claims or prescriptions.
