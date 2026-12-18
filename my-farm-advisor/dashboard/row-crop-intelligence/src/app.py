"""Streamlit + Plotly row-crop intelligence dashboard.

Run through the skill CLI (recommended):

    "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
      my-farm-advisor/dashboard/row-crop-intelligence/src/cli.py \
      --grower ar-grower --farm ar-farm

The app reads only the pre-built compact bundle; it never opens raw field
rasters or the runtime's large tables.
"""

from __future__ import annotations

import html
import json
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from config import (
    CURRENT_CROP_COLORS,
    DECISION_GUARDRAIL,
    DECISION_HORIZON_OFFSET_YEARS,
    DECISION_NARRATIVE,
    DECISION_QUESTION_TEMPLATE,
    INTELLIGENCE_WEIGHTS,
    PACKAGE_VERSION,
    SKILL_NAME,
    SKILL_VERSION,
    SOIL_WEIGHTS,
)

# ---------------------------------------------------------------------------
# Bundle loading
# ---------------------------------------------------------------------------


def _default_bundle_dir() -> Path:
    raw = os.environ.get("DATA_PIPELINE_DATA_ROOT", "~/my-farm-advisor-runtime")
    root = Path(raw).expanduser().resolve() / "data-pipeline"
    return (
        root
        / "growers"
        / "ar-grower"
        / "farms"
        / "ar-farm"
        / "derived"
        / "dashboards"
        / SKILL_NAME
    )


BUNDLE = Path(os.environ.get("ROW_CROP_DASHBOARD_BUNDLE", _default_bundle_dir())).expanduser().resolve()

st.set_page_config(
    page_title="Row Crop Intelligence Dashboard",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_data(show_spinner=False)
def load_csv(path: str) -> pd.DataFrame:
    return pd.read_csv(path)


@st.cache_data(show_spinner=False)
def load_json(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_bundle() -> dict | None:
    manifest_path = BUNDLE / "manifest.json"
    if not manifest_path.exists():
        st.error(
            "Dashboard bundle not found.\n\n"
            f"Expected: `{manifest_path}`\n\n"
            "Build it first with the skill CLI:\n\n"
            "```bash\n"
            'export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime\n'
            '"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \\\n'
            "  my-farm-advisor/dashboard/row-crop-intelligence/src/cli.py \\\n"
            "  --grower ar-grower --farm ar-farm\n"
            "```"
        )
        return None

    manifest = load_json(str(manifest_path))
    return {
        "manifest": manifest,
        "inventory": load_csv(str(BUNDLE / "field_inventory.csv")),
        "field_year": load_csv(str(BUNDLE / "field_year_metrics.csv")),
        "field_summary": load_csv(str(BUNDLE / "field_summary.csv")),
        "crop_year": load_csv(str(BUNDLE / "crop_year.csv")),
        "crop_history": load_csv(str(BUNDLE / "crop_history_long.csv")),
        "rotation": load_csv(str(BUNDLE / "rotation.csv")),
        "soil": load_csv(str(BUNDLE / "soil_summary.csv")),
        "soilgrids": load_csv(str(BUNDLE / "soilgrids_crosscheck.csv")),
        "weather_daily": load_csv(str(BUNDLE / "weather_daily.csv")),
        "weather_annual": load_csv(str(BUNDLE / "weather_annual.csv")),
        "weather_monthly": load_csv(str(BUNDLE / "weather_monthly.csv")),
        "weather_campaign": load_csv(str(BUNDLE / "weather_campaign.csv")),
        "weather_campaign_daily": load_csv(str(BUNDLE / "weather_campaign_daily.csv")),
        "ndvi_ts": load_csv(str(BUNDLE / "ndvi_timeseries.csv")),
        "map_fields": load_json(str(BUNDLE / "map_fields.geojson")),
        "soil_polygons": load_json(str(BUNDLE / "soil_polygons.geojson")),
        "corn_zones": load_json(str(BUNDLE / "corn_zones.geojson")),
    }


B = load_bundle()
if B is None:
    st.stop()

manifest = B["manifest"]
inv = B["inventory"].copy()
fy = B["field_year"].copy()
soil = B["soil"].copy()
weather_annual = B["weather_annual"].copy()
weather_monthly = B["weather_monthly"].copy()
weather_campaign = B["weather_campaign"].copy()
weather_campaign_daily = B["weather_campaign_daily"].copy()
ndvi_ts = B["ndvi_ts"].copy()

def _to_bool(series: pd.Series) -> pd.Series:
    return series.astype(str).str.strip().str.lower().isin(["true", "1", "yes"])


for bool_col in ("in_core", "soil_summary_available", "latest_ndvi_available", "crop_label_conflict"):
    if bool_col in inv.columns:
        inv[bool_col] = _to_bool(inv[bool_col])
if "complete" in weather_campaign.columns:
    weather_campaign["complete"] = _to_bool(weather_campaign["complete"])
if "complete" in weather_campaign_daily.columns:
    weather_campaign_daily["complete"] = _to_bool(weather_campaign_daily["complete"])
for df in (fy,):
    df["year"] = pd.to_numeric(df["year"], errors="coerce").astype("Int64")
weather_campaign["crop_year"] = pd.to_numeric(weather_campaign["crop_year"], errors="coerce").astype("Int64")
weather_annual["year"] = pd.to_numeric(weather_annual["year"], errors="coerce").astype("Int64")
weather_monthly["year"] = pd.to_numeric(weather_monthly["year"], errors="coerce").astype("Int64")
if not ndvi_ts.empty:
    ndvi_ts["date"] = pd.to_datetime(ndvi_ts["date"])

core_fields = list(manifest["core_fields"])
years = sorted(int(y) for y in fy["year"].dropna().unique())
latest_year = int(manifest["latest_year"])

SOIL_SOURCE_LABELS = {
    "inta_entre_rios_100k": "INTA Entre Ríos 1:100,000",
    "usda-sda": "USDA SSURGO",
}
_soil_sources = manifest.get("soil", {}).get("primary_source", []) or []
soil_source_label = (
    ", ".join(SOIL_SOURCE_LABELS.get(str(src), str(src)) for src in _soil_sources)
    or "Soil survey"
)


def natural_field_order(fields: list[str]) -> list[str]:
    return fields


def hex_to_rgba(color: str, alpha: float) -> str:
    color = color.lstrip("#")
    r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def field_color_map(fields: list[str]) -> dict[str, str]:
    palette = ["#2a9d8f", "#e76f51", "#457b9d", "#8ab17d", "#9b5de5", "#f4a261"]
    return {f: palette[i % len(palette)] for i, f in enumerate(fields)}


# ---------------------------------------------------------------------------
# Styled KPI / snapshot cards
# ---------------------------------------------------------------------------

RCI_CSS = """
<style>
.rci-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
  gap: 0.8rem;
  margin: 0.45rem 0 0.9rem;
}
.rci-kpi-card, .rci-snap-card {
  border-radius: 14px;
  border: 1px solid rgba(128, 128, 128, 0.24);
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
  padding: 0.95rem 1rem 0.9rem 1.05rem;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 132px;
  color: inherit;
}
.rci-kpi-card { border-left: 5px solid var(--rci-accent); }
.rci-kpi-head {
  display: flex; align-items: center; gap: 0.45rem;
  font-size: 0.73rem; font-weight: 750; letter-spacing: 0.05em;
  text-transform: uppercase; line-height: 1.25; opacity: 0.76;
}
.rci-kpi-dot {
  width: 8px; height: 8px; border-radius: 999px;
  background: var(--rci-accent); flex: 0 0 auto;
}
.rci-kpi-value {
  font-size: 1.72rem; font-weight: 780; line-height: 1.12;
  letter-spacing: -0.025em; margin-top: 0.4rem;
  font-variant-numeric: tabular-nums;
}
.rci-kpi-sub {
  display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem;
  margin-top: 0.45rem; font-size: 0.75rem; line-height: 1.3; opacity: 0.8;
}
.rci-pill {
  display: inline-flex; align-items: center; padding: 0.16rem 0.5rem;
  border-radius: 999px; font-size: 0.71rem; font-weight: 650;
  background: var(--rci-pill-bg); border: 1px solid var(--rci-pill-border);
  white-space: nowrap;
}
.rci-hero {
  display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: 1rem;
  border-radius: 16px; border: 1px solid rgba(128, 128, 128, 0.24);
  border-left: 6px solid var(--rci-accent);
  padding: 1rem 1.15rem; margin: 0.35rem 0 0.95rem;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.05);
}
.rci-hero-eyebrow {
  font-size: 0.72rem; font-weight: 750; letter-spacing: 0.075em;
  text-transform: uppercase; opacity: 0.68; margin-bottom: 0.2rem;
}
.rci-hero-title {
  font-size: 1.55rem; font-weight: 780; line-height: 1.15;
  letter-spacing: -0.02em; margin-bottom: 0.45rem;
}
.rci-hero-title span {
  font-size: 0.95rem; font-weight: 500; opacity: 0.78;
  letter-spacing: 0; margin-left: 0.45rem;
}
.rci-chip-row { display: flex; flex-wrap: wrap; gap: 0.35rem; }
.rci-chip {
  display: inline-flex; align-items: center; padding: 0.2rem 0.55rem;
  border-radius: 999px; font-size: 0.73rem; font-weight: 600;
  background: rgba(128, 128, 128, 0.12);
  border: 1px solid rgba(128, 128, 128, 0.24);
}
.rci-chip-warn {
  background: rgba(202, 138, 4, 0.14);
  border-color: rgba(202, 138, 4, 0.42);
}
.rci-hero-score { text-align: center; min-width: 112px; }
.rci-score-value {
  font-size: 2.15rem; font-weight: 800; line-height: 1;
  color: var(--rci-accent); font-variant-numeric: tabular-nums;
}
.rci-score-label {
  font-size: 0.72rem; font-weight: 650; opacity: 0.72;
  margin-top: 0.28rem; text-transform: uppercase; letter-spacing: 0.04em;
}
.rci-score-rank { font-size: 0.74rem; opacity: 0.78; margin-top: 0.22rem; }
.rci-snap-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 0.8rem;
  margin: 0.35rem 0 1rem;
}
.rci-snap-card {
  border-left: 5px solid var(--rci-accent);
  min-height: 172px;
}
.rci-snap-head {
  display: flex; align-items: center; gap: 0.45rem;
  font-size: 0.72rem; font-weight: 750; letter-spacing: 0.05em;
  text-transform: uppercase; opacity: 0.76; line-height: 1.25;
}
.rci-snap-value {
  font-size: 1.4rem; font-weight: 780; line-height: 1.18;
  letter-spacing: -0.02em; margin: 0.35rem 0 0.4rem;
  font-variant-numeric: tabular-nums;
}
.rci-snap-metrics {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.28rem 0.7rem; font-size: 0.75rem; line-height: 1.35;
}
.rci-snap-metric { display: flex; flex-direction: column; min-width: 0; }
.rci-snap-metric span { opacity: 0.68; }
.rci-snap-metric b {
  font-weight: 680; overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
}
.rci-snap-footer {
  font-size: 0.71rem; line-height: 1.35; opacity: 0.72;
  margin-top: 0.5rem; overflow-wrap: anywhere;
}
.rci-decision {
  border-radius: 18px;
  border: 1px solid var(--rci-pill-border);
  border-left: 7px solid var(--rci-accent);
  padding: 1.1rem 1.3rem 1.15rem 1.35rem;
  margin: 0.45rem 0 1rem;
  box-shadow: 0 3px 16px rgba(0, 0, 0, 0.07);
}
.rci-decision-eyebrow {
  font-size: 0.72rem; font-weight: 750; letter-spacing: 0.075em;
  text-transform: uppercase; opacity: 0.72; margin-bottom: 0.28rem;
}
.rci-decision-question {
  font-size: 1.55rem; font-weight: 800; line-height: 1.18;
  letter-spacing: -0.025em; margin-bottom: 0.55rem;
}
.rci-decision-meta {
  display: flex; flex-wrap: wrap; gap: 0.4rem; margin-bottom: 0.55rem;
}
.rci-decision-copy {
  font-size: 0.88rem; line-height: 1.45; opacity: 0.86;
  overflow-wrap: anywhere;
}
.rci-decision-answer {
  margin-top: 0.65rem; padding: 0.65rem 0.8rem; border-radius: 10px;
  background: rgba(128, 128, 128, 0.10);
  border: 1px solid rgba(128, 128, 128, 0.2);
  font-size: 0.9rem; line-height: 1.4; overflow-wrap: anywhere;
}
.rci-decision-scope {
  display: block; font-size: 0.68rem; font-weight: 750;
  letter-spacing: 0.06em; text-transform: uppercase; opacity: 0.68;
  margin-bottom: 0.18rem;
}
.rci-decision-guardrail {
  font-size: 0.72rem; line-height: 1.35; opacity: 0.68;
  margin-top: 0.55rem;
}
</style>
"""


def _num(value, fmt: str = ".1f", fallback: str = "—") -> str:
    try:
        if value is None or pd.isna(value):
            return fallback
        return format(float(value), fmt)
    except (TypeError, ValueError):
        return fallback


def _card_surfaces(tone: str) -> tuple[str, str, str]:
    return (
        f"linear-gradient(135deg, {hex_to_rgba(tone, 0.16)} 0%, {hex_to_rgba(tone, 0.035)} 68%, transparent 100%)",
        hex_to_rgba(tone, 0.16),
        hex_to_rgba(tone, 0.42),
    )


def _kpi_card_html(
    *,
    label: str,
    value: str,
    note: str = "",
    delta: str = "",
    tone: str = "#0f766e",
) -> str:
    background, pill_bg, pill_border = _card_surfaces(tone)
    sub_parts = []
    if delta:
        sub_parts.append(f'<span class="rci-pill">{html.escape(str(delta))}</span>')
    if note:
        sub_parts.append(f"<span>{html.escape(str(note))}</span>")
    return (
        f'<div class="rci-kpi-card" style="--rci-accent:{tone}; --rci-pill-bg:{pill_bg}; '
        f'--rci-pill-border:{pill_border}; background:{background};">'
        f'<div><div class="rci-kpi-head"><span class="rci-kpi-dot"></span>'
        f"{html.escape(label)}</div>"
        f'<div class="rci-kpi-value">{html.escape(str(value))}</div></div>'
        f'<div class="rci-kpi-sub">{"".join(sub_parts)}</div></div>'
    )


def render_kpi_grid(cards: list[dict]) -> None:
    st.markdown(
        '<div class="rci-kpi-grid">'
        + "".join(_kpi_card_html(**card) for card in cards)
        + "</div>",
        unsafe_allow_html=True,
    )


def _snapshot_card_html(
    *,
    title: str,
    value: str,
    metrics: list[tuple[str, str]],
    footer: str = "",
    tone: str = "#0f766e",
) -> str:
    background, _, _ = _card_surfaces(tone)
    metric_html = "".join(
        f'<div class="rci-snap-metric"><span>{html.escape(label)}</span>'
        f"<b>{html.escape(str(metric_value))}</b></div>"
        for label, metric_value in metrics
    )
    footer_html = (
        f'<div class="rci-snap-footer">{html.escape(footer)}</div>' if footer else ""
    )
    return (
        f'<div class="rci-snap-card" style="--rci-accent:{tone}; background:{background};">'
        f'<div><div class="rci-snap-head"><span class="rci-kpi-dot"></span>'
        f"{html.escape(title)}</div>"
        f'<div class="rci-snap-value">{html.escape(str(value))}</div>'
        f'<div class="rci-snap-metrics">{metric_html}</div></div>'
        f"{footer_html}</div>"
    )


def render_snapshot_grid(cards: list[dict]) -> None:
    st.markdown(
        f'<div class="rci-snap-grid">'
        + "".join(_snapshot_card_html(**card) for card in cards)
        + "</div>",
        unsafe_allow_html=True,
    )


def render_field_hero(
    *,
    field_id: str,
    row,
    inv_row,
    rank: int,
    total: int,
    flags: list[str],
    rank_label: str = "in view",
) -> None:
    score = float(row["intelligence_score"])
    tone = "#15803d" if score >= 60 else "#b45309" if score >= 45 else "#b91c1c"
    background, pill_bg, pill_border = _card_surfaces(tone)
    chips = [
        f"{row['dominant_crop']} · {float(row['managed_crop_share_pct']):.1f}% managed crop",
        f"{float(inv_row['area_acres']):,.1f} ac",
        f"{float(row['vigor_score']):.0f} vigor",
        f"{float(row['soil_health_score']):.0f} soil",
    ]
    chip_html = "".join(
        f'<span class="rci-chip">{html.escape(chip)}</span>' for chip in chips
    )
    flag_html = "".join(
        f'<span class="rci-chip rci-chip-warn">{html.escape(flag)}</span>' for flag in flags
    )
    st.markdown(
        f'<div class="rci-hero" style="--rci-accent:{tone}; --rci-pill-bg:{pill_bg}; '
        f'--rci-pill-border:{pill_border}; background:{background};">'
        f'<div><div class="rci-hero-eyebrow">Selected field · {year} overview</div>'
        f'<div class="rci-hero-title">{html.escape(field_id)}'
        f"<span>{html.escape(str(row['dominant_crop']))} · {float(inv_row['area_acres']):,.1f} ac</span></div>"
        f'<div class="rci-chip-row">{chip_html}{flag_html}</div></div>'
        f'<div class="rci-hero-score" style="--rci-accent:{tone};">'
        f'<div class="rci-score-value">{score:.1f}</div>'
        f'<div class="rci-score-label">Intelligence /100</div>'
        f'<div class="rci-score-rank">Rank #{rank} of {total} {html.escape(rank_label)}</div></div></div>',
        unsafe_allow_html=True,
    )


def _current_decision_read(view_df: pd.DataFrame, core_count: int) -> tuple[str, str]:
    """Return a safe plain-text current-view priority call for the decision banner."""
    if view_df.empty:
        return (
            "No fields in view",
            "No core fields match the current crop filter — adjust the sidebar filter to populate the priority call.",
        )
    ranked = view_df.dropna(subset=["intelligence_score"]).sort_values(
        "intelligence_score", ascending=True
    )
    if ranked.empty:
        return "Current view", "Intelligence scores are unavailable for the current view."
    scope = (
        "Current view"
        if len(view_df) == core_count
        else f"Filtered view · {len(view_df)} of {core_count} core fields"
    )
    if len(ranked) == 1:
        only = ranked.iloc[0]
        return scope, (
            f"Only {only['field_id']} matches the current view "
            f"({float(only['intelligence_score']):.1f}/100)."
        )
    first = ranked.iloc[0]
    leader = ranked.iloc[-1]
    components = [
        ("crop vigor", float(first["vigor_score"])),
        ("soil health", float(first["soil_health_score"])),
        ("management/rotation", float(first["management_score"])),
    ]
    weakest_name, weakest_value = min(components, key=lambda item: item[1])
    return scope, (
        f"Inspect {first['field_id']} first ({float(first['intelligence_score']):.1f}/100; "
        f"weakest component: {weakest_name} {weakest_value:.1f}/100). "
        f"Highest-ranked: {leader['field_id']} ({float(leader['intelligence_score']):.1f}/100)."
    )


def render_decision_banner(
    *,
    view_df: pd.DataFrame,
    year: int,
    manifest: dict,
    core_count: int,
) -> None:
    decision = manifest.get("decision")
    if not isinstance(decision, dict):
        decision = {}
    narrative = str(decision.get("narrative") or DECISION_NARRATIVE)
    template = str(decision.get("question_template") or DECISION_QUESTION_TEMPLATE)
    try:
        horizon_offset = int(
            decision.get("horizon_offset_years", DECISION_HORIZON_OFFSET_YEARS)
        )
    except (TypeError, ValueError):
        horizon_offset = DECISION_HORIZON_OFFSET_YEARS
    guardrail = str(decision.get("guardrail") or DECISION_GUARDRAIL)
    try:
        latest_year = int(manifest.get("latest_year", year))
    except (TypeError, ValueError):
        latest_year = int(year)
    decision_year = int(year) + horizon_offset
    try:
        question = template.format(
            decision_year=decision_year,
            evidence_year=year,
            year=year,
        )
    except (KeyError, IndexError, ValueError):
        question = template

    evidence_pill = (
        f"Evidence year: {year} (latest available)"
        if int(year) == latest_year
        else f"Evidence year: {year} · latest available: {latest_year}"
    )
    horizon_pill = f"Decision horizon: {decision_year} season"
    scope_label, current_read = _current_decision_read(view_df, core_count)
    copy = (
        "Use the field intelligence score to decide where to scout, sample, or follow up first: "
        f"{INTELLIGENCE_WEIGHTS['vigor']:.0%} crop vigor (Sentinel-2 NDVI) + "
        f"{INTELLIGENCE_WEIGHTS['soil']:.0%} soil health ({soil_source_label}) + "
        f"{INTELLIGENCE_WEIGHTS['management']:.0%} management/rotation. "
        "Weather is farm-level context."
    )
    background, pill_bg, pill_border = _card_surfaces("#0f766e")
    st.markdown(
        f'<div class="rci-decision" style="--rci-accent:#0f766e; --rci-pill-bg:{pill_bg}; '
        f'--rci-pill-border:{pill_border}; background:{background};">'
        f'<div class="rci-decision-eyebrow">DECISION THIS DASHBOARD SUPPORTS · '
        f"{html.escape(narrative)}</div>"
        f'<div class="rci-decision-question">{html.escape(question)}</div>'
        f'<div class="rci-decision-meta"><span class="rci-pill">{html.escape(evidence_pill)}</span>'
        f'<span class="rci-pill">{html.escape(horizon_pill)}</span></div>'
        f'<div class="rci-decision-copy">{html.escape(copy)}</div>'
        f'<div class="rci-decision-answer"><span class="rci-decision-scope">'
        f"{html.escape(scope_label)}</span><span>{html.escape(current_read)}</span></div>"
        f'<div class="rci-decision-guardrail">{html.escape(guardrail)}</div>'
        f"</div>",
        unsafe_allow_html=True,
    )


st.markdown(RCI_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

st.sidebar.title("Row Crop Intelligence")
st.sidebar.caption(
    f"{manifest.get('grower_slug', '')} / {manifest.get('farm_slug', '')} · "
    f"{manifest.get('crop_source', 'crop')} crop history · skill v{manifest.get('skill_version', SKILL_VERSION)}"
    f" · pkg {manifest.get('package_version', PACKAGE_VERSION)}"
)

year = st.sidebar.selectbox(
    "Crop year",
    options=list(reversed(years)),
    index=0,
    help="Year of the MNC/CDL crop composition and NDVI yearly composite.",
)

fy_year = fy[fy["year"] == year].copy()
crop_options = sorted(fy_year["dominant_crop"].dropna().astype(str).unique().tolist())
selected_crops = st.sidebar.multiselect(
    "Crops in selected year",
    options=crop_options,
    default=crop_options,
)
if not selected_crops:
    st.warning("Select at least one crop in the sidebar to populate the dashboard.")
    st.stop()

view = fy_year[fy_year["dominant_crop"].isin(selected_crops)].copy()
view_ids = view["field_id"].tolist()

selected_field = st.sidebar.selectbox(
    "Field detail",
    options=core_fields,
    index=0,
)

basemap_label = st.sidebar.radio(
    "Map basemap",
    options=["Satellite", "Streets"],
    index=0,
    horizontal=True,
    help="Satellite uses Esri World Imagery tiles; Streets uses OpenStreetMap road/place tiles.",
)
zoom_to_selected = st.sidebar.checkbox(
    "Zoom maps to selected field",
    value=True,
    help="Leave checked to fit each map to the selected field. Uncheck to fit the whole core-field footprint.",
)

st.sidebar.markdown("---")
st.sidebar.caption(
    "**Core eligibility:** managed crop ≥ 50% in the latest year, soil survey summary "
    "available, and latest-year NDVI composite available. All 10 fields are evaluated; "
    "5 pass and 5 are excluded in the coverage note."
)
st.sidebar.caption(
    "Weather is farm-level: all fields share one daily NASA POWER series, so weather is "
    "context rather than a field differentiator."
)

# ---------------------------------------------------------------------------
# Header and KPIs
# ---------------------------------------------------------------------------

farm_display = str(manifest.get("farm_slug", "farm")).replace("-", " ").title()
st.title("Row Crop Intelligence Dashboard")
render_decision_banner(
    view_df=view,
    year=year,
    manifest=manifest,
    core_count=len(core_fields),
)
st.markdown(
    f"**{farm_display} · Entre Ríos, Argentina · {min(years)}–{max(years)}** — "
    "integrated field intelligence across crop vigor, rotation, weather and soil."
)
st.caption(
    f"Showing crop year **{year}** · {len(view)} of {len(core_fields)} core fields in view · "
    f"{manifest.get('core_total_acres', 0):,.1f} core acres evaluated. "
    "Core fields: " + ", ".join(f"`{f}`" for f in core_fields)
)

campaign_row = weather_campaign[weather_campaign["crop_year"] == year]
campaign_row = campaign_row.iloc[0] if not campaign_row.empty else None
complete_campaigns = weather_campaign[weather_campaign["complete"].astype(str).str.lower().isin(["true", "1"])]

def _delta_text(curr: float, ref: float, unit: str) -> str | None:
    if pd.isna(curr) or pd.isna(ref):
        return None
    return f"{curr - ref:+.1f} {unit} vs complete-campaign mean"


avg_ndvi = view["ndvi_mean"].mean()
prev_ndvi_df = fy[(fy["year"] == year - 1) & (fy["field_id"].isin(view_ids))]
prev_ndvi = prev_ndvi_df["ndvi_mean"].mean() if not prev_ndvi_df.empty else np.nan
rain_metric = None
if campaign_row is not None:
    rain_val = float(campaign_row["rain_mm"])
    ref_rain = complete_campaigns["rain_mm"].mean() if not complete_campaigns.empty else np.nan
    rain_metric = (
        f"{rain_val:,.0f} mm",
        f"{campaign_row['campaign']} " + ("" if bool(campaign_row["complete"]) else "(partial Jan–Apr)")
        + (f" · {_delta_text(rain_val, ref_rain, 'mm')}" if _delta_text(rain_val, ref_rain, "mm") else ""),
    )

view_area_acres = float(view["area_acres"].sum()) if not view.empty else 0.0
avg_soil = float(view["soil_health_score"].mean()) if not view.empty else np.nan
avg_intel = float(view["intelligence_score"].mean()) if not view.empty else np.nan
max_heat = int(float(campaign_row["heat_days_32"])) if campaign_row is not None else None

rain_value = "—"
rain_delta = ""
rain_note = "No campaign row"
if campaign_row is not None:
    rain_val = float(campaign_row["rain_mm"])
    ref_rain = complete_campaigns["rain_mm"].mean() if not complete_campaigns.empty else np.nan
    rain_value = f"{rain_val:,.0f} mm"
    rain_delta = str(campaign_row["campaign"]) + ("" if bool(campaign_row["complete"]) else " · partial")
    rain_note = _delta_text(rain_val, ref_rain, "mm") or "farm-level campaign rainfall"

render_kpi_grid(
    [
        {
            "label": "Fields in view",
            "value": f"{len(view)} / {len(core_fields)}",
            "delta": f"{view_area_acres:,.0f} ac",
            "note": "after crop filter" if len(view) != len(core_fields) else "all core fields",
            "tone": "#0f766e",
        },
        {
            "label": f"Avg NDVI · {year}",
            "value": _num(avg_ndvi, ".2f"),
            "delta": (
                f"{avg_ndvi - prev_ndvi:+.2f} vs {year - 1}"
                if pd.notna(prev_ndvi) and pd.notna(avg_ndvi)
                else ""
            ),
            "note": "yearly composite mean",
            "tone": "#15803d",
        },
        {
            "label": "Avg soil health",
            "value": f"{avg_soil:.0f} / 100" if pd.notna(avg_soil) else "—",
            "note": f"{soil_source_label} relative",
            "tone": "#b45309",
        },
        {
            "label": "Avg intelligence",
            "value": f"{avg_intel:.0f} / 100" if pd.notna(avg_intel) else "—",
            "note": "50% vigor · 30% soil · 20% mgmt",
            "tone": "#4338ca",
        },
        {
            "label": "Season rainfall",
            "value": rain_value,
            "delta": rain_delta,
            "note": rain_note,
            "tone": "#1d4ed8",
        },
        {
            "label": "Heat days ≥ 32°C",
            "value": str(max_heat) if max_heat is not None else "—",
            "delta": (
                f"GDD₁₀ {float(campaign_row['gdd_base10']):,.0f}"
                if campaign_row is not None
                else ""
            ),
            "note": (
                f"longest dry spell {int(float(campaign_row['dry_spell_max_days']))} d"
                if campaign_row is not None
                else "no campaign row"
            ),
            "tone": "#c2410c",
        },
    ]
)

if not view.empty:
    st.caption(
        f"View area: {view['area_acres'].sum():,.1f} ac "
        f"({view['area_ha'].sum():,.1f} ha) · "
        f"Managed crop share (selected-year average): {view['managed_crop_share_pct'].mean():.1f}%"
    )

tabs = st.tabs(
    [
        "Overview",
        "Farm map",
        "Crop health & rotation",
        "Weather & climate",
        "Soil & sustainability",
        "Field explorer",
    ]
)

# ---------------------------------------------------------------------------
# Map helpers
# ---------------------------------------------------------------------------

BASEMAPS = {
    "Satellite": {
        "style": "white-bg",
        "layers": [
            {
                "below": "traces",
                "sourcetype": "raster",
                "type": "raster",
                "sourceattribution": (
                    "Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, "
                    "and the GIS User Community"
                ),
                "source": [
                    "https://server.arcgisonline.com/ArcGIS/rest/services/"
                    "World_Imagery/MapServer/tile/{z}/{y}/{x}"
                ],
            }
        ],
    },
    "Streets": {"style": "open-street-map", "layers": []},
}
SELECTED_OUTLINE_COLOR = "#ff2d95"


def _geometry_rings(geometry: dict | None):
    if not geometry:
        return
    geom_type = geometry.get("type")
    if geom_type == "Polygon":
        yield from geometry.get("coordinates", [])
    elif geom_type == "MultiPolygon":
        for polygon in geometry.get("coordinates", []):
            yield from polygon
    elif geom_type == "GeometryCollection":
        for child in geometry.get("geometries", []):
            yield from _geometry_rings(child)


def _field_feature_map(geojson: dict) -> dict[str, dict]:
    return {
        str(feature.get("properties", {}).get("field_id")): feature
        for feature in geojson.get("features", [])
        if feature.get("properties", {}).get("field_id") is not None
    }


def _bounds_for_field_ids(geojson: dict, field_ids: list[str]) -> tuple[float, float, float, float] | None:
    features = _field_feature_map(geojson)
    west = south = east = north = None
    for field_id in field_ids:
        feature = features.get(str(field_id))
        if feature is None:
            continue
        for ring in _geometry_rings(feature.get("geometry")):
            for point in ring:
                if not point or len(point) < 2:
                    continue
                lon, lat = float(point[0]), float(point[1])
                west = lon if west is None else min(west, lon)
                east = lon if east is None else max(east, lon)
                south = lat if south is None else min(south, lat)
                north = lat if north is None else max(north, lat)
    if west is None or south is None or east is None or north is None:
        return None
    return west, south, east, north


def _view_from_bounds(
    bounds: tuple[float, float, float, float] | None,
    width_px: float,
    height_px: float,
    pad_frac: float = 0.18,
) -> tuple[dict, float]:
    if bounds is None:
        return {"lat": -33.1, "lon": -58.8}, 9.0
    west, south, east, north = bounds
    lon_span = max(east - west, 1e-6)
    lat_span = max(north - south, 1e-6)

    def mercator_y(lat: float) -> float:
        clipped = max(min(lat, 85.0), -85.0)
        return math.log(math.tan(math.pi / 4.0 + math.radians(clipped) / 2.0))

    mercator_span = max(abs(mercator_y(north) - mercator_y(south)), 1e-6)
    usable_w = width_px * (1.0 - 2.0 * pad_frac)
    usable_h = height_px * (1.0 - 2.0 * pad_frac)
    zoom_lon = math.log2(usable_w * 360.0 / (512.0 * lon_span))
    zoom_lat = math.log2(usable_h * 2.0 * math.pi / (512.0 * mercator_span))
    zoom = max(min(min(zoom_lon, zoom_lat), 17.5), 3.0)
    center = {"lat": float((south + north) / 2.0), "lon": float((west + east) / 2.0)}
    return center, float(zoom)


def apply_map_view(
    figure: go.Figure,
    *,
    bounds: tuple[float, float, float, float] | None,
    height: int,
    width_px: float,
    margin: dict | None = None,
) -> None:
    center, zoom = _view_from_bounds(bounds, width_px, height)
    basemap = BASEMAPS[basemap_label]
    figure.update_layout(
        map=dict(
            style=basemap["style"],
            layers=basemap["layers"],
            center=center,
            zoom=zoom,
        ),
        height=height,
        margin=margin or dict(l=0, r=0, t=50, b=0),
    )


def add_field_boundaries(
    figure: go.Figure,
    geojson: dict,
    field_ids: list[str],
    selected_field: str,
    *,
    context_ids: list[str] | None = None,
) -> None:
    """Draw visible core field outlines, optional excluded context, and highlight the selected field."""
    features = _field_feature_map(geojson)
    drawn: set[str] = set()

    def add_outline(
        field_id: str,
        color: str,
        width: float,
        opacity: float,
        name_suffix: str = "boundary",
    ) -> None:
        feature = features.get(field_id)
        if feature is None:
            return
        for ring in _geometry_rings(feature.get("geometry")):
            if not ring:
                continue
            lon = [float(point[0]) for point in ring]
            lat = [float(point[1]) for point in ring]
            figure.add_trace(
                go.Scattermap(
                    lon=lon,
                    lat=lat,
                    mode="lines",
                    line=dict(color=color, width=width),
                    opacity=opacity,
                    name=f"{field_id} {name_suffix}",
                    showlegend=False,
                    hoverinfo="skip",
                )
            )

    for field_id in [*field_ids, *(context_ids or [])]:
        if field_id in drawn:
            continue
        drawn.add(field_id)
        if context_ids and field_id in context_ids:
            add_outline(field_id, "#d1d5db", 1.5, 0.9)
        else:
            add_outline(field_id, "#ffffff", 1.9, 0.95)

    if selected_field in features:
        # Dark casing keeps the selected boundary legible over both bright crops and dark imagery.
        add_outline(selected_field, "#111827", 8.0, 0.75, "selected casing")
        add_outline(selected_field, SELECTED_OUTLINE_COLOR, 4.2, 1.0, "selected highlight")
        selected_bounds = _bounds_for_field_ids(geojson, [selected_field])
        if selected_bounds is not None:
            west, south, east, north = selected_bounds
            figure.add_trace(
                go.Scattermap(
                    lon=[(west + east) / 2.0],
                    lat=[(south + north) / 2.0],
                    mode="markers+text",
                    marker=dict(size=7, color=SELECTED_OUTLINE_COLOR),
                    text=[selected_field],
                    textposition="top center",
                    textfont=dict(color="#ffffff", size=13),
                    name=f"{selected_field} selected",
                    showlegend=False,
                    hoverinfo="skip",
                )
            )


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------

with tabs[0]:
    sel_fy = fy[(fy["field_id"] == selected_field) & (fy["year"] == year)]
    if sel_fy.empty:
        sel_fy = fy[fy["field_id"] == selected_field].sort_values("year").tail(1)
    sel_inv_match = inv[inv["field_id"] == selected_field]
    sel_inv = sel_inv_match.iloc[0] if not sel_inv_match.empty else None

    if not sel_fy.empty and sel_inv is not None:
        sel_row = sel_fy.iloc[0]
        sel_soil = soil[soil["field_id"] == selected_field]
        sel_soil_row = sel_soil.iloc[0] if not sel_soil.empty else None
        sel_rot = B["rotation"][B["rotation"]["field_id"] == selected_field]
        sel_rot_row = sel_rot.iloc[0] if not sel_rot.empty else None
        prev_sel = fy[(fy["field_id"] == selected_field) & (fy["year"] == year - 1)]

        selected_in_view = selected_field in view_ids
        rank_pool = view if selected_in_view and not view.empty else fy_year[fy_year["field_id"].isin(core_fields)]
        rank_pool = rank_pool.dropna(subset=["intelligence_score"])
        rank = int((rank_pool["intelligence_score"] > float(sel_row["intelligence_score"])).sum()) + 1 if not rank_pool.empty else 1
        rank_total = max(len(rank_pool), 1)
        rank_label = "in view" if selected_in_view else "core fields"

        flags: list[str] = []
        if bool(sel_inv.get("crop_label_conflict", False)):
            flags.append("Crop label conflict — MNC used")
        if float(sel_row["managed_crop_share_pct"]) < 60:
            flags.append(f"Partial crop history — {float(sel_row['managed_crop_share_pct']):.1f}% managed crop")
        if not selected_in_view:
            flags.append("Outside current crop filter")
        render_field_hero(
            field_id=selected_field,
            row=sel_row,
            inv_row=sel_inv,
            rank=rank,
            total=rank_total,
            flags=flags,
            rank_label=rank_label,
        )
        if not selected_in_view:
            st.info(
                f"{selected_field} is outside the current crop filter. Its overview remains available here; "
                "the farm-wide charts below use the filtered view."
            )

        prior_ndvi_note = "—"
        if not prev_sel.empty and pd.notna(prev_sel.iloc[0]["ndvi_mean"]):
            prior_ndvi_note = f"{float(sel_row['ndvi_mean']) - float(prev_sel.iloc[0]['ndvi_mean']):+.3f}"
        soil_metrics: list[tuple[str, str]] = []
        soil_footer = "No soil summary row"
        if sel_soil_row is not None:
            soil_metrics = [
                ("Organic matter", f"{_num(sel_soil_row.get('avg_om_pct'), '.2f')}%"),
                ("pH", _num(sel_soil_row.get("avg_ph"), ".2f")),
                ("AWC", f"{_num(sel_soil_row.get('total_aws_inches'), '.2f')} in"),
                ("CEC", _num(sel_soil_row.get("avg_cec"), ".1f")),
            ]
            soil_footer = (
                f"{sel_soil_row.get('dominant_soil', 'Unknown soil')} · "
                f"{sel_soil_row.get('drainage_class', 'drainage n/a')} · "
                f"{sel_soil_row.get('erosion_risk', 'erosion n/a')} erosion"
            )
        crop_metrics = [
            ("Managed crop", f"{_num(sel_row.get('managed_crop_share_pct'), '.1f')}%"),
            ("Dominant share", f"{_num(sel_row.get('dominant_share_pct'), '.1f')}%"),
            ("Rotation confidence", str(sel_row.get("rotation_confidence", "n/a"))),
            ("Predicted next", str(sel_row.get("predicted_next_crop", "n/a"))),
        ]
        rotation_sequence = str(sel_row.get("rotation_sequence", "not available"))
        weather_metrics = [
            ("Campaign", str(campaign_row["campaign"]) if campaign_row is not None else "n/a"),
            ("GDD₁₀", f"{float(campaign_row['gdd_base10']):,.0f}" if campaign_row is not None else "—"),
            ("Heat days ≥32°C", f"{int(float(campaign_row['heat_days_32']))}" if campaign_row is not None else "—"),
            (
                "Longest dry spell",
                f"{int(float(campaign_row['dry_spell_max_days']))} d" if campaign_row is not None else "—",
            ),
        ]
        weather_footer = (
            "Farm-level NASA POWER series — identical for all fields"
            if campaign_row is None or bool(campaign_row.get("complete", True))
            else f"{campaign_row['campaign']} is partial (weather starts 2021-01-01)"
        )
        render_snapshot_grid(
            [
                {
                    "title": "NDVI & crop vigor",
                    "value": f"{float(sel_row['ndvi_mean']):.3f} mean NDVI",
                    "metrics": [
                        ("NDVI p95 peak", f"{float(sel_row['ndvi_p95']):.3f}"),
                        ("Within-field CV", f"{float(sel_row['ndvi_cv']):.3f}"),
                        ("Vigor score", f"{float(sel_row['vigor_score']):.1f}/100"),
                        (f"Change vs {year - 1}", prior_ndvi_note),
                    ],
                    "footer": "Sentinel-2 yearly composite — greenness, not a yield measurement.",
                    "tone": "#15803d",
                },
                {
                    "title": f"Soil health · {soil_source_label}",
                    "value": f"{float(sel_row['soil_health_score']):.1f} / 100",
                    "metrics": soil_metrics or [("Soil summary", "Unavailable")],
                    "footer": soil_footer,
                    "tone": "#b45309",
                },
                {
                    "title": "Crop & rotation (INTA MNC)",
                    "value": str(sel_row["dominant_crop"]),
                    "metrics": crop_metrics,
                    "footer": f"Rotation: {rotation_sequence}",
                    "tone": "#a16207",
                },
                {
                    "title": "Weather · farm-level",
                    "value": f"{float(campaign_row['rain_mm']):,.0f} mm" if campaign_row is not None else "—",
                    "metrics": weather_metrics,
                    "footer": weather_footer,
                    "tone": "#1d4ed8",
                },
            ]
        )

        vis_map, vis_ndvi = st.columns([1.35, 1])
        with vis_map:
            st.markdown(f"**Field footprint — {selected_field}**")
            mini_map = go.Figure()
            add_field_boundaries(
                mini_map,
                B["map_fields"],
                core_fields,
                selected_field,
            )
            apply_map_view(
                mini_map,
                bounds=_bounds_for_field_ids(B["map_fields"], [selected_field]),
                height=330,
                width_px=700,
                margin=dict(l=0, r=0, t=0, b=0),
            )
            st.plotly_chart(mini_map, width="stretch", config={"displayModeBar": False})
            mini_basemap = "Esri satellite imagery" if basemap_label == "Satellite" else "OpenStreetMap streets"
            st.caption(
                f"Always framed to {selected_field}; magenta outline marks the selected field, "
                f"white outlines mark nearby core fields. Basemap: {mini_basemap}."
            )
        with vis_ndvi:
            st.markdown(f"**NDVI composite preview — {selected_field} {year}**")
            ndvi_preview = BUNDLE / "ndvi_maps" / f"{selected_field}_{year}.png"
            if ndvi_preview.exists():
                st.image(
                    str(ndvi_preview),
                    caption=f"{selected_field} yearly composite ({year}), fixed 0–0.9 colour scale.",
                    width="stretch",
                )
            else:
                st.info("No NDVI preview image for this field-year.")

        st.markdown("---")
        st.subheader(f"Farm-wide view — {year}")
        if view.empty:
            st.info("No core fields match the selected crop filter.")
        else:
            left, right = st.columns([1.15, 1])

            rank = view.sort_values("intelligence_score", ascending=True)
            fig_rank = px.bar(
                rank,
                x="intelligence_score",
                y="field_id",
                orientation="h",
                color="dominant_crop",
                color_discrete_map=CURRENT_CROP_COLORS,
                text="intelligence_score",
                hover_data={
                    "field_id": True,
                    "area_acres": ":.1f",
                    "dominant_crop": True,
                    "managed_crop_share_pct": ":.1f",
                    "ndvi_mean": ":.3f",
                    "vigor_score": ":.1f",
                    "soil_health_score": ":.1f",
                    "management_score": ":.1f",
                    "intelligence_score": ":.1f",
                },
                labels={"intelligence_score": "Field intelligence score (0–100)", "field_id": "Field", "dominant_crop": "Crop"},
                title=f"Field intelligence ranking — {year}",
            )
            fig_rank.update_traces(texttemplate="%{text:.1f}", textposition="outside")
            fig_rank.update_layout(
                xaxis_range=[0, 108],
                height=360,
                margin=dict(l=10, r=30, t=55, b=20),
                legend_title_text="Crop",
                legend=dict(orientation="h", y=-0.18),
            )
            left.plotly_chart(fig_rank, width="stretch")

            fig_scatter = px.scatter(
                view,
                x="ndvi_mean",
                y="soil_health_score",
                size="area_acres",
                color="dominant_crop",
                color_discrete_map=CURRENT_CROP_COLORS,
                text="field_id",
                hover_data={
                    "area_acres": ":.1f",
                    "ndvi_p95": ":.3f",
                    "ndvi_cv": ":.3f",
                    "managed_crop_share_pct": ":.1f",
                    "intelligence_score": ":.1f",
                },
                size_max=55,
                labels={
                    "ndvi_mean": f"Mean NDVI ({year} composite)",
                    "soil_health_score": "Soil health score (0–100)",
                    "dominant_crop": "Crop",
                },
                title="Crop vigor vs soil health",
            )
            fig_scatter.update_traces(textposition="top center", textfont_size=11)
            fig_scatter.update_layout(
                height=360,
                margin=dict(l=10, r=20, t=55, b=20),
                legend=dict(orientation="h", y=-0.2),
            )
            right.plotly_chart(fig_scatter, width="stretch")

            # Auto-generated interpretation from the current view.
            top = view.loc[view["intelligence_score"].idxmax()]
            low = view.loc[view["intelligence_score"].idxmin()]
            best_ndvi = view.loc[view["ndvi_mean"].idxmax()]
            worst_ndvi = view.loc[view["ndvi_mean"].idxmin()]
            best_soil = view.loc[view["soil_health_score"].idxmax()]
            worst_soil = view.loc[view["soil_health_score"].idxmin()]

            st.subheader("What the data says now")
            bullets = [
                f"**{top['field_id']}** leads the {year} field intelligence ranking "
                f"({top['intelligence_score']:.1f}/100; NDVI {top['ndvi_mean']:.2f}, "
                f"soil {top['soil_health_score']:.0f}/100, managed share {top['managed_crop_share_pct']:.1f}%).",
                f"**{low['field_id']}** ranks lowest ({low['intelligence_score']:.1f}/100): "
                f"NDVI {low['ndvi_mean']:.2f} and managed share {low['managed_crop_share_pct']:.1f}%. "
                "Treat this as a field to inspect first, not a yield verdict.",
                f"NDVI is highest on **{best_ndvi['field_id']}** ({best_ndvi['ndvi_mean']:.2f}) and lowest on "
                f"**{worst_ndvi['field_id']}** ({worst_ndvi['ndvi_mean']:.2f}); "
                f"soil health is strongest on **{best_soil['field_id']}** ({best_soil['soil_health_score']:.0f}) "
                f"and weakest on **{worst_soil['field_id']}** ({worst_soil['soil_health_score']:.0f}).",
            ]
            partial = view[view["managed_crop_share_pct"] < 60]
            if not partial.empty:
                p = partial.iloc[0]
                bullets.append(
                    f"**{p['field_id']}** has only {p['managed_crop_share_pct']:.1f}% managed crop in {year}; "
                    "its NDVI includes non-crop vegetation and its rotation confidence is low. "
                    "Keep that context when reading its vigor score."
                )
            if campaign_row is not None:
                if not bool(campaign_row["complete"]):
                    bullets.append(
                        f"The **{campaign_row['campaign']}** weather campaign is partial (record starts 2021-01-01); "
                        "use 2021/22–2024/25 for campaign comparisons."
                    )
                else:
                    bullets.append(
                        f"Farm-level **{campaign_row['campaign']}** season: {float(campaign_row['rain_mm']):,.0f} mm rain, "
                        f"{float(campaign_row['gdd_base10']):,.0f} GDD₁₀, {int(float(campaign_row['heat_days_32']))} days ≥32°C "
                        f"and a longest dry spell of {int(float(campaign_row['dry_spell_max_days']))} days. "
                        "All fields share this weather series, so it sets the seasonal context rather than a field ranking."
                    )
            for b in bullets:
                st.markdown(f"- {b}")

            with st.expander("How the scores are calculated"):
                st.markdown(
                    f"""
- **Soil health (0–100):** {soil_source_label} inputs — organic matter {SOIL_WEIGHTS['om']:.0%}, pH {SOIL_WEIGHTS['ph']:.0%}, available water capacity {SOIL_WEIGHTS['awc']:.0%}, CEC {SOIL_WEIGHTS['cec']:.0%}, conservation (drainage + erosion) {SOIL_WEIGHTS['conservation']:.0%}.
- **Crop vigor (0–100):** composite NDVI mean (60%), composite NDVI p95 peak proxy (25%) and inverse within-field NDVI CV (15%), min-max normalized across the core fields in each year.
- **Management (0–100):** managed crop share (50%), crop diversity (30%) and rotation confidence (20%).
- **Field intelligence (0–100):** {INTELLIGENCE_WEIGHTS['vigor']:.0%} vigor + {INTELLIGENCE_WEIGHTS['soil']:.0%} soil health + {INTELLIGENCE_WEIGHTS['management']:.0%} management.
- pH uses an absolute optimum of 6.8 (100 at 6.8, falling linearly to 0 at ±2 pH units). A constant input (for example, all fields share the same drainage class) receives a neutral score of 50.
- Soil is a 1:100,000 INTA survey; NDVI is a yearly composite (not a yield measurement). pH in the INTA summary is horizon-averaged and differs from the SoilGrids 0–30 cm cross-check.
                    """
                )
    else:
        st.info("No selected-field metrics are available for this year.")

# ---------------------------------------------------------------------------
# Farm map
# ---------------------------------------------------------------------------

with tabs[1]:
    metric_options = {
        "Overall field intelligence": "intelligence_score",
        "Crop vigor": "vigor_score",
        "NDVI mean": "ndvi_mean",
        "NDVI peak (p95)": "ndvi_p95",
        "Soil health": "soil_health_score",
        "Management / rotation": "management_score",
    }
    metric_label = st.selectbox("Colour fields by", options=list(metric_options.keys()), index=0)
    metric_col = metric_options[metric_label]
    show_context = st.checkbox("Show the 5 excluded farm fields as grey context", value=False)

    if view.empty:
        st.info("No core fields match the selected crop filter.")
    else:
        map_df = view.merge(
            inv[["field_id", "centroid_lat", "centroid_lon", "area_acres"]],
            on="field_id",
            how="left",
            suffixes=("", "_inv"),
        )
        context_ids = inv.loc[~inv["in_core"], "field_id"].tolist() if show_context else []
        boundary_ids = list(map_df["field_id"]) + context_ids
        if zoom_to_selected:
            bounds = _bounds_for_field_ids(B["map_fields"], [selected_field])
            extent_text = f"zoomed to selected field {selected_field}"
        else:
            bounds = _bounds_for_field_ids(B["map_fields"], boundary_ids)
            extent_text = f"zoomed to the whole visible footprint ({len(map_df)} core field(s))"
        if bounds is None:
            bounds = _bounds_for_field_ids(B["map_fields"], core_fields)
        color_scale = "YlGn" if metric_col in {"ndvi_mean", "ndvi_p95", "vigor_score", "intelligence_score"} else "YlOrBr"
        fig_map = px.choropleth_map(
            map_df,
            geojson=B["map_fields"],
            locations="field_id",
            featureidkey="properties.field_id",
            color=metric_col,
            hover_name="field_id",
            hover_data={
                "dominant_crop": True,
                "area_acres": ":.1f",
                "managed_crop_share_pct": ":.1f",
                "ndvi_mean": ":.3f",
                "ndvi_p95": ":.3f",
                "vigor_score": ":.1f",
                "soil_health_score": ":.1f",
                "management_score": ":.1f",
                "intelligence_score": ":.1f",
            },
            color_continuous_scale=color_scale,
            labels={metric_col: metric_label, "dominant_crop": "Crop", "area_acres": "Acres"},
            title=f"{metric_label} — {year}",
        )
        if show_context:
            ctx = inv[~inv["in_core"]].copy()
            ctx["hover_label"] = ctx["field_id"] + " — " + ctx["exclusion_reason"].fillna("Excluded")
            fig_map.add_trace(
                go.Choroplethmap(
                    geojson=B["map_fields"],
                    locations=ctx["field_id"],
                    featureidkey="properties.field_id",
                    z=[0] * len(ctx),
                    colorscale=[[0, "#cfcfcf"], [1, "#cfcfcf"]],
                    showscale=False,
                    name="Excluded context",
                    text=ctx["hover_label"],
                    hovertemplate="%{text}<extra></extra>",
                )
            )
        add_field_boundaries(
            fig_map,
            B["map_fields"],
            list(map_df["field_id"]),
            selected_field,
            context_ids=context_ids,
        )
        apply_map_view(
            fig_map,
            bounds=bounds,
            height=560,
            width_px=1080,
            margin=dict(l=0, r=0, t=50, b=0),
        )
        fig_map.update_layout(coloraxis_colorbar=dict(title=metric_label))
        st.plotly_chart(fig_map, width="stretch")
        if selected_field not in set(view_ids):
            st.info(
                f"{selected_field} is outside the current crop filter, so it has no metric fill; "
                "its highlighted boundary and the map extent still follow the selected field."
            )
        basemap_text = (
            "Esri World Imagery satellite tiles"
            if basemap_label == "Satellite"
            else "OpenStreetMap street tiles"
        )
        st.caption(
            "Fields are coloured by the selected metric; hover for crop, area, NDVI, soil and score values. "
            f"White outlines mark field boundaries and the magenta outline marks selected field **{selected_field}**. "
            f"Basemap: {basemap_text}. Map extent: {extent_text}."
        )

        display_cols = [
            "field_id",
            "dominant_crop",
            "area_acres",
            "managed_crop_share_pct",
            "ndvi_mean",
            "ndvi_p95",
            "ndvi_cv",
            "vigor_score",
            "soil_health_score",
            "management_score",
            "intelligence_score",
        ]
        st.dataframe(
            map_df[display_cols].sort_values(metric_col, ascending=False).round(2),
            width="stretch",
            hide_index=True,
        )

        if show_context:
            st.caption(
                "Grey context fields: "
                + "; ".join(f"{r['field_id']} ({r['exclusion_reason']})" for _, r in inv[~inv["in_core"]].iterrows())
            )

# ---------------------------------------------------------------------------
# Crop health & rotation
# ---------------------------------------------------------------------------

with tabs[2]:
    st.subheader("Crop vigor from yearly NDVI composites")
    line_df = fy[fy["field_id"].isin(core_fields)].copy()
    if not line_df.empty:
        fig_ndvi = px.line(
            line_df,
            x="year",
            y="ndvi_mean",
            color="field_id",
            markers=True,
            hover_data={
                "dominant_crop": True,
                "managed_crop_share_pct": ":.1f",
                "ndvi_p95": ":.3f",
                "ndvi_cv": ":.3f",
                "vigor_score": ":.1f",
            },
            labels={"year": "Crop year", "ndvi_mean": "Mean NDVI (year composite)", "field_id": "Field"},
            title="Mean NDVI by field and year (2021–2025)",
        )
        fig_ndvi.update_layout(height=365, margin=dict(l=10, r=10, t=55, b=20))
        st.plotly_chart(fig_ndvi, width="stretch")

    col_a, col_b = st.columns([1.1, 1])
    with col_a:
        st.subheader("Selected field-year NDVI time series")
        ts_sel = pd.DataFrame()
        if not ndvi_ts.empty:
            window_start = pd.Timestamp(year=year - 1, month=10, day=1) if year > min(years) else pd.Timestamp(year=year, month=1, day=1)
            window_end = pd.Timestamp(year=year, month=6, day=30)
            ts_sel = ndvi_ts[
                (ndvi_ts["field_id"] == selected_field)
                & (ndvi_ts["date"] >= window_start)
                & (ndvi_ts["date"] <= window_end)
            ].sort_values("date")
        if ts_sel.empty:
            st.info(
                f"No Sentinel-2 NDVI scenes for {selected_field} in the window "
                f"{window_start.date()} to {window_end.date()}."
            )
        else:
            fig_ts = px.line(
                ts_sel,
                x="date",
                y="ndvi",
                markers=True,
                hover_data={"cloud_cover_pct": ":.1f", "valid_fraction": ":.2f"},
                labels={"date": "Scene date", "ndvi": "Field mean NDVI"},
                title=f"{selected_field} — Sentinel-2 NDVI scenes ({year} campaign window)",
            )
            fig_ts.update_traces(line_color="#2a9d8f", marker=dict(size=6))
            fig_ts.update_layout(height=330, margin=dict(l=10, r=10, t=55, b=20), yaxis_range=[0, 0.9])
            st.plotly_chart(fig_ts, width="stretch")
            st.caption(
                "Sentinel-2 only; Landsat NDVI is not mixed because the runtime's Landsat NDVI has a documented offset. "
                f"Window shown: {window_start.date()} to {window_end.date()}."
            )
    with col_b:
        st.subheader("Selected field-year detail")
        img_path = BUNDLE / "ndvi_maps" / f"{selected_field}_{year}.png"
        if img_path.exists():
            st.image(str(img_path), caption=f"{selected_field} NDVI yearly composite {year} (fixed colour scale 0–0.9).", width="stretch")
        else:
            st.info("No NDVI preview image for this field-year.")
        sel_row = fy[(fy["field_id"] == selected_field) & (fy["year"] == year)]
        if not sel_row.empty:
            r = sel_row.iloc[0]
            st.caption(
                f"{selected_field} · {year} · **{r['dominant_crop']}** "
                f"({r['managed_crop_share_pct']:.1f}% managed crop) · "
                f"NDVI mean {r['ndvi_mean']:.3f}, p95 {r['ndvi_p95']:.3f}, CV {r['ndvi_cv']:.3f} · "
                f"intelligence {r['intelligence_score']:.1f}/100"
            )

    st.subheader("Crop rotation and cropped share (MNC)")
    ch = B["crop_history"]
    ch = ch[ch["field_id"].isin(core_fields)].copy()
    if not ch.empty:
        ch["field_id"] = pd.Categorical(ch["field_id"], categories=core_fields, ordered=True)
        ch["year"] = pd.Categorical(ch["year"], categories=sorted(ch["year"].dropna().unique()), ordered=True)
        fig_rot = px.bar(
            ch,
            x="pct",
            y="field_id",
            color="crop_class",
            facet_col="year",
            orientation="h",
            color_discrete_map=CURRENT_CROP_COLORS,
            category_orders={
                "field_id": list(reversed(core_fields)),
                "crop_class": ["Corn", "Soybeans", "Other", "Non-agricultural"],
            },
            labels={"pct": "Share of field (%)", "field_id": "Field", "crop_class": "Class"},
            title="Crop composition by field and year (INTA MNC summer map)",
        )
        fig_rot.for_each_annotation(lambda a: a.update(text=a.text.replace("year=", "")))
        fig_rot.update_layout(height=520, margin=dict(l=10, r=10, t=60, b=20), legend=dict(orientation="h", y=-0.12))
        st.plotly_chart(fig_rot, width="stretch")
        st.caption(
            "The pale grey Non-agricultural segment explains the lower managed crop shares; "
            "ar-o7 has a large non-crop share throughout the window and only becomes majority soybean in 2025."
        )

    with st.expander("Corn peak-window NDVI zones (where available)"):
        zones_gj = B["corn_zones"]
        zone_features = zones_gj.get("features", [])
        if not zone_features or not zone_features[0].get("properties", {}).get("zone_id"):
            st.info("No corn NDVI zone layer is present in the bundle.")
        else:
            zdf = pd.DataFrame([f["properties"] for f in zone_features])
            zdf["corn_year"] = pd.to_numeric(zdf["corn_year"], errors="coerce").astype("Int64")
            z_sel = zdf[(zdf["field_id"] == selected_field) & (zdf["corn_year"] == year)].copy()
            if z_sel.empty:
                st.info(
                    f"No corn NDVI zones for {selected_field} in {year}. Zones exist for corn years only; "
                    "try a different year or field."
                )
            else:
                zfig = px.choropleth_map(
                    z_sel,
                    geojson=zones_gj,
                    locations="zone_id",
                    featureidkey="properties.zone_id",
                    color="mean_ndvi",
                    hover_name="zone_id",
                    hover_data={
                        "field_id": True,
                        "campaign": True,
                        "zone": True,
                        "area_ha": ":.1f",
                        "area_pct": ":.1f",
                        "min_ndvi": ":.3f",
                        "max_ndvi": ":.3f",
                        "mean_ndvi": ":.3f",
                        "n_scenes": True,
                    },
                    color_continuous_scale="YlGn",
                    labels={"mean_ndvi": "Zone mean NDVI"},
                    title=f"{selected_field} — {year} corn NDVI zones",
                )
                add_field_boundaries(
                    zfig,
                    B["map_fields"],
                    core_fields,
                    selected_field,
                )
                bounds = (
                    _bounds_for_field_ids(B["map_fields"], [selected_field])
                    if zoom_to_selected
                    else _bounds_for_field_ids(B["map_fields"], core_fields)
                )
                apply_map_view(
                    zfig,
                    bounds=bounds,
                    height=420,
                    width_px=1080,
                    margin=dict(l=0, r=0, t=45, b=0),
                )
                st.plotly_chart(zfig, width="stretch")
                st.caption(
                    "K-means NDVI zones from the runtime's corn peak-window catalog (Dec 1 – Feb 15 for Entre Ríos corn). "
                    "White outlines mark field boundaries and magenta marks the selected field. "
                    f"Basemap: {basemap_label}."
                )

# ---------------------------------------------------------------------------
# Weather & climate
# ---------------------------------------------------------------------------

with tabs[3]:
    st.info(
        "All 10 farm fields share one daily NASA POWER series in this runtime. "
        "Weather is therefore a farm-level climate context and does not differentiate fields."
    )
    if campaign_row is not None:
        if not bool(campaign_row["complete"]):
            st.warning(
                f"{campaign_row['campaign']} is partial: the runtime weather record starts 2021-01-01, "
                "so only Jan–Apr is available. Use 2021/22–2024/25 for campaign comparisons."
            )
        render_kpi_grid(
            [
                {
                    "label": f"{campaign_row['campaign']} rainfall",
                    "value": f"{float(campaign_row['rain_mm']):,.0f} mm",
                    "delta": "partial campaign" if not bool(campaign_row["complete"]) else "Oct 1 – Apr 30",
                    "note": "farm-level NASA POWER",
                    "tone": "#1d4ed8",
                },
                {
                    "label": f"{campaign_row['campaign']} GDD₁₀",
                    "value": f"{float(campaign_row['gdd_base10']):,.0f}",
                    "note": "base 10°C on daily mean T2M",
                    "tone": "#7c3aed",
                },
                {
                    "label": "Heat days ≥ 32°C",
                    "value": f"{int(float(campaign_row['heat_days_32']))}",
                    "delta": f"{int(float(campaign_row['heat_days_35']))} days ≥35°C",
                    "note": "T2M_MAX threshold",
                    "tone": "#c2410c",
                },
                {
                    "label": "Longest dry spell",
                    "value": f"{int(float(campaign_row['dry_spell_max_days']))} days",
                    "note": "dry day < 1 mm",
                    "tone": "#0f766e",
                },
            ]
        )
        st.caption(
            "GDD base 10°C on daily mean T2M; dry day < 1 mm; campaign window Oct 1 (prior year) – Apr 30."
        )

    w_left, w_right = st.columns([1, 1])
    with w_left:
        ann = weather_annual.sort_values("year").copy()
        ann["year_str"] = ann["year"].astype(str)
        fig_rain = px.bar(
            ann,
            x="year_str",
            y="rain_mm",
            text="rain_mm",
            labels={"year_str": "Calendar year", "rain_mm": "Rainfall (mm)"},
            title="Calendar-year rainfall (farm-level)",
            color=ann["year"] == year,
            color_discrete_map={True: "#2a9d8f", False: "#8ab17d"},
        )
        fig_rain.update_traces(texttemplate="%{text:.0f}", textposition="outside")
        mean_rain = ann["rain_mm"].mean()
        fig_rain.add_hline(y=mean_rain, line_dash="dash", line_color="#555", annotation_text=f"5-yr mean {mean_rain:.0f} mm")
        fig_rain.update_layout(height=330, showlegend=False, margin=dict(l=10, r=10, t=55, b=20), yaxis_range=[0, max(ann["rain_mm"]) * 1.18 if not ann.empty else 1])
        st.plotly_chart(fig_rain, width="stretch")
    with w_right:
        monthly = weather_monthly.copy()
        normal = monthly.groupby("month", as_index=False).agg(rain_norm=("rain_mm", "mean"), temp_norm=("tmean_c", "mean"))
        sel_m = monthly[monthly["year"] == year][["month", "rain_mm", "tmean_c"]].copy()
        merged_m = pd.merge(normal, sel_m, on="month", how="left")
        month_labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        fig_month = make_subplots(specs=[[{"secondary_y": True}]])
        fig_month.add_trace(
            go.Bar(x=merged_m["month"], y=merged_m["rain_mm"], name=f"{year} rain", marker_color="#457b9d"),
            secondary_y=False,
        )
        fig_month.add_trace(
            go.Scatter(
                x=merged_m["month"],
                y=merged_m["rain_norm"],
                name="2021–25 mean rain",
                mode="lines+markers",
                line=dict(color="#1d3557", dash="dash"),
            ),
            secondary_y=False,
        )
        fig_month.add_trace(
            go.Scatter(
                x=merged_m["month"],
                y=merged_m["tmean_c"],
                name=f"{year} mean temp",
                mode="lines+markers",
                line=dict(color="#e76f51"),
            ),
            secondary_y=True,
        )
        fig_month.add_trace(
            go.Scatter(
                x=merged_m["month"],
                y=merged_m["temp_norm"],
                name="2021–25 mean temp",
                mode="lines",
                line=dict(color="#e76f51", dash="dot"),
            ),
            secondary_y=True,
        )
        fig_month.update_xaxes(tickmode="array", tickvals=list(range(1, 13)), ticktext=month_labels)
        fig_month.update_yaxes(title_text="Rainfall (mm)", secondary_y=False)
        fig_month.update_yaxes(title_text="Mean temperature (°C)", secondary_y=True)
        fig_month.update_layout(
            height=330,
            margin=dict(l=10, r=10, t=55, b=20),
            title=f"Monthly rainfall and temperature — {year} vs 5-yr normal",
            legend=dict(orientation="h", y=-0.25),
        )
        st.plotly_chart(fig_month, width="stretch")

    st.subheader("Cumulative growing degree days by campaign")
    cd = weather_campaign_daily.copy()
    cd = cd[cd["complete"].astype(str).str.lower().isin(["true", "1"])]
    if not cd.empty:
        cd["anchor_date"] = pd.to_datetime(cd["anchor_date"])
        fig_gdd = px.line(
            cd,
            x="anchor_date",
            y="gdd_cum",
            color="campaign",
            labels={"anchor_date": "Campaign calendar (Oct → Apr)", "gdd_cum": "Cumulative GDD₁₀", "campaign": "Campaign"},
            title="Cumulative GDD₁₀ (base 10°C) — complete campaigns 2021/22–2024/25",
        )
        fig_gdd.update_layout(height=380, margin=dict(l=10, r=10, t=55, b=20))
        st.plotly_chart(fig_gdd, width="stretch")
        st.caption("Anchor dates use a common Oct–Apr axis; 2020/21 is omitted because weather starts 2021-01-01.")
    with st.expander("Annual weather table"):
        st.dataframe(weather_annual.sort_values("year"), width="stretch", hide_index=True)

# ---------------------------------------------------------------------------
# Soil & sustainability
# ---------------------------------------------------------------------------

with tabs[4]:
    st.subheader(f"{soil_source_label} soil properties")
    soil_df = soil.sort_values("field_id").copy()
    props = [
        ("avg_om_pct", "Organic matter (%)", "#6a994e"),
        ("avg_ph", "pH", "#457b9d"),
        ("total_aws_inches", "Available water capacity (in)", "#2a9d8f"),
        ("avg_cec", "CEC (cmol(+)/kg)", "#e76f51"),
    ]
    fig_soil = make_subplots(rows=2, cols=2, subplot_titles=[p[1] for p in props])
    for i, (col, label, color) in enumerate(props):
        r, c = i // 2 + 1, i % 2 + 1
        fig_soil.add_trace(
            go.Bar(
                x=soil_df["field_id"],
                y=soil_df[col],
                text=soil_df[col].round(2),
                textposition="outside",
                marker_color=color,
                showlegend=False,
            ),
            row=r,
            col=c,
        )
        fig_soil.update_yaxes(title_text=label, row=r, col=c)
    fig_soil.update_layout(height=520, title="Soil properties by core field (INTA 1:100,000 survey)", margin=dict(l=10, r=10, t=70, b=20))
    fig_soil.update_yaxes(rangemode="tozero")
    st.plotly_chart(fig_soil, width="stretch")
    st.caption(
        "INTA summary rows: " + ", ".join(soil_df["dominant_soil"].dropna().astype(str).unique().tolist())
        + ". All core fields are mapped as moderately well drained with moderate erosion risk; "
        "those two categories are therefore constant in the score."
    )

    s_left, s_right = st.columns([1.05, 1])
    with s_left:
        component_cols = {
            "om_score": f"OM ({SOIL_WEIGHTS['om']:.0%})",
            "ph_score": f"pH ({SOIL_WEIGHTS['ph']:.0%})",
            "awc_score": f"AWC ({SOIL_WEIGHTS['awc']:.0%})",
            "cec_score": f"CEC ({SOIL_WEIGHTS['cec']:.0%})",
            "conservation_score": f"Conservation ({SOIL_WEIGHTS['conservation']:.0%})",
        }
        melt = soil_df.melt(
            id_vars=["field_id", "soil_health_score"],
            value_vars=list(component_cols),
            var_name="component",
            value_name="score",
        )
        melt["component"] = melt["component"].map(component_cols)
        fig_score = px.bar(
            melt,
            x="score",
            y="field_id",
            color="component",
            orientation="h",
            barmode="group",
            labels={"score": "Component score (0–100)", "field_id": "Field", "component": "Component"},
            title="Soil health score components",
        )
        fig_score.update_layout(height=420, margin=dict(l=10, r=10, t=55, b=20), legend=dict(orientation="h", y=-0.18))
        st.plotly_chart(fig_score, width="stretch")
        st.caption(
            "Weighted totals: "
            + ", ".join(f"{r['field_id']} {r['soil_health_score']:.0f}" for _, r in soil_df.sort_values("soil_health_score", ascending=False).iterrows())
            + ". pH score uses absolute optimum 6.8; other components are relative across the core fields."
        )
    with s_right:
        soil_gj = B["soil_polygons"]
        soil_feats = soil_gj.get("features", [])
        if soil_feats:
            sp = pd.DataFrame([f["properties"] for f in soil_feats])
            prop_map = {
                "Organic matter (om_r)": "om_r",
                "pH (ph_r)": "ph_r",
                "Clay % (clay_r)": "clay_r",
                "Sand % (sand_r)": "sand_r",
                "AWC (awc_r)": "awc_r",
            }
            selected_prop_label = st.selectbox("Soil map-unit colour", options=list(prop_map.keys()), index=0, key="soil_prop")
            prop_col = prop_map[selected_prop_label]
            sp_plot = sp.dropna(subset=[prop_col]).copy()
            if not sp_plot.empty:
                sfig = px.choropleth_map(
                    sp_plot,
                    geojson=soil_gj,
                    locations="poly_id",
                    featureidkey="properties.poly_id",
                    color=prop_col,
                    hover_name="muname",
                    hover_data={"field_id": True, "map_unit_share_pct": ":.1f", "drainagecl": True, "mukey": True},
                    color_continuous_scale="YlOrBr",
                    labels={prop_col: selected_prop_label, "field_id": "Field", "map_unit_share_pct": "Field share (%)"},
                    title="INTA soil map units",
                )
                add_field_boundaries(
                    sfig,
                    B["map_fields"],
                    soil_df["field_id"].tolist(),
                    selected_field,
                )
                bounds = (
                    _bounds_for_field_ids(B["map_fields"], [selected_field])
                    if zoom_to_selected
                    else _bounds_for_field_ids(B["map_fields"], soil_df["field_id"].tolist())
                )
                apply_map_view(
                    sfig,
                    bounds=bounds,
                    height=420,
                    width_px=620,
                    margin=dict(l=0, r=0, t=50, b=0),
                )
                st.plotly_chart(sfig, width="stretch")
                st.caption(
                    "INTA 1:100,000 soil map units coloured by the selected property. "
                    "White outlines mark field boundaries and magenta marks the selected field. "
                    f"Basemap: {basemap_label}."
                )
            else:
                st.info("No soil map-unit values for the selected property.")
        else:
            st.info("No soil map polygons in the bundle.")

    st.markdown("---")
    st.subheader(f"INTA soil imagery — {selected_field}")
    field_images = manifest.get("soil_images", {}).get("by_field", {}).get(selected_field, {})

    def _render_soil_image(key: str, caption: str) -> bool:
        rel = field_images.get(key)
        if not rel:
            return False
        path = BUNDLE / rel
        if not path.exists():
            return False
        st.image(str(path), caption=caption, width="stretch")
        return True

    if field_images:
        img_left, img_right = st.columns([1, 1])
        with img_left:
            shown_component = _render_soil_image(
                "component_map",
                f"{selected_field} — predominant soil component (INTA map units over Esri satellite imagery)",
            )
            shown_triangle = _render_soil_image(
                "texture_triangle",
                f"{selected_field} — topsoil texture classes (INTA soil data)",
            )
        with img_right:
            shown_properties = _render_soil_image(
                "soil_properties",
                f"{selected_field} — soil profile summary (INTA data)",
            )
        shown_horizon = _render_soil_image(
            "horizon_detail",
            f"{selected_field} — soil horizon detail and depth profiles (INTA data)",
        )
        if not any((shown_component, shown_triangle, shown_properties, shown_horizon)):
            st.info("No INTA soil imagery files were found for the selected field.")
    else:
        st.info("No INTA soil imagery is present in this bundle for the selected field.")

    st.caption(
        "Source: INTA Cartas de Suelos de Entre Ríos, 1:100,000 "
        "(soil_source = inta_entre_rios_100k). The runtime's `*ssurgo*` filenames and some "
        "legacy schema fields are US-schema-compatible names only: no USDA SSURGO data are "
        "used for these Argentine fields. The figures are copied into the bundle and are "
        "labelled with the source survey."
    )

    with st.expander("Soil health formula & limitations"):
        st.markdown(
            f"""
**Soil Health Score =**
`{SOIL_WEIGHTS['om']:.0%} OM + {SOIL_WEIGHTS['ph']:.0%} pH + {SOIL_WEIGHTS['awc']:.0%} AWC + {SOIL_WEIGHTS['cec']:.0%} CEC + {SOIL_WEIGHTS['conservation']:.0%} conservation`

- Organic matter, AWC and CEC are min-max normalized across the core fields; a constant series returns 50.
- pH is scored against an absolute optimum of 6.8 and falls linearly to 0 at pH 4.8 or 8.8.
- Conservation is the mean of drainage and erosion categorical scores (well 100 / moderately well 70 / somewhat poorly 40 / poorly 10; low erosion 100 / moderate 60 / high 20). All core fields share the same categories in this runtime.
- This is a screening index for field prioritization, not a fertilizer or drainage prescription. INTA soil mapping is 1:100,000 and horizon-averaged.
            """
        )
        st.dataframe(
            soil_df[
                [
                    "field_id",
                    "dominant_soil",
                    "avg_om_pct",
                    "avg_ph",
                    "total_aws_inches",
                    "avg_cec",
                    "avg_clay_pct",
                    "avg_sand_pct",
                    "drainage_class",
                    "erosion_risk",
                    "soil_health_score",
                ]
            ].round(2),
            width="stretch",
            hide_index=True,
        )

    with st.expander("SoilGrids 250 m cross-check (coarser independent grid)"):
        if not B["soilgrids"].empty:
            cross = soil_df.merge(B["soilgrids"], on="field_id", how="left")
            comparisons = [
                ("avg_ph", "sg_ph", "pH"),
                ("avg_clay_pct", "sg_clay_pct", "Clay (%)"),
                ("avg_sand_pct", "sg_sand_pct", "Sand (%)"),
                ("avg_cec", "sg_cec", "CEC (cmol(+)/kg)"),
            ]
            fig_cross = make_subplots(rows=2, cols=2, subplot_titles=[c[2] for c in comparisons])
            for i, (inta_col, sg_col, label) in enumerate(comparisons):
                r, c = i // 2 + 1, i % 2 + 1
                fig_cross.add_trace(
                    go.Bar(x=cross["field_id"], y=cross[inta_col], name="INTA", marker_color="#457b9d", showlegend=(i == 0)),
                    row=r,
                    col=c,
                )
                fig_cross.add_trace(
                    go.Bar(x=cross["field_id"], y=cross[sg_col], name="SoilGrids 0–30 cm", marker_color="#e9c46a", showlegend=(i == 0)),
                    row=r,
                    col=c,
                )
                fig_cross.update_yaxes(title_text=label, row=r, col=c)
            fig_cross.update_layout(barmode="group", height=480, title="INTA vs SoilGrids cross-check", margin=dict(l=10, r=10, t=65, b=20), legend=dict(orientation="h", y=-0.12))
            st.plotly_chart(fig_cross, width="stretch")
            st.caption(
                "SoilGrids values are thickness-weighted 0–30 cm means at 250 m; INTA is a 1:100,000 polygon survey. "
                "Differences are expected and are shown for audit, not to overwrite the INTA values."
            )
            st.dataframe(cross.round(2), width="stretch", hide_index=True)
        else:
            st.info("No SoilGrids stats table was available in the runtime.")

# ---------------------------------------------------------------------------
# Field explorer
# ---------------------------------------------------------------------------

with tabs[5]:
    sel_inv = inv[inv["field_id"] == selected_field].iloc[0]
    sel_rows = fy[fy["field_id"] == selected_field].sort_values("year")
    sel_latest = sel_rows[sel_rows["year"] == year]
    sel_latest_row = sel_latest.iloc[0] if not sel_latest.empty else sel_rows.iloc[-1]

    st.subheader(f"{selected_field} — field detail")
    render_kpi_grid(
        [
            {
                "label": "Area",
                "value": f"{float(sel_inv['area_acres']):,.1f} ac",
                "delta": f"{float(sel_inv['area_ha']):,.1f} ha",
                "tone": "#0f766e",
            },
            {
                "label": "Crop · selected year",
                "value": str(sel_latest_row["dominant_crop"]),
                "delta": f"{float(sel_latest_row['managed_crop_share_pct']):.1f}% managed",
                "tone": "#a16207",
            },
            {
                "label": "Intelligence score",
                "value": f"{float(sel_latest_row['intelligence_score']):.1f} / 100",
                "note": "50% vigor · 30% soil · 20% mgmt",
                "tone": "#4338ca",
            },
            {
                "label": "Soil health",
                "value": f"{float(sel_latest_row['soil_health_score']):.1f} / 100",
                "note": soil_source_label,
                "tone": "#b45309",
            },
        ]
    )

    if bool(sel_inv.get("crop_label_conflict", False)):
        st.warning(
            f"`field.json` crop label is **{sel_inv.get('field_json_crop')}**, while MNC {latest_year} says "
            f"**{sel_inv.get('latest_crop')}**. The MNC composition table is used as the crop evidence."
        )
    if float(sel_latest_row["managed_crop_share_pct"]) < 60:
        st.warning(
            f"{selected_field} has only {sel_latest_row['managed_crop_share_pct']:.1f}% managed crop in {year}; "
            "rotation confidence is low and NDVI includes non-crop vegetation."
        )

    detail_left, detail_right = st.columns([1, 1])
    with detail_left:
        fig_sel = px.line(
            sel_rows,
            x="year",
            y="ndvi_mean",
            markers=True,
            hover_data={"dominant_crop": True, "ndvi_p95": ":.3f", "ndvi_cv": ":.3f"},
            labels={"year": "Crop year", "ndvi_mean": "Mean NDVI", "dominant_crop": "Crop"},
            title=f"{selected_field} NDVI history",
        )
        fig_sel.update_layout(height=300, margin=dict(l=10, r=10, t=55, b=20), yaxis_range=[0, 0.9])
        st.plotly_chart(fig_sel, width="stretch")
    with detail_right:
        sel_soil = soil[soil["field_id"] == selected_field]
        if not sel_soil.empty:
            srow = sel_soil.iloc[0]
            st.markdown(
                f"**Soil — {srow.get('dominant_soil', 'unknown')}**  \n"
                f"OM {srow['avg_om_pct']:.2f}% · pH {srow['avg_ph']:.2f} · "
                f"AWC {srow['total_aws_inches']:.2f} in · CEC {srow['avg_cec']:.1f} · "
                f"clay {srow['avg_clay_pct']:.1f}% · sand {srow['avg_sand_pct']:.1f}%  \n"
                f"Drainage: {srow.get('drainage_class', 'n/a')} · erosion risk: {srow.get('erosion_risk', 'n/a')} · "
                f"soil health {srow['soil_health_score']:.1f}/100"
            )
        rot_row = B["rotation"][B["rotation"]["field_id"] == selected_field]
        if not rot_row.empty:
            rr = rot_row.iloc[0]
            st.markdown(
                f"**Rotation:** {rr.get('rotation_sequence', 'n/a')}  \n"
                f"Diversity {rr.get('crop_diversity', 'n/a')} · confidence {rr.get('rotation_confidence', 'n/a')} · "
                f"predicted next: {rr.get('predicted_next_crop', 'n/a')}"
            )

    st.subheader("Core field comparison table")
    table_cols = [
        "field_id",
        "dominant_crop",
        "managed_crop_share_pct",
        "area_acres",
        "ndvi_mean",
        "ndvi_p95",
        "ndvi_cv",
        "vigor_score",
        "soil_health_score",
        "management_score",
        "intelligence_score",
    ]
    table = fy_year[fy_year["field_id"].isin(core_fields)][table_cols].sort_values("intelligence_score", ascending=False).copy()
    st.dataframe(
        table.round(2),
        width="stretch",
        hide_index=True,
        column_config={
            "field_id": "Field",
            "dominant_crop": "Crop",
            "managed_crop_share_pct": "Managed crop %",
            "area_acres": st.column_config.NumberColumn("Acres", format="%.1f"),
            "ndvi_mean": st.column_config.NumberColumn("NDVI mean", format="%.3f"),
            "ndvi_p95": st.column_config.NumberColumn("NDVI p95", format="%.3f"),
            "ndvi_cv": st.column_config.NumberColumn("NDVI CV", format="%.3f"),
            "vigor_score": st.column_config.NumberColumn("Vigor", format="%.1f"),
            "soil_health_score": st.column_config.NumberColumn("Soil health", format="%.1f"),
            "management_score": st.column_config.NumberColumn("Management", format="%.1f"),
            "intelligence_score": st.column_config.NumberColumn("Intelligence", format="%.1f"),
        },
    )

    with st.expander("Data coverage — all 10 farm fields evaluated, 5 excluded from core analytics"):
        inv_display = inv.copy()
        inv_display["status"] = np.where(inv_display["in_core"], "Core analytical field", inv_display["exclusion_reason"])
        inv_cols = [c for c in ["field_id", "status", "latest_crop", "latest_managed_crop_share_pct", "area_acres", "soil_summary_available", "latest_ndvi_available", "crop_label_conflict"] if c in inv_display.columns]
        st.dataframe(inv_display[inv_cols].round(2), width="stretch", hide_index=True)
        st.markdown(
            """
**Core eligibility rule (applied to all grower fields):**
1. Managed crop share ≥ 50% in the latest MNC/CDL year.
2. Soil survey summary row available in the farm soil table.
3. Latest-year NDVI composite available.
            """
        )
        st.markdown("**Excluded fields:** " + "; ".join(f"`{k}` — {v}" for k, v in manifest.get("excluded_fields", {}).items()))

    with st.expander("Provenance, inputs and caveats"):
        st.markdown(
            f"""
- **Grower / farm:** `{manifest.get('grower_slug')}` / `{manifest.get('farm_slug')}`
- **Skill version:** `{manifest.get('skill_version')}`
- **Crop history:** INTA Mapa Nacional de Cultivos (MNC), source `{manifest.get('crop_source')}`; crop identity comes from MNC, not boundary hints.
- **Soil:** INTA Entre Ríos 1:100,000 survey (`inta_entre_rios_100k`), with SoilGrids 250 m cross-check.
- **Weather:** NASA POWER daily point series, 2021–2025; uniform across fields: **{manifest.get('weather', {}).get('uniform_across_fields')}**.
- **NDVI:** yearly field composites; time series from Sentinel-2 scenes only (Landsat not mixed because of a documented offset in the runtime).
- **Bundle directory:** `{BUNDLE}`

**Caveats**
            """
        )
        for item in manifest.get("data_caveats", []):
            st.markdown(f"- {item}")
        st.caption("Source inputs recorded in `manifest.json`; dashboard code does not download anything.")
