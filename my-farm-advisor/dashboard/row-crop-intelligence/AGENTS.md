# Local Instructions

## Purpose

This folder owns the reusable **Row Crop Intelligence Dashboard** subskill: the
compact bundle builder (`src/build_bundle.py`), score definitions
(`src/metrics.py`, `src/config.py`), Streamlit + Plotly app (`src/app.py`), and
CLI (`src/cli.py`). It reads approved runtime artifacts and writes only the
dashboard bundle under the runtime tree.

## Safe edit scope

Edits stay in this folder and its `src/`, plus the thin runtime wrapper:

- `data-pipeline/src/scripts/dashboard/run_row_crop_dashboard.py` (keep it thin)
- `data-pipeline/src/scripts/tests/smoke_row_crop_dashboard.py` (contract test)

Do not change sibling skills or root policy from a subskill task unless
explicitly asked.

## Non-negotiable invariants

1. **Crop identity comes from the MNC/CDL table.** Never use `field.json` or
   boundary crop hints as crop evidence; conflicts are flagged, not hidden.
2. **All fields are evaluated.** The bundle must record core and excluded fields
   with explicit reasons.
3. **Core rule stays single-sourced.** Managed crop share ≥ 50% in the latest
   year, soil summary available, and latest-year NDVI composite available.
4. **Weather duplication is respected.** When all fields share one daily series,
   weather is farm-level context, not a field differentiator.
5. **Sentinel-2 only for NDVI time series.** Never mix Landsat NDVI because of
   the documented runtime offset.
6. **Scores stay transparent.** Every weight and threshold lives in
   `src/config.py` / `src/metrics.py` and is mirrored into `manifest.json`.
7. **Partial campaigns are flagged.** A campaign without the full Oct 1–Apr 30
   window must have `complete = false` and be excluded from campaign GDD curves.
8. **No raw runtime assets are committed.** Bundle outputs stay under the
   runtime tree.
9. **Soil imagery is labelled by its real survey.** The dashboard's INTA soil
   figures come from `ssurgo_full.csv`/INTA soil map units and must be titled
   INTA Entre Ríos 1:100k, not SSURGO; legacy runtime filenames are schema
   names only.
10. **Maps use a satellite default with explicit selection.** All map tabs use
   the shared basemap helper (Esri World Imagery default), draw field
   boundaries, highlight the selected field, and zoom to its geometry bounds
   unless the user chooses whole-farm extent.
11. **Overview is field-centric and safe.** The Overview hero, snapshot cards,
   mini map, and NDVI preview always follow the sidebar `Field detail`
   selection (even when the crop filter hides that field), while farm-wide
   charts follow the filter. Card HTML escapes all dynamic values and the
   mini map always frames the selected field. Package releases increment
   `PACKAGE_VERSION` (`v3`, `v4`, …) with the versioned portable ZIP.
12. **One decision stays clear at the top.** The dashboard banner must state
   the single field-prioritization decision, use `evidence year → next-season
   decision horizon` wording, and show a dynamic current-view priority call
   derived from the bundle ranking. Never label the planning horizon (for
   example 2026) as observed data; the evidence is the selected crop year and
   the runtime data ends at `latest_year`.

## Local validation

From the repository root:

```bash
export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/tests/smoke_row_crop_dashboard.py
./scripts/validate.sh
```

Build manually with `--build-only` and launch the app through the wrapper in
`README.md`. Never write generated bundles under this skill tree.

## UI / figure review

After changing `src/app.py` or the bundle visuals, launch the app (or use
`streamlit.testing.v1.AppTest`) for at least the default year and one older
year, check every tab for empty panels, broken maps, or misleading labels, and
verify the numbers match `field_summary.csv` / `weather_campaign.csv`. Do not
commit unreviewed visual changes.

## Local-delta-only reminder

Root asset, vendor, and validation policy is not duplicated here; see
[`../../../AGENTS.md`](../../../AGENTS.md) and
[`../../../ASSET_POLICY.md`](../../../ASSET_POLICY.md).
