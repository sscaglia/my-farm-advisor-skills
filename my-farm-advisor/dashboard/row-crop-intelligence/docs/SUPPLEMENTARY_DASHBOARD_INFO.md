# Supplementary Dashboard Information

**Project:** Row Crop Intelligence Data Dashboard  
**Skill:** `my-farm-advisor/dashboard/row-crop-intelligence/`  
**Reference farm:** `ar-grower` / `ar-farm`, Entre Ríos, Argentina  
**Stack:** Python, Streamlit, Plotly, GeoPandas, Rasterio  
**Status:** Locally runnable v3 (`skill_version 0.3.0`, `package_version v3`), verified against the runtime tree

---

## 1. Project Overview

### 1.1 Purpose

The Row Crop Intelligence Data Dashboard is a reusable grower-level analytics
application for integrating four farm signals into one decision surface:

1. **Crop condition and vigor** from multi-year NDVI composites and Sentinel-2
   scene time series.
2. **Crop rotation and management context** from INTA Mapa Nacional de Cultivos
   (MNC) crop composition, rotation history, and crop-label conflict checks.
3. **Weather and climate context** from NASA POWER rainfall, temperature, heat
   stress, dry spells, and cumulative growing degree days.
4. **Soil health and sustainability indicators** from the INTA Entre Ríos
   1:100,000 soil survey, with a SoilGrids 250 m cross-check.

The dashboard is built as a reusable skill rather than a one-off notebook. It
evaluates **all fields for a grower**, applies a transparent core-field rule,
reports exactly why any field is excluded, and writes a compact bundle that the
app can reload without touching raw rasters.

### 1.2 Decision supported and narrative

**One decision this dashboard supports:** *Which core field should the grower
inspect or prioritize first for the next season — and what is driving that
priority?*

The default view uses the latest available crop year (2025) as the **evidence
year** and the following season (2026) as the **decision horizon**. Changing
the sidebar crop year updates both labels dynamically. The dashboard never
claims to observe the decision season; it is a planning horizon based on the
selected evidence year.

The analytical narrative is **integrated field intelligence — field inspection
prioritization**. No single indicator is treated as a verdict:

- NDVI shows greenness, not yield.
- Soil scores rank relative soil constraints, not fertilizer prescriptions.
- Weather is a farm-level climate context when all fields share one weather
  series.
- Rotation management reflects crop mix and rotation confidence.
- The composite field intelligence score is a **screening index** that helps a
  grower decide which fields to inspect first and why.

The top decision banner states the question, evidence year, decision horizon,
scoring logic, and a dynamic current-view priority call (lowest-ranked field to
inspect first, its weakest component, and the highest-ranked field).

### 1.3 Key design decisions

| Decision | Choice | Rationale |
| --- | --- | --- |
| Grower/farm | `ar-grower` / `ar-farm` | Selected Argentina farm in the assignment runtime |
| Core fields | `ar-r1`, `ar-r2`, `ar-r3`, `ar-o5`, `ar-o7` | Pass the generic three-part eligibility rule |
| Excluded fields | `ar-o1`, `ar-o2`, `ar-o3`, `ar-o4`, `ar-o6` | Non-agricultural in 2025 or missing INTA soil summary |
| Crop evidence | INTA MNC composition table | More reliable than stale `field.json` crop hints |
| NDVI source | Sentinel-2 yearly composites + Sentinel-2 scenes | Avoids documented Landsat NDVI offset |
| Weather | NASA POWER farm-level series | Complete 2021–2025 daily record |
| Soil | INTA primary + SoilGrids cross-check | Local survey primary; independent coarser audit |
| Delivery | Local Streamlit app | Required locally runnable solution, no hosted deployment |
| Decision framing | One decision at top of dashboard (`evidence year → next-season horizon`) | Keeps the dashboard focused on field inspection prioritization instead of a generic tab collection |
| Package versioning | `row-crop-intelligence-portable_v3.zip` | Increment `_v3`, `_v4`, … per improvement cycle; stable skill source path, version recorded in `manifest.json` |

`ar-o7` is retained with an explicit caveat: it passes the core rule with 55.6%
managed crop in 2025, but earlier years are predominantly non-agricultural, so
its NDVI includes non-crop vegetation and its rotation confidence is low.

### 1.4 Assignment requirement mapping

| Requirement | Implementation |
| --- | --- |
| ≥ 2 exploratory charts | Ranking bar chart, vigor-vs-soil scatter, NDVI multi-year lines, crop composition bars, soil component bars, cross-check bars, weather charts |
| ≥ 1 geospatial map | Satellite-basemap field choropleth with boundaries and selected-field highlight, soil map-unit map, NDVI preview rasters and corn zone map |
| ≥ 1 weather/climate chart | Annual rainfall bars, monthly rainfall + temperature dual-axis chart, cumulative GDD campaign lines |
| ≥ 1 soil health/sustainability metric | Weighted soil health score with OM, pH, AWC, CEC, drainage/erosion conservation components |
| KPIs and narrative | Top one-decision banner with dynamic current-view priority call, styled header KPI cards, selected-field overview snapshot, auto-generated interpretation, tab explanations, caveats expander |
| Reusable skill at grower level | Skill CLI accepts any `--grower` / `--farm`, evaluates every field, builds a self-describing bundle |
| README and documentation | Skill README, GUIDE, PROVENANCE, AGENTS, and this supplementary document |

---

## 2. Dataset Description

### 2.1 Runtime location

All inputs come from the approved runtime tree:

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/ar-grower/farms/ar-farm/
```

Generated dashboard artifacts are written outside the repository under:

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/ar-grower/farms/ar-farm/derived/dashboards/row-crop-intelligence/
```

### 2.2 Farm and field coverage

- **Farm:** 10 fields, 3,147.8 ac total.
- **Core analytic fields:** 5 fields, 1,363.2 ac.
- **Excluded from core analytics:** 5 fields, still audited in the coverage
  expander and optionally drawn as grey context on the map.

| Field | Area (ac) | 2025 MNC dominant class | Managed crop share 2025 | Soil summary | Status |
| --- | ---: | --- | ---: | --- | --- |
| `ar-r1` | 358.4 | Corn | 91.6% | La Monona | Core |
| `ar-r2` | 157.1 | Corn | 88.4% | La Monona | Core |
| `ar-r3` | 151.6 | Soybeans | 97.9% | La Monona | Core |
| `ar-o5` | 351.2 | Soybeans | 96.6% | La Laura | Core |
| `ar-o7` | 344.8 | Soybeans | 55.6% | La Monona | Core with caveat |
| `ar-o1` | 362.9 | Non-agricultural | 8.1% | Not available | Excluded |
| `ar-o2` | 362.6 | Non-agricultural | 0.2% | Available | Excluded |
| `ar-o3` | 359.8 | Non-agricultural | 1.1% | Available | Excluded |
| `ar-o4` | 353.6 | Soybeans | 75.2% | Missing | Excluded |
| `ar-o6` | 345.7 | Soybeans | 90.4% | Missing | Excluded |

### 2.3 Data sources

| Dataset | Source | Years / coverage | Use in dashboard |
| --- | --- | --- | --- |
| Field boundaries and metadata | Runtime boundary GeoJSON and `field.json` | 10 fields | Map layers, field ordering, area, label check |
| Crop composition | INTA Mapa Nacional de Cultivos (MNC), summer composition (`crop_source=mnc`) | 2021–2025, all fields | Dominant crop, crop mix, managed crop share, core eligibility |
| Crop rotation | Runtime rotation table derived from MNC | 5-year sequence | Rotation sequence, diversity, confidence, outlook |
| Yearly NDVI composites | Sentinel-2 yearly composites, one raster per field-year | 2021–2025, 25 core field-years | NDVI mean, percentiles, variability, preview maps |
| NDVI scene time series | Sentinel-2 `*_ndvi.tif` scenes | 2021-03-09 to 2025-11-18, 214 core scenes | Selected field-year greenness curve |
| Weather | NASA POWER daily series | 2021-01-01 to 2025-12-31, 5 complete calendar years | Rainfall, temperature, GDD, heat days, dry spells |
| Soil survey | INTA Entre Ríos `inta_entre_rios_100k` 1:100,000 | One summary row per covered field | Soil health score, soil map units, and field soil figures |
| Soil imagery | INTA soil table rendered to figures (component map, horizon detail, texture triangle, profile summary) | 5 core fields | Soil & sustainability field imagery panel |
| Soil cross-check | SoilGrids 250 m field stats | Weighted 0–30 cm mean for core fields | Independent audit, not used in scoring |
| Corn NDVI zones | Runtime corn peak-window zone layer | Available corn years per field | Optional corn zone map |

### 2.4 Data caveats

1. **Weather is not a field differentiator on this farm.** All 10 fields share
   one identical NASA POWER daily series (maximum difference across fields = 0).
   Weather is shown as farm-level seasonal context.
2. **The 2020/21 campaign is partial.** Weather starts 2021-01-01, so the
   Oct 1–Apr 30 campaign is missing Oct–Dec 2020. Complete campaigns are
   2021/22, 2022/23, 2023/24, and 2024/25.
3. **Crop label conflict.** `field.json` says `ar-r3` is Wheat, while MNC 2025
   says Soybeans (97.7%). The dashboard uses MNC and displays a warning.
4. **Partial crop history on `ar-o7`.** Only 2025 is majority soybean (55.6%
   managed crop); 2021–2024 are predominantly non-agricultural. NDVI and
   rotation scores must be read with that context.
5. **INTA soil is coarse.** It is a 1:100,000 survey with horizon-averaged
   attributes. All core fields share the same drainage and erosion categories,
   so conservation is constant in the soil score.
6. **Soil figures are INTA, not SSURGO.** The runtime's `ssurgo_*` filenames
   and some metadata are US-schema-compatible legacy names. The actual soil
   polygons and tables carry `soil_source = inta_entre_rios_100k`; the
   dashboard regenerates/copies the soil figures with an INTA Entre Ríos
   1:100k label.
7. **SoilGrids differs from INTA.** SoilGrids 0–30 cm pH is 6.38–6.68 while INTA
   field pH is 7.34–8.00; SoilGrids CEC is 24.5–28.3 vs INTA 32.0–36.0 and clay
   is 30.2–34.7% vs INTA 34.7–41.2%. The difference is expected from scale,
   depth weighting, and horizon averaging; SoilGrids is shown for audit only.
8. **No yield or economic data.** The runtime has no yield, cost, or profit
   tables, so the dashboard makes no yield or financial claims.
9. **Terrain is not scored.** Runtime terrain hydrology conditioning is
   disabled; terrain is not used in the composite score.
10. **NDVI yearly composites are not a yield model.** They mix crop types and
    phenology across fields in a given year, and composite statistics depend on
    the available cloud-free observations.

---

## 3. Dashboard Explanation

### 3.1 Run commands

Install dependencies once in the runtime virtualenv:

```bash
~/my-farm-advisor-runtime/data-pipeline/.venv/bin/pip install streamlit plotly
```

Launch from the repository root:

```bash
export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/dashboard/run_row_crop_dashboard.py \
  --grower ar-grower --farm ar-farm
```

Streamlit opens at `http://localhost:8501`. Use `--build-only` to rebuild the
compact bundle without launching the app, or `--port` / `--address` to change
the server binding.

### 3.2 Controls

- **Sidebar crop year selector:** 2021–2025. Changes KPIs, selected-year
  ranking, weather campaign row, detail panels, and the decision banner's
  evidence year and next-season decision horizon.
- **Sidebar crop multiselect:** filters core fields by selected-year dominant
  crop. If the selected field is filtered out, the dashboard says so while
  keeping its highlighted boundary and map extent.
- **Sidebar field detail selector:** selects the core field used in field-level
  charts, NDVI preview, time series, and Field Explorer detail. It also
  highlights the selected field on every map, updates the Overview hero,
  snapshot cards, mini map, and NDVI preview, and (by default) zooms detail
  maps to fit that field's actual boundary.
- **Sidebar map basemap radio:** `Satellite` (default, Esri World Imagery) or
  `Streets` (OpenStreetMap).
- **Sidebar zoom checkbox:** `Zoom maps to selected field` (default on);
  uncheck to fit the whole visible core-field footprint instead.
- **Farm map controls:** choose the colour metric and optionally show the five
  excluded fields as grey context (with white outlines for core fields, grey
  outlines for context, and a magenta highlight for the selected field).
- **Soil map control:** choose which INTA soil property colours map units.

### 3.3 Top decision banner

Before the KPI grid, a prominent decision card answers the framing question:

- **Narrative:** integrated field intelligence — field inspection
  prioritization.
- **Decision question:** which core field should the grower inspect or
  prioritize first for the decision season (`selected year + 1`), and what is
  driving that priority?
- **Evidence / horizon pills:** evidence year is the selected crop year
  (latest available: 2025); decision horizon is the following season (2026 at
  the default selection).
- **How to use it:** 50% crop vigor (Sentinel-2 NDVI) + 30% soil health (INTA)
  + 20% management/rotation; weather is farm-level context.
- **Current-view call (dynamic):** lowest-ranked field to inspect first with
  score and weakest component, plus highest-ranked field; handles filtered and
  single-field views.
- **Guardrail:** screening/prioritization aid, not a yield prediction,
  economic forecast, or prescription.

The banner reads its decision wording and horizon offset from
`manifest.json["decision"]` and escapes all dynamic values.

### 3.4 Header KPIs

Six styled KPI cards summarise the current view (colour-accented, responsive
grid, value/delta/footnote hierarchy):

1. **Fields in view:** count of core fields passing the crop filter and total
   selected area.
2. **Average NDVI (selected year):** mean composite NDVI with change vs prior
   year.
3. **Average soil health:** mean weighted soil score, labelled as an
   INTA Entre Ríos 1:100,000 relative score.
4. **Average intelligence:** mean composite field intelligence score.
5. **Season rainfall:** Oct 1–Apr 30 campaign rainfall with comparison to the
   complete-campaign mean; partial campaign flagged.
6. **Season heat days ≥ 32 °C:** with cumulative GDD₁₀ and longest dry spell
   for the campaign.

### 3.5 Tab 1 — Overview

The default tab is a selected-field quick-glance summary followed by the
farm-wide comparison:

- **Selected-field hero card:** field ID, crop, area, key scores, flags
  (crop-label conflict, partial crop history, outside-filter notice), and
  rank. It follows the sidebar `Field detail` selector even if the crop filter
  hides that field.
- **Selected-field snapshot cards:** four compact cards summarising NDVI/crop
  vigor (mean, p95, CV, vigor score, year-over-year change), soil health (OM,
  pH, AWC, CEC, dominant soil), crop/rotation (managed share, dominant share,
  rotation confidence, predicted next crop), and farm-level weather (rain,
  GDD₁₀, heat days, dry spell).
- **Selected-field visuals:** a satellite-default mini map always framed to
  the selected field boundary (nearby core outlines for context, magenta
  highlight) and the selected field-year NDVI composite preview image.
- **Field intelligence ranking bar chart:** fields sorted by composite score,
  coloured by crop, with hover details for area, managed share, NDVI, vigor,
  soil, and management scores.
- **Crop vigor vs soil health scatter:** bubble size is field area, colour is
  crop, labels are field IDs.
- **Auto-generated interpretation bullets:** lead field, lowest field, highest
  and lowest NDVI, strongest and weakest soil, partial-crop caveat, and campaign
  context.
- **How the scores are calculated expander:** weights and rules in plain
  language.

### 3.6 Tab 2 — Farm map

- **Interactive choropleth map** of core fields coloured by overall intelligence,
  crop vigor, NDVI mean, NDVI p95, soil health, or management score.
- **Satellite basemap by default** (Esri World Imagery raster tiles, no API
  key), with a sidebar switch to OpenStreetMap streets. The browser fetches
  tiles; vectors still render offline.
- **Field boundaries and selection:** white outlines mark visible core fields;
  the field selected in the sidebar gets a dark casing, magenta (`#ff2d95`)
  outline, and label. The map center and zoom are computed from that field's
  GeoJSON bounds by default, or fit the visible core footprint when the zoom
  checkbox is off.
- Hover details show crop, area, managed share, NDVI metrics, and all scores.
- Optional **grey context layer** shows excluded fields with their exclusion
  reasons and grey outlines.
- A sortable comparison table below the map gives exact values.

### 3.7 Tab 3 — Crop health & rotation

- **Mean NDVI by field and year** multi-year line chart.
- **Selected field-year Sentinel-2 NDVI time series** over the campaign window
  (prior Oct 1 or Jan 1 to Jun 30), showing scene mean NDVI, cloud cover, and
  valid pixel fraction.
- **Selected field-year NDVI yearly composite preview** rendered as a PNG from
  the composite raster with fixed 0–0.9 colour scale and boundary outline.
- **Crop composition by field and year** faceted horizontal stacked bars using
  the MNC summer class share (Corn, Soybeans, Other, Non-agricultural).
- **Corn peak-window NDVI zones** expander with a zone map when a corn year is
  available for the selected field.

### 3.8 Tab 4 — Weather & climate

- Farm-level weather banner explaining that all fields share one weather
  series.
- **Campaign metric cards:** styled cards for rainfall, GDD₁₀, heat days ≥ 32 °C
  (with ≥ 35 °C note), and longest dry spell.
- **Calendar-year rainfall bar chart** with five-year mean line.
- **Monthly rainfall and temperature** chart comparing selected year with the
  2021–2025 monthly normal (dual axes).
- **Cumulative GDD₁₀ by complete campaign** line chart on a common Oct–Apr
  axis; 2020/21 is omitted from the curve and flagged in text.
- Expandable annual weather table.

### 3.9 Tab 5 — Soil & sustainability

- **INTA soil properties panel:** organic matter, pH, available water capacity,
  and CEC by core field.
- **Soil health score components** grouped bar chart showing weighted
  components and total score.
- **INTA soil map units** choropleth map coloured by selected soil property,
  on the same satellite-default basemap with boundaries and selected-field
  highlight/zoom.
- **INTA soil imagery** for the selected field, rendered from the INTA soil
  table and displayed in a four-panel section: predominant component map over
  Esri satellite imagery, topsoil texture triangle, soil profile summary, and
  component × horizon detail with depth profiles. Figures are labelled INTA
  Entre Ríos 1:100k; legacy `*ssurgo*` runtime names are schema names only.
- **Soil health formula & limitations** expander and soil summary table.
- **SoilGrids 250 m cross-check** grouped bar chart and table comparing INTA vs
  SoilGrids for pH, clay, sand, and CEC.

### 3.10 Tab 6 — Field explorer

- Styled per-field metric cards: area, selected-year crop and managed share,
  intelligence score, soil health.
- Crop-label conflict warning where applicable (`ar-r3`).
- Partial-crop warning where managed share is below 60% (`ar-o7`).
- NDVI history chart, soil text summary, rotation summary.
- Core field comparison table.
- **Data coverage expander** listing all 10 evaluated fields, eligibility
  flags, exclusion reasons, and the explicit core rule.
- **Provenance, inputs and caveats** expander.

### 3.11 Scoring formulas

**Soil health (0–100):**

```text
0.25 × OM score
+ 0.20 × pH score
+ 0.20 × AWC score
+ 0.15 × CEC score
+ 0.20 × conservation score
```

OM, AWC, and CEC are min-max normalized across core fields. pH is scored
against an absolute optimum of 6.8, falling linearly to 0 at pH 4.8 or 8.8.
Conservation is the mean of categorical drainage and erosion scores. A constant
input returns neutral 50 for min-max components.

**Crop vigor (0–100, per year):**

```text
0.60 × minmax(NDVI mean)
+ 0.25 × minmax(NDVI p95)
+ 0.15 × minmax(−NDVI CV)
```

**Management (0–100):**

```text
0.50 × managed crop share (%)
+ 0.30 × crop diversity score (diversity 1 → 0, diversity ≥ 3 → 100)
+ 0.20 × rotation confidence score (high 100, medium 70, low 40)
```

**Field intelligence (0–100):**

```text
0.50 × vigor score
+ 0.30 × soil health score
+ 0.20 × management score
```

---

## 4. Analytical Interpretation (2025 reference year)

### 4.1 Field intelligence ranking, 2025

| Rank | Field | Crop (MNC 2025) | Vigor | Soil | Management | Intelligence | Key reading |
| ---: | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `ar-o7` | Soybeans 55.6% | 91.0 | 45.6 | 50.8 | **69.3** | Highest NDVI (0.498) and p95 (0.621), but only 55.6% managed crop; non-crop vegetation inflates greenness and soil pH 8.00 is a constraint |
| 2 | `ar-r2` | Corn 86.9% | 57.0 | 58.7 | 73.2 | **60.8** | Strong soil CEC (36.0) and AWC (1.67 in), low NDVI CV (0.090); lowest OM (1.57%) |
| 3 | `ar-r1` | Corn 83.7% | 55.3 | 47.7 | 74.8 | **56.9** | Similar NDVI to `ar-r2` (0.439), but lower soil score from low OM and CEC relative to peers |
| 4 | `ar-o5` | Soybeans 96.6% | 24.2 | 58.8 | 77.3 | **45.2** | Highest soil score (OM 3.46%, good CEC) but lowest AWC (1.20 in) and high NDVI variability (CV 0.194) in 2025 |
| 5 | `ar-r3` | Soybeans 97.7% | 15.0 | 58.5 | 84.0 | **41.8** | Best management/rotation confidence (high, Soy–Corn–Soy–Corn–Soy) and good soil, but lowest 2025 composite NDVI (0.365) |

The ranking is **relative within the core fields for 2025**, not an absolute
yield ranking. `ar-o7` is a clear example: its composite score is highest
because its NDVI is highest, but the dashboard explicitly warns that 44.4% of
the field is non-agricultural/other in 2025, its 2021–2024 history is mostly
non-agricultural, and its pH is 8.00 (pH score 40.0). A grower should read
`ar-o7` as "inspect and verify" rather than "best producing field".

### 4.2 Striped crop/management pattern

`ar-r2` and `ar-r1` are both corn in 2025 with almost identical NDVI means
(0.438 and 0.439), but `ar-r2` ranks above `ar-r1` because its soil health is
11 points higher. The difference is driven mainly by CEC (36.03 vs 32.02, CEC
score 100 vs 0) with a small AWC edge, which outweighs `ar-r1`'s slightly
better pH (7.34 vs 7.73; pH score 72.9 vs 53.3) and organic matter (1.59% vs
1.57%). Both have low organic matter (~1.6%), so organic-matter improvement is
a shared constraint.

`ar-o5` shows a different trade-off: it has the strongest organic matter
(3.46%, OM score 100) and highest soil score (58.8), but the lowest available
water capacity (1.20 in) and the most variable 2025 NDVI (CV 0.194), giving it
low vigor (24.2, second lowest among the three soybean fields). It is a
plausible candidate for moisture/stability investigation before drawing yield
conclusions.

`ar-r3` has the most consistent rotation (high confidence) and strong soil, but
the lowest NDVI composite in 2025 (0.365) and also low in 2023 (0.279) and 2024
(0.341). The dashboard flags the Wheat/Soybeans label conflict from `field.json`
and uses MNC Soybeans. The low composite NDVI should be examined on the ground
or with higher-frequency imagery; it is not evidence of low yield on its own.

### 4.3 Year-over-year changes

- **2024:** `ar-r2` (75.4) and `ar-r1` (74.3) led, followed by `ar-o7` (58.2),
  `ar-o5` (55.3), and `ar-r3` (41.8). The two corn/soybean fields `ar-r1` and
  `ar-r2` had strong 2024 NDVI (~0.475) after a weak 2023 (~0.36).
- **2023:** `ar-o7` led (68.6) while `ar-r3` was lowest (39.9). The 2022/23
  campaign was the driest complete campaign in the record at 226.0 mm.
- **2025:** The ranking shifts to `ar-o7` first, then `ar-r2`, `ar-r1`,
  `ar-o5`, `ar-r3`, with the two corn fields still in the top three.

Because the vigor score is min-max normalized across core fields each year, the
absolute score level is not comparable across years as a fixed benchmark; use
the rank and underlying NDVI/soil values.

### 4.4 Weather and climate context

Calendar-year rainfall varies from 733.2 mm (2023) to 1,190.3 mm (2022); the
2025 calendar year recorded 1,100.5 mm. The growing-season campaign view is more
decision-relevant:

| Campaign | Complete? | Rain (mm) | GDD₁₀ | Heat days ≥ 32 °C | Heat days ≥ 35 °C | Longest dry spell (days) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 2020/21 | No (Jan–Apr only) | 366.8 | 1,619.5 | 52 | 24 | 12 |
| 2021/22 | Yes | 969.2 | 2,527.1 | 70 | 36 | 13 |
| 2022/23 | Yes | 226.0 | 3,060.0 | 111 | 85 | 19 |
| 2023/24 | Yes | 1,141.2 | 2,659.3 | 73 | 23 | 23 |
| 2024/25 | Yes | 675.9 | 2,744.3 | 84 | 37 | 24 |

The 2022/23 campaign was an extreme drought-and-heat season: 226.0 mm rainfall,
111 days ≥ 32 °C, and 85 days ≥ 35 °C. The 2024/25 campaign was wetter than
2022/23 but still 77 mm below the mean of the four complete campaigns
(~753 mm), with a 24-day dry spell and 84 heat days. Because all fields share
the same series, these numbers explain the seasonal backdrop for every field,
not differences between fields.

### 4.5 Soil health and sustainability takeaways

- **Soil scores:** `ar-o5` 58.8, `ar-r2` 58.7, `ar-r3` 58.5, `ar-r1` 47.7,
  `ar-o7` 45.6. All five core fields are mapped as moderately well drained with
  moderate erosion risk, so the conservation component is constant at 65 and
  the ranking is driven by organic matter, pH, AWC, and CEC.
- **Organic matter:** `ar-o5` is far ahead at 3.46%; `ar-r1` and `ar-r2` are
  lowest around 1.57–1.59%. Building organic matter is the clearest shared soil
  sustainability priority for the two corn fields.
- **pH:** all INTA values are alkaline (7.34–8.00). `ar-r1` (7.34) is closest to
  the 6.8 optimum and scores 72.9; `ar-o7` (8.00) scores 40.0. SoilGrids gives
  lower pH (6.38–6.68) and should be treated as a coarse cross-check, not a
  replacement for the INTA survey.
- **Available water capacity:** `ar-r1`/`ar-r2` have the highest AWC
  (1.67 in), while `ar-o5` is lowest (1.20 in), consistent with its higher
  NDVI variability.
- **Conservation:** the constant drainage/erosion classes mean the dashboard
  cannot differentiate fields on conservation today. Higher-resolution terrain
  or drainage data would be needed to make that component discriminative.

### 4.6 Practical field-prioritization summary

1. **Inspect first:** `ar-o7` (verify non-crop areas and high NDVI meaning;
   address pH 8.00) and `ar-r3` (investigate low multi-year NDVI despite good
   soil and rotation; resolve the Wheat/Soybeans label conflict).
2. **Protect and monitor:** `ar-r2` and `ar-r1` are strong 2024–2025 performers
   with low organic matter; focus on soil organic matter and pH management.
3. **Investigate stability:** `ar-o5` has strong organic matter but low AWC and
   variable NDVI; check moisture-holding constraints and in-season imagery.
4. **Use weather as context:** the 2022/23 drought and 2024/25 heat/dry spell
   are farm-wide context; compare field response, not field weather.

---

## 5. AI Usage Documentation

### 5.1 How AI was used

This project was built with the assistance of an AI coding agent (OpenCode)
inside the repository environment. AI assistance covered:

- Reading and extracting requirements from the assignment brief PDF.
- Inspecting the runtime data tree to discover available field, crop, weather,
  soil, and satellite artifacts.
- Drafting the reusable skill structure (configuration, metric formulas, bundle
  builder, Streamlit/Plotly app, CLI, and runtime wrapper).
- Writing documentation, this supplementary write-up, and smoke tests.
- Running build, app smoke tests, and repository validation checks.
- Implementing the requested map UX (satellite default, basemap switch,
  visible field boundaries, selected-field highlight and zoom-to-field) and
  confirming/generating the INTA soil figures for all five core fields after
  the user's review of reference soil images.
- Implementing the v2 polish cycle: selected-field Overview hero, snapshot
  cards, mini map and NDVI preview; styled KPI/snapshot cards; and versioned
  portable packaging (`_v2`, `SKILL_VERSION 0.2.0`, `PACKAGE_VERSION v2`).
- Implementing the v3 decision-first cycle: top-of-dashboard decision banner
  (evidence year → next-season decision horizon), dynamic current-view
  priority call, decision metadata in `manifest.json`, README runtime dataset
  locations, updated documentation/tests, and `PACKAGE_VERSION v3`.

### 5.2 Human decisions and oversight

The following decisions were made or confirmed by the user:

- Target grower/farm: `ar-grower` / `ar-farm`, Entre Ríos, Argentina.
- Core analytical fields: the five fields `ar-r1`, `ar-r2`, `ar-r3`, `ar-o5`,
  `ar-o7`; keep `ar-o7` with a caveat.
- Exclude the other five fields from main analytics but show a coverage note.
- Narrative: integrated field intelligence.
- Single decision (v3): which core field should the grower inspect or
  prioritize first for the next season — and what is driving that priority?
  Evidence year = selected crop year (latest 2025); decision horizon = 2026
  by default; dynamic current-view call added to the top banner.
- Stack: Streamlit + Plotly, locally runnable, no hosted deployment.
- Soil: INTA primary with SoilGrids 250 m cross-check.
- Map display: satellite basemap by default with optional street view,
  clearly drawn field boundaries, selected-field highlight, and zoom to the
  selected field when the sidebar selection changes.
- Soil imagery: confirm the available Argentine soil figures are INTA (not
  USDA SSURGO) and add them for the five core fields.
- v2 polish: increment the portable package suffix per improvement cycle
  (`row-crop-intelligence-portable_v2.zip`); enrich the default Overview with
  a selected-field mini map, NDVI preview, and domain snapshot cards; and
  restyle the header/selected-field/weather/field cards with colour-accented
  card design.
- v3 decision focus: put one clear decision question at the top of the
  dashboard, distinguish the latest evidence year (2025) from the 2026
  planning horizon, include the dynamic current-view priority call, and
  version the portable package as `v3` (`SKILL_VERSION 0.3.0`).

### 5.3 Data and code integrity

- No data values, field boundaries, NDVI statistics, weather records, or soil
  values were generated or fabricated by the AI. All dashboard numbers are
  computed from the runtime data tree at build time and stored in the bundle
  CSV/JSON/GeoJSON artifacts.
- Score formulas and weights are explicit in
  `my-farm-advisor/dashboard/row-crop-intelligence/src/config.py` and
  `metrics.py`, and are copied into each bundle's `manifest.json`.
- The AI-generated code was verified by building the bundle for `ar-grower` /
  `ar-farm`, running the Streamlit app smoke test across tabs and years, and
  running the repository validation script.

### 5.4 Reproducibility commands

```bash
export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime

# Build only
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/dashboard/run_row_crop_dashboard.py \
  --grower ar-grower --farm ar-farm --build-only

# Launch dashboard
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/dashboard/run_row_crop_dashboard.py \
  --grower ar-grower --farm ar-farm

# Smoke test and repo validation
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/tests/smoke_row_crop_dashboard.py
./scripts/validate.sh
```

---

## 6. Limitations and Future Improvements

- Add yield and economic layers when available so field intelligence can be
  validated against outcomes.
- Use higher-frequency Sentinel-2 vegetation indices (e.g. NDVI/EVI time series
  by crop stage) instead of relying on yearly composites for ranking.
- Replace constant INTA drainage/erosion categories with higher-resolution
  terrain or hydrology data when available.
- Increase SoilGrids depth resolution or use a second independent soil source to
  reconcile the INTA vs SoilGrids pH/CEC differences.
- Add explicit per-crop baselines so corn and soybean NDVI are not compared on
  one raw scale.
- Add a downloadable PDF/HTML export of the current filtered view if a grower
  needs a shareable static brief.
