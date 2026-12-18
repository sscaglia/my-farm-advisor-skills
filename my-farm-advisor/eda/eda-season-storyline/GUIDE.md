---
name: eda-season-storyline
description: Render one aligned field-season dashboard per year (Sentinel-2 NDVI, daily precipitation, temperature extremes, cumulative GDD) with generated annotations and captions, plus an event table and manifest.
version: 0.1.0
tags: [eda, season, ndvi, weather, gdd, dashboard, sentinel-2, cdl]
---

# Workflow: eda-season-storyline

Code-backed EDA subskill. It reads one field from the runtime tree, computes a season of
satellite and weather metrics, and writes a dashboard, an event table, a summary CSV and
a manifest per year. Nothing is downloaded, nothing is written back into the grower tree,
and no figure is hand-annotated: every label on the image comes from the event table that
is written beside it.

## When to use it

- You have one field and want to see, year by year, **how the season actually went** —
  when it greened up, when the rain arrived, how hot it got, how the heat units
  accumulated.
- You are explaining a model input or a yield gap and need a single image that puts crop
  condition and weather on the same dated axis.
- You are re-running after a data rebuild and want the same dashboard to compare against
  the last one.

Do **not** use it when:

- you want to compare fields or growers — use
  [`eda-field-comparison`](../eda-field-comparison/README.md);
- you want a map or a per-pixel vegetation image — the `imagery/` subtree and the
  pipeline's own `render_field_maps.py` cover that;
- you want a yield prediction or a causal attribution — out of scope by design;
- you want a field-year outside the runtime's CDL years (see *Boundaries* below).

## Quick start

```bash
export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/eda/run_season_storyline.py \
  --grower ia-grower --field ia-r3 \
  --years 2021 2022 2023 2024 2025 --prototype-year 2024 \
  --out /tmp/season-storyline
```

The entrypoint is a thin runtime wrapper around `src/cli.py`; call the CLI directly only
if the skill tree is already on `sys.path`.

## The four panels

| Panel | Drawn from | Annotated with |
| --- | --- | --- |
| 01 NDVI | Sentinel-2 field mean per scene | scene count, longest gap, accumulation, peak (value, date, GDD) |
| 02 Precipitation | daily `PRECTOTCORR` | heaviest day, season total vs climate mean, dry spell |
| 03 Temperature | daily `T2M` with a `T2M_MIN`–`T2M_MAX` band | 0 °C and 32 °C thresholds, hottest day (named in the subtitle), heat and frost counts |
| 04 Cumulative GDD | `sum(max(T2M − 10, 0))` | 500 / 1,000 / 1,500 milestones, same-field multi-year mean |

Every panel shares one `MonthLocator` date axis, so a vertical read across the figure is
a single date. That alignment is the product; the individual charts are deliberately
plain.

## Definitions and thresholds

All numeric definitions live in `src/weather.py` and are copied into the manifest so a
reader of the JSON never has to open the code.

| Constant | Value | Why |
| --- | --- | --- |
| `GDD_BASE_C` | 10.0 | corn/soy base temperature; matches the field-comparison EDA |
| `HEAT_THRESHOLD_C` | 32.0 | both crops slow above it |
| `FROST_THRESHOLD_C` | 0.0 | `T2M_MIN ≤ 0` |
| `WET_DAY_MM` | 1.0 | below this the day is not a rain day |
| `HEAVY_RAIN_MM` | 25.0 | chart reference line only |
| `MIN_DRY_SPELL_DAYS` | 14 | shorter runs are noise on a 214-day window |
| `SPLIT_DOMINANCE_PCT` | 60.0 | same split threshold as `eda-field-comparison` |
| `MIN_NDVI_VALID_FRACTION` | 0.30 | a scene below this valid-pixel share is unusable |

GDD uses the daily **mean** temperature, not the max/min average. The two differ by a few
percent; the field-comparison EDA already uses the mean, and a second definition would
make cross-skill numbers disagree.

## Rules that keep the numbers honest

1. **The season window filters scenes, and it is stated.** Default 1 Apr – 31 Oct.
   Scenes outside it are recorded in the manifest under
   `ndvi_scenes_outside_season` with the reason, never silently dropped.
2. **Scene gaps are measured positionally.** `scenes.iloc[1:] - scenes.iloc[:-1]` keeps
   original labels, so pandas aligns row-for-row and every gap becomes 0 days. The
   positional slice is the whole point — the smoke test fails if it regresses.
3. **The caption is generated from the event table.** `src/events.py` builds one event
   per plotted fact, then composes the sentences from those events. The image and the
   JSON therefore cannot disagree.
4. **Crop class comes from the CDL table, never from the boundary hint.** A table whose
   `crop_source` is not `cdl` is rejected by name.
5. **Oral history is not data.** Nothing in the captions assigns cause. "NDVI fell after
   the dry spell" is a statement about two panels, not a diagnosis.
6. **A dry season gets no phantom rain callout.** If the heaviest day is below 1 mm, the
   heaviest-rain event is not emitted at all.

## Boundaries

- **US CDL only.** The crop-year selection needs a USDA CDL table. The Argentine MNC
  table in the runtime is not CDL and is rejected. Argentine seasons also peak in
  December-February, which the default Apr-Oct window would miss entirely — `ar-r1` was
  considered for the Assignment 3 prototype and rejected for both reasons.
- **Not every crop-year can be rendered.** A year needs both a CDL row and at least one
  usable in-season scene; `--years` fails loudly rather than writing an empty panel.
- **One field at a time.** Looping fields is a shell loop, not a flag: the climate
  reference is defined per field.

## Artifact contract

```
<out>/<field>/
  <field>_<year>_season_dashboard.png
  <field>_<year>_events.json
  <field>_season_summary.csv
  events_all_years.csv
  manifest.json
```

`manifest.json` carries the field identity, the season window, the definitions above,
the climate reference years and means, weather coverage per calendar year, and the
SHA-256 of every input file. A regenerated dashboard that cites a different input hash
is a different dataset, not a styling change.

## Offline check

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/tests/smoke_season_storyline.py
```

Builds a synthetic runtime in a temp directory (weather, CDL table, two years of tiny
NDVI rasters), renders both dashboards, and asserts the scene count, a 61-day gap, the
peak date, the caption totals, and that an MNC `crop_source` is rejected.

## Adding a panel

A new panel means three edits, in this order: a metric in `weather.py` or `ndvi.py`, an
event code in `events.py` (plus the caption sentence), and a GridSpec row in
`figures.py`. Never compute a number inside `figures.py` — the renderer takes finished
frames and finished events, so the CSV stays the source of truth.
