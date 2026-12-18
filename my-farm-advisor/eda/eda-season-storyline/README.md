# Season Storyline (NDVI · rainfall · temperature · GDD)

One field, one growing season, four panels on a shared date axis. For each year you
ask for, this subskill renders a single dashboard that lines up the satellite greenness
curve, the daily rainfall, the temperature band with its extremes, and cumulative
growing degree days — then writes the same numbers as an event table, a summary row,
and a JSON manifest.

The point is **alignment, not chart variety**. A rain event, a heat spike and a drop in
NDVI only mean something when they sit on the same dated axis.

- Method contract and definitions: [`GUIDE.md`](GUIDE.md)
- Local editing rules and invariants: [`AGENTS.md`](AGENTS.md)
- Where this sits in EDA routing: [`../INDEX.md`](../INDEX.md)
- Source and import record: [`PROVENANCE.md`](PROVENANCE.md)

## The prototype

`ia-r3` · Kossuth County, Iowa · 661.9 ac · **corn, 97.6 % of field pixels in the USDA
CDL**. Season 1 Apr – 31 Oct 2024, 214 days of complete weather, 7 clean Sentinel-2
scenes.

![ia-r3 2024 season dashboard](examples/output/ia-r3_2024_season_dashboard.png)

Wet year, dry finish: 748 mm of rain (+144 mm against the 2021-2025 mean), the heaviest
day 57.8 mm on 21 May, then 40 consecutive days under 1 mm from 20 Sep. Only 7 days
reached 32 °C, and NDVI peaked at 0.59 on 3 Aug, 1,034 GDD₁₀ into the season.

Every other year of the same field is rendered by the same command and lives beside it
in `examples/output/`: [2021](examples/output/ia-r3_2021_season_dashboard.png) (soy,
559 mm), [2022](examples/output/ia-r3_2022_season_dashboard.png) (corn, 455 mm, the dry
year), [2023](examples/output/ia-r3_2023_season_dashboard.png) (soy, 500 mm, hottest at
40.2 °C), [2025](examples/output/ia-r3_2025_season_dashboard.png) (soy 90.4 %,
759 mm).

All five are regenerated from the Assignment 3 runtime and reviewed against the
five-point figure gate in [`CONTRIBUTING.md`](../../../CONTRIBUTING.md). They are
demonstration fixtures — regenerate for any other runtime.

## What it produces

| File | Contents |
| --- | --- |
| `<field>_<year>_season_dashboard.png` | the four-panel dashboard plus generated captions |
| `<field>_<year>_events.json` | every plotted event with panel tag, date, value, unit, sentence |
| `<field>_season_summary.csv` | one row per year: crop, CDL share, scenes, gaps, rainfall, GDD, heat/frost days |
| `events_all_years.csv` | the event table stacked across years, for diffing runs |
| `manifest.json` | inputs with SHA-256, definitions, climate reference, warnings |

`examples/output/ia-r3_2024_events.json` and
`examples/output/ia-r3_season_summary.csv` are committed so the numbers in the image
can be checked without a runtime.

## Run it

```bash
export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/eda/run_season_storyline.py \
  --grower ia-grower --field ia-r3 \
  --years 2021 2022 2023 2024 2025 --prototype-year 2024 \
  --out /tmp/season-storyline
```

Writes to `<runtime>/data-pipeline/eda/season-storyline/<field>` by default. Omit
`--years` to use every year that has **both** weather and Sentinel scenes.

| Flag | Effect |
| --- | --- |
| `--years 2021 2024` | seasons to render; also the set the climate mean is computed from |
| `--prototype-year` | records the documented example in the manifest (no effect on the images) |
| `--season-start` / `--season-end` | `MM-DD` window, default `04-01` – `10-31` |
| `--min-valid-fraction` | drop a scene below this share of valid pixels (default `0.30`) |
| `--out DIR` | artifact root instead of the runtime default |
| `--farm` | farm slug when a grower has more than one farm |

## Inputs

Read from the approved runtime tree only. Nothing is downloaded and nothing is written
back into the grower tree.

| Input | Path under `growers/<grower>/farms/<farm>/` | Used for |
| --- | --- | --- |
| Field identity | `fields/<field>/field.json` | title, acres, county/state |
| Daily weather | `fields/<field>/weather/daily_weather.csv` | rainfall, temperature, GDD |
| CDL crop-year table | `derived/tables/<code>_<year>_cdl.csv` | the crop label and its share |
| Scene index | `fields/<field>/satellite/sentinel/manifest.json` | scene dates and raster paths |
| NDVI rasters | `.../sentinel/<year>/<scene>/<scene>_ndvi.tif` | the field-mean greenness curve |

The CDL table is required to declare `crop_source=cdl`. An Argentine MNC table is
written by the pipeline with the same `*_cdl.csv` filename, so the loader rejects it by
content rather than by name.

## Metrics

| Metric | Definition as drawn |
| --- | --- |
| GDD₁₀ | `sum(max(T2M − 10, 0))` over the season, daily **mean** `T2M` |
| Wet day | `PRECTOTCORR ≥ 1 mm` |
| Heavy-rain day | `PRECTOTCORR ≥ 25 mm` (a chart rule, not an agronomic threshold) |
| Heat day | `T2M_MAX ≥ 32 °C` |
| Frost day | `T2M_MIN ≤ 0 °C` |
| Dry spell | longest run of consecutive days with `PRECTOTCORR < 1 mm`, reported from 14 days |
| NDVI peak | highest scene mean, with the GDD₁₀ accumulated on that date |
| Green-up | fastest NDVI rise whose end date is on or before 31 Jul |
| NDVI accumulation | trapezoidal `Σ NDVI·days` across the observed scenes |
| Climate reference | same field, same window, mean across the years passed in `--years` |

## Read it as shape, not as a verdict

- **Seven scenes per season.** The clearest Sentinel-2 acquisitions leave gaps of
  33-55 days; the line is a straight interpolation between observations and the panel
  subtitle states the count and longest gap. Never read a single segment as a trend.
- **NDVI is one number per scene.** It is the mean of the polygon-masked field, so it
  cannot show a drowned corner or a missed strip. Absolute values read low for this
  pipeline's product (corn 2024 peaks at 0.59); compare seasons, not thresholds.
- **Sentinel-2 only.** The runtime also carries Landsat NDVI, but those rasters do not
  reproduce from their own red/NIR bands (ia-r3 2024-07-12 stores 0.859 where the bands
  give 0.439, and the same offset appears on other fields). Mixing sensors would inject
  that offset into the curve.
- **Weather is a grid cell, not a rain gauge.** NASA POWER daily values for the field's
  county cell; `ia-r2` and `ia-r3` share an identical series, so a between-field
  comparison would compare nothing.
- **The climate mean moves with `--years`.** Pass the same year set every time or the
  "vs mean" deltas in the captions will shift.
- **The crop label is the dominant class.** 2025 is 90.4 % soybeans: accurate as a
  label, not a promise about the whole field.
- **Not a yield model.** No panel assigns cause; a heat spike next to an NDVI drop is
  two observations on one axis, not an explanation.

## Dependencies

`pandas`, `numpy`, `matplotlib`, `rasterio` from the runtime virtualenv. No map tiles,
no network calls at render time. The runtime entrypoint is a thin wrapper; the reusable
logic lives in `src/`.
