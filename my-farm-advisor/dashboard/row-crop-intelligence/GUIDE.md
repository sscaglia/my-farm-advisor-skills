# Method Contract and Guide

This guide defines the data inputs, field-selection rules, metric formulas, and
artifact contract behind the Row Crop Intelligence Dashboard. Every number the
app shows is produced by `src/metrics.py` and `src/build_bundle.py` from the
runtime tree; the app only reads the resulting compact bundle.

## 1. Inputs read from the runtime tree

Root:

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/
```

Farm:

```text
growers/<grower>/farms/<farm>/
```

| Input | Path under the farm | Used for |
| --- | --- | --- |
| Field metadata | `fields/<field>/field.json` | area, identity, human crop hint |
| Farm boundaries | `boundary/field_boundaries.geojson` | map layer, field ordering, centroids |
| Crop composition | `derived/tables/*_cdl_2021_2025_full_composition.csv` | crop mix by field-year (INTA MNC for AR) |
| Crop rotation | `derived/tables/*_crop_rotation.csv` | sequence, diversity, confidence, outlook |
| Soil summary | `derived/tables/*_ssurgo_summary.csv` | INTA/SSURGO properties and categories |
| Soil map units | `fields/<field>/soil/ssurgo_soil_types.geojson` | soil polygon map |
| Yearly NDVI composites | `fields/<field>/derived/features/ndvi_year_<year>_composite.tif` | composite NDVI statistics and previews |
| Sentinel-2 scenes | `fields/<field>/satellite/sentinel/manifest.json` + `*_ndvi.tif` | farm/field NDVI scene time series |
| Daily weather | `derived/tables/*_weather_2021_2025.csv` | rainfall, temperature, GDD, heat, dry spells |
| Corn NDVI zones | `derived/zones/*_field_zones.gpkg` (optional) | corn peak-window zone map |
| SoilGrids cross-check | `shared/soilgrids/tables/soilgrids_field_stats.parquet` (optional) | coarser independent soil audit |

## 2. All-field evaluation and core-field rule

Every field discovered under `fields/*/field.json` is listed in
`field_inventory.csv`. A field is **core** only if all three conditions hold:

1. **Managed crop share ≥ 50%** in the latest crop-composition year
   (`managed_crop_share_pct = 100 − non_agricultural_pct` from the INTA MNC
   summer composition).
2. **Soil survey summary row available** in the farm soil summary table.
3. **Latest-year NDVI composite available** (`ndvi_year_<latest>_composite.tif`).

The first failing condition is recorded as the exclusion reason. Excluded fields
stay visible in the coverage expander and can optionally be drawn as grey
context on the farm map.

For `ar-grower` / `ar-farm` (2025): core = `ar-r1`, `ar-r2`, `ar-r3`, `ar-o5`,
`ar-o7`; excluded = `ar-o1`, `ar-o2`, `ar-o3` (non-agricultural in 2025),
`ar-o4`, `ar-o6` (missing soil summary).

## 3. Crop identity rule

- Crop composition and dominant crop come from the MNC/CDL table, never from the
  boundary crop hint.
- If `field.json` carries a non-empty crop label that conflicts with the latest
  MNC dominant crop, `crop_label_conflict = True` is recorded in
  `field_inventory.csv` and warned in the Field Explorer tab.
- On `ar-farm`, `ar-r3` conflicts: `field.json` says Wheat; MNC 2025 says
  Soybeans (97.7%).

## 4. NDVI metrics and sensor rule

### Yearly composite statistics

For each core field-year composite raster, valid pixels are finite values in
`[-1, 1]`. The bundle computes mean, p10, p50, p90, p95, standard deviation, and
coefficient of variation (`std / mean`).

### Scene time series

Only **Sentinel-2** scene NDVI rasters are read. Each scene's field mean is the
mean of finite raster pixels; scenes with valid fraction below 0.30 are dropped.
Landsat NDVI is intentionally excluded because the runtime's Landsat NDVI has a
documented offset relative to its red/NIR bands.

### Crop vigor score (0–100, per year)

Components are min-max normalized across the core fields present in that year
(constant input gets neutral 50):

```text
vigor = 0.60 * minmax(ndvi_mean)
      + 0.25 * minmax(ndvi_p95)
      + 0.15 * minmax(-ndvi_cv)
```

- `ndvi_mean` — average greenness across the year composite.
- `ndvi_p95` — peak-greenness proxy, robust to a few extreme pixels.
- `-ndvi_cv` — within-field stability (lower CV is better).

## 5. Soil health score (0–100)

INTA/SSURGO summary inputs, combined with fixed weights:

```text
soil_health = 0.25 * om_score
            + 0.20 * ph_score
            + 0.20 * awc_score
            + 0.15 * cec_score
            + 0.20 * conservation_score
```

| Component | Definition |
| --- | --- |
| `om_score` | min-max normalized `avg_om_pct` across core fields |
| `ph_score` | absolute score: 100 at pH 6.8, linear to 0 at pH 4.8 or 8.8 |
| `awc_score` | min-max normalized `total_aws_inches` across core fields |
| `cec_score` | min-max normalized `avg_cec` across core fields |
| `conservation_score` | mean of drainage and erosion categorical scores |

Categorical map:

- Drainage: well drained 100, moderately well drained 70, somewhat poorly
  drained 40, poorly drained 10, excessively drained 70; unknown 50.
- Erosion: low 100, moderate 60, high 20; unknown 50.

On the reference AR farm, all core fields are mapped as moderately well drained
with moderate erosion risk, so conservation is constant (65) and the score
mainly reflects OM, pH, AWC, and CEC. INTA is the primary source; SoilGrids
250 m values (thickness-weighted 0–30 cm means) are shown as a cross-check only
and are never substituted into the score.

## 6. Management score (0–100)

```text
management = 0.50 * managed_crop_share_pct
           + 0.30 * diversity_score
           + 0.20 * rotation_confidence_score
```

- `diversity_score`: linear 0 at crop diversity 1 to 100 at diversity ≥ 3.
- Rotation confidence: high 100, medium 70, low 40, not_applicable 0.
- Managed crop share is the selected crop year's MNC composition; crop diversity
  and rotation confidence come from the field-level rotation summary table.

## 7. Field intelligence score (0–100)

```text
intelligence = 0.50 * vigor_score
             + 0.30 * soil_health_score
             + 0.20 * management_score
```

This is a relative screening score, not a yield prediction. Because min-max
components are normalized across core fields within each year, a field's score
is meaningful against the other core fields in that year, not as an absolute
agronomic rating.

## 8. Weather and climate definitions

Weather is read from the farm daily table. If all fields share one identical
series (true for the AR farm), `manifest.json` records
`weather.uniform_across_fields = true`; the dashboard labels weather as
farm-level context rather than a field differentiator.

| Metric | Definition |
| --- | --- |
| GDD₁₀ | `sum(max(T2M − 10, 0))`, daily mean `T2M`, same as `eda-field-comparison` |
| Heat day | `T2M_MAX ≥ 32 °C`; stress day `T2M_MAX ≥ 35 °C` |
| Dry day | `PRECTOTCORR < 1 mm`; dry spell = longest consecutive run |
| Wet day | `PRECTOTCORR ≥ 1 mm` |
| Campaign | Oct 1 (prior year) – Apr 30 (crop year) |
| Partial campaign | flagged `complete = false` when weather does not cover the full window; AR 2020/21 is partial because weather starts 2021-01-01 |

Only complete campaigns are plotted in the cumulative GDD campaign chart; the
partial year stays in the table with an explicit warning.

## 9. Artifact contract

Default output directory
`growers/<grower>/farms/<farm>/derived/dashboards/row-crop-intelligence/`:

| File | Contents |
| --- | --- |
| `manifest.json` | skill version, package version, decision narrative/question/horizon metadata, inputs/outputs, formulas, caveats, core/excluded fields, soil image map |
| `field_inventory.csv` | all fields with eligibility flags, exclusion reason, crop conflict |
| `field_year_metrics.csv` | per core field-year crop, NDVI, soil, management, vigor, intelligence |
| `field_summary.csv` | latest-year summary ranked by intelligence score |
| `crop_history_long.csv`, `crop_year.csv` | MNC crop composition by class and year |
| `rotation.csv` | rotation descriptors for all fields |
| `soil_summary.csv` | INTA soil values + component scores + total |
| `soilgrids_crosscheck.csv` | SoilGrids 0–30 cm values for core fields |
| `weather_daily.csv`, `weather_annual.csv`, `weather_monthly.csv` | farm weather aggregates |
| `weather_campaign.csv`, `weather_campaign_daily.csv` | crop-campaign summaries and daily curves |
| `ndvi_timeseries.csv` | Sentinel-2 scene means for core fields |
| `map_fields.geojson`, `soil_polygons.geojson`, `corn_zones.geojson` | map layers |
| `soil_images/<field>/component_map.png` | INTA predominant component map over Esri satellite imagery |
| `soil_images/<field>/horizon_detail.png` | INTA component × horizon table and depth profiles |
| `soil_images/<field>/texture_triangle.png` | INTA topsoil USDA texture triangle |
| `soil_images/<field>/soil_properties.png` | INTA soil profile summary card |
| `ndvi_maps/<field>_<year>.png` | per-field-year NDVI composite previews |

The app reads only this bundle. It never opens raw per-field rasters while
running. The soil figures are prepared from the primary soil table (INTA for
the reference farm) and are recorded in `manifest.json` under `soil_images`.
Legacy `*ssurgo*` filenames in the runtime refer to the US-compatible schema
only; on Argentine fields the underlying `soil_source` is
`inta_entre_rios_100k`, and the dashboard labels the figures with the INTA
survey name.

### Map display contract

- **Overview mini map:** always frames the sidebar `Field detail` selection
  with the same basemap helper and highlighted boundary; nearby core field
  outlines remain visible for context. This is intentionally independent of
  the whole-farm zoom option used by the detail map tabs.
- **Basemap:** satellite is the default using Esri World Imagery raster tiles
  (`map.style = "white-bg"` plus a raster layer, no API key), with a sidebar
  switch to OpenStreetMap street tiles. The browser fetches tiles; the app
  opens no network connection itself.
- **Boundaries and selection:** visible core field outlines are drawn as white
  line overlays; the field chosen in the sidebar `Field detail` selector is
  drawn with a dark casing plus a magenta (`#ff2d95`) outline and label, and
  is also highlighted on the soil map-unit and corn-zone maps. Excluded
  context fields, when enabled, use grey outlines.
- **Extent:** with `Zoom maps to selected field` checked (default), each map's
  center and zoom are computed from the selected field's actual GeoJSON
  bounds. Unchecking it fits the whole visible core footprint (or all core
  fields for soil/corn maps).

### Overview and styled-card contract

- The Overview tab opens on a selected-field hero card (crop, area, scores,
  flags, rank), a four-card selected-field snapshot (NDVI/vigor, soil health,
  crop/rotation, farm-level weather), a satellite-default mini map, and the
  latest NDVI composite preview. Farm-wide ranking/scatter charts below follow
  the sidebar crop/year filters; the selected-field summary still works when
  that field is filtered out.
- Header KPIs, weather campaign metrics, field-explorer cards, and snapshot
  cards use the shared escaped HTML/CSS card renderer (`render_kpi_grid`,
  `render_snapshot_grid`, `render_field_hero`) with per-domain accent colours.
  Values are unchanged; all numbers still come from the bundle tables.
- `PACKAGE_VERSION` in `src/config.py` is copied to `manifest.json` and shown
  in the sidebar; portable ZIP names use the same suffix (`_v3`, `_v4`, …).

### Decision-banner contract

- The top of the page always shows a decision card before the header KPIs:
  - **Narrative:** integrated field intelligence — field inspection
    prioritization.
  - **Question:** which core field should the grower inspect or prioritize
    first for the decision season (`selected_year + 1`), and what is driving
    that priority?
  - **Evidence/horizon labels:** evidence year is the selected crop year
    (latest available is `manifest.latest_year`); decision horizon is the
    following season. The data never claims to observe the decision season.
  - **Current-view call:** computed from `field_year_metrics.csv` for the
    active crop view. It names the lowest-ranked field to inspect first, its
    weakest score component (crop vigor, soil health, or management/rotation),
    and the highest-ranked field; single-field and filtered views are handled
    explicitly.
  - **Guardrail:** screening/prioritization aid, not a yield prediction,
    economic forecast, or prescription; weather is farm-level context.
- Decision metadata (`narrative`, `question_template`, `horizon_offset_years`,
  `guardrail`, `evidence_note`) is stored in `manifest.json` under `decision`
  and rendered with HTML escaping.
