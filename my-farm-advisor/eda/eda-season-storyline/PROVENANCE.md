# Provenance

## What this is

`eda-season-storyline` — a runnable EDA subskill that renders one aligned field-season
dashboard per year (Sentinel-2 NDVI, daily precipitation, temperature extremes,
cumulative GDD), with generated annotations, an event table, a summary CSV and a
manifest.

## Origin

Written in this repository for **Assignment 3** (crop health and environmental
analysis). No third-party skill, template or repository was copied into this folder; the
code is original to this tree.

Prior art reused by reference, not by vendoring:

- [`eda-field-comparison`](../eda-field-comparison/README.md) — the subskill layout
  (README / GUIDE / AGENTS, thin runtime wrapper, sync-test pattern), the
  `SPLIT_DOMINANCE_PCT` threshold, and the GDD base-10 mean-`T2M` definition.
- `data-pipeline/src/scripts/lib/runtime_paths.py` and `reporting_bootstrap` — runtime
  resolution, consumed through the wrapper.

## Reference dataset

The committed fixtures under `examples/output/` come from the Assignment 3 runtime:

| Item | Value |
| --- | --- |
| Field | `ia-r3`, Kossuth County, Iowa, 661.9 ac |
| Grower / farm | `ia-grower` / `ia-farm` |
| Crop years | 2021 soy, 2022 corn, 2023 soy, 2024 corn, 2025 soy |
| Prototype year | 2024 (corn, 97.6 % CDL, 7 scenes) |
| Season window | 1 Apr – 31 Oct |
| Weather | `fields/ia-r3/weather/daily_weather.csv`, NASA POWER, 1,827 days, no gaps |
| NDVI | Sentinel-2 L2A `*_ndvi.tif`, polygon-masked field mean |
| Crop class | `derived/tables/ia_<year>_cdl.csv`, `crop_source=cdl` |

## Field selection note

`ar-r1` (Larroque, Entre Ríos, Argentina) was the first candidate and was rejected: the
runtime has no Argentine CDL (the `ar_<year>_cdl.csv` tables are INTA MNC, not USDA
CDL), and the Sentinel archive for that field holds no December-February scenes, which
is exactly the summer-crop peak the dashboard exists to show. The assignment's fallback
(Illinois or Iowa) was used, preferring the cleaner scene cadence over the more dramatic
year.

## Versions

- Skill version: `0.1.0` (recorded in `manifest.json` as `skill_version`).
- Metric definitions are documented in [`GUIDE.md`](GUIDE.md) and copied into every
  manifest so an artifact is self-describing.
