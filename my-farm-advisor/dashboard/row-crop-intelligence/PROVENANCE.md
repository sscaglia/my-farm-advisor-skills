# Provenance

## What this is

`row-crop-intelligence` — a reusable, grower-level Streamlit + Plotly dashboard
subskill for integrated row-crop intelligence (crop vigor, rotation, weather,
soil health, sustainability indicators, geospatial maps).

## Origin

Written in this repository for the final project **Row Crop Intelligence Data
Dashboard** (due Dec 18, 2026). No third-party skill, template, or repository was
copied into this folder; the application and bundle builder are original to this
tree.

Prior art reused by reference, not by vendoring:

- [`eda-field-comparison`](../../eda/eda-field-comparison/README.md) — subskill
  layout (README / GUIDE / AGENTS, thin runtime wrapper), crop-composition and
  weather metric concepts, and the rule that crop identity comes from the
  crop map rather than the boundary hint.
- [`eda-season-storyline`](../../eda/eda-season-storyline/README.md) — runtime
  wrapper pattern through `reporting_bootstrap.ensure_skill_path`, Sentinel-2-only
  NDVI rule (Landsat offset caveat), and weather/campaign definitions.
- `data-pipeline/src/scripts/reporting_bootstrap.py` and
  `data-pipeline/src/scripts/lib/runtime_paths.py` — runtime resolution.
- [`data-pipeline/README.md`](../../data-pipeline/README.md) — runtime tree and
  entrypoint conventions.

## Reference dataset

Built and verified against the `ar-grower` / `ar-farm` runtime:

| Item | Value |
| --- | --- |
| Grower / farm | `ar-grower` / `ar-farm`, Entre Ríos, Argentina |
| Fields evaluated | 10 fields, 3,147.8 ac farm total |
| Core fields | `ar-r1`, `ar-r2`, `ar-r3`, `ar-o5`, `ar-o7` (1,363.2 ac) |
| Excluded fields | `ar-o1`, `ar-o2`, `ar-o3` (non-agricultural in 2025), `ar-o4`, `ar-o6` (missing INTA soil summary) |
| Crop years | 2021–2025 |
| Crop history | INTA Mapa Nacional de Cultivos (MNC), summer composition |
| NDVI composites | Sentinel-2 yearly composites, `derived/features/ndvi_year_<year>_composite.tif` |
| NDVI time series | Sentinel-2 scenes only; Landsat not mixed |
| Weather | NASA POWER daily series 2021–2025, identical across all fields |
| Soil | INTA Entre Ríos 1:100,000 survey summary and INTA soil figures; SoilGrids 250 m cross-check. Legacy `*ssurgo*` runtime filenames are schema names only, not USDA SSURGO data |
| Crop conflict | `ar-r3`: `field.json` says Wheat; MNC 2025 says Soybeans (97.7%) |
| Partial field caveat | `ar-o7`: 55.6% managed crop in 2025; earlier years predominantly non-agricultural |

## Versions

- Skill version: `0.3.0` (`skill_version` in every bundle `manifest.json`);
  package `v3` (`package_version`, distributed as
  `row-crop-intelligence-portable_v3.zip`). The skill source path remains
  stable across package cycles.
- One-decision framing is recorded in `manifest.json` under `decision`:
  integrated field intelligence for field inspection prioritization, with the
  evidence year and next-season decision horizon made explicit.
- Data pipeline runtime conventions follow the existing `my-farm-advisor`
  data-pipeline tree.
