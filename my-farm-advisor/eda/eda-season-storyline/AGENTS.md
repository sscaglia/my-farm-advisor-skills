# Local Instructions

## Purpose

This folder owns the code-backed **field-season storyline**: one aligned dashboard per
field-year (NDVI, rainfall, temperature, cumulative GDD) plus the event table, summary
row and manifest behind it. It produces static artifacts only. A code change here can
silently change a number that ends up on an image someone screenshots into a decision.

## Safe edit scope

Edits stay in this folder, its `src/`, and the two runtime entrypoints in
`data-pipeline/src/scripts/`:

- `eda/run_season_storyline.py` (thin wrapper — keep it thin)
- `tests/smoke_season_storyline.py` (the offline contract test)

Do not change sibling EDA guides, the parent `SKILL.md`, or root policy from a subskill
task unless explicitly asked.

## Read nearby docs first

`README.md` for the overview and limits, `GUIDE.md` for the method contract, and
`../../SKILL.md` / `../INDEX.md` only when routing context is needed. The parent AGENTS
file describes the runtime tree; this file records only what differs.

## Non-negotiable invariants

Changing any of these changes every number and every caption downstream.

1. **No metric is computed in the renderer.** `figures.py` receives finished frames and
   finished events. A number invented there cannot reach the CSV.
2. **Captions are generated from the event table.** `events.py` emits one event per
   plotted fact and composes the sentences from those events; a hand-written sentence
   would drift from the panel on the next data refresh.
3. **Thresholds live in one place.** `GDD_BASE_C`, `HEAT_THRESHOLD_C`,
   `FROST_THRESHOLD_C`, `WET_DAY_MM`, `HEAVY_RAIN_MM`, `MIN_DRY_SPELL_DAYS` are defined
   in `weather.py` and mirrored into `manifest.json`. Never re-type a threshold in a
   label, a caption, or this file.
4. **GDD uses daily mean `T2M`**, the same definition as `eda-field-comparison`. A
   second definition makes the two skills disagree.
5. **Crop class comes from a CDL table** whose `crop_source` is `cdl`. The MNC table is
   rejected by content, not by filename.
6. **Scene gaps are positional.** `scenes.iloc[1:].to_numpy() - scenes.iloc[:-1].to_numpy()`,
   never a label-aligned subtraction, which silently yields 0-day gaps.
7. **Out-of-season scenes are audited, not dropped.** They stay in the manifest under
   `ndvi_scenes_outside_season`; a scene inside the season that fails the valid-pixel
   test is recorded under `ndvi_scenes_dropped` with its reason.
8. **The climate mean is the mean of the years requested.** Do not "fix" it to a fixed
   five-year window: a runtime without those years must still render, and the manifest
   states which years were used.

## Local validation

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/tests/smoke_season_storyline.py
./scripts/validate.sh   # from the repo root
```

Render into a scratch directory (`/tmp/season-storyline`), never inside the skill tree.
Commit only reviewed fixtures under `examples/output/`.

## Figure review gate

Any change to `src/figures.py` re-triggers the five-point vision review in
[`CONTRIBUTING.md`](../../../CONTRIBUTING.md) for **every** year's dashboard, not just
the one that prompted the change. The dashboards are static plots, so the map-specific
points (field frame, halo clip, colourbar semantics) do not apply; the ones that do are:
no empty or half-covered panel without a caption saying why, and labels legible at
README size. Do not commit a regenerated dashboard unseen.

Review verdicts belong in the commit message, one line per regenerated figure family.

## Local-delta-only reminder

Root asset, vendor, and validation policy is not duplicated here; see
[`../../../AGENTS.md`](../../../AGENTS.md) and [`../../../ASSET_POLICY.md`](../../../ASSET_POLICY.md).
