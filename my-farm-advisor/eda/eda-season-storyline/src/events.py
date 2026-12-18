"""Deterministic event detection and generated captions.

Every caption is a template filled from the event table, so the sentence and
the plotted number cannot disagree.  Nothing here predicts yield or assigns a
cause: an event says *what changed, when, and in which panel*.

Panel tags:

* ``01 NDVI`` — Sentinel-2 field mean
* ``02 Precipitation`` — daily totals
* ``03 Temperature`` — daily mean with max/min extremes
* ``04 Cumulative GDD`` — GDD base 10 °C, mean-T method
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from weather import ClimateReference, SeasonSummary, WET_DAY_MM

PANEL_NDVI = "01 NDVI"
PANEL_PRECIP = "02 Precipitation"
PANEL_TEMP = "03 Temperature"
PANEL_GDD = "04 Cumulative GDD"


def _ndvi(value: float) -> str:
    return f"{value:.2f}"


def _mm(value: float) -> str:
    return f"{value:.0f}" if abs(value) >= 10 else f"{value:.1f}"


def _signed(value: float, digits: int = 0) -> str:
    text = f"{abs(value):,.{digits}f}"
    return f"+{text}" if value >= 0 else f"−{text}"


def _day(iso: str) -> str:
    return pd.Timestamp(iso).strftime("%-d %b")


def _celsius(value: float) -> str:
    """One minus glyph everywhere: U+2212, never a hyphen."""
    return f"{value:.1f}".replace("-", "\u2212")


def _gdd_on(frame: pd.DataFrame, iso: str) -> float | None:
    hits = frame.loc[frame["date"] <= pd.Timestamp(iso), "cumulative_gdd"]
    return float(hits.iloc[-1]) if not hits.empty else None


@dataclass
class EventBook:
    events: list[dict] = field(default_factory=list)
    captions: list[str] = field(default_factory=list)

    def get(self, code: str) -> dict | None:
        for event in self.events:
            if event["code"] == code:
                return event
        return None


def build(
    year: int,
    crop_name: str,
    scenes: pd.DataFrame,
    summary: SeasonSummary,
    climate: ClimateReference,
    season_frame: pd.DataFrame,
    ndvi_peak: dict | None,
    green_up: dict | None,
    drop: dict | None,
    season_integral: float,
    gaps: dict,
) -> EventBook:
    book = EventBook()
    year = int(year)

    def add(code, panel, date, value, unit, text, end_date="", **extra):
        book.events.append(
            {
                "year": year,
                "code": code,
                "panel": panel,
                "date": date,
                "end_date": end_date,
                "value": value,
                "unit": unit,
                "detail": text,
                **extra,
            }
        )

    # ---------------------------------------------------------------- NDVI
    if ndvi_peak:
        gdd_at_peak = _gdd_on(season_frame, ndvi_peak["date"])
        accel = (
            f" at {gdd_at_peak:,.0f} GDD₁₀" if gdd_at_peak is not None else ""
        )
        add(
            "ndvi_peak",
            PANEL_NDVI,
            ndvi_peak["date"],
            round(ndvi_peak["ndvi"], 2),
            "NDVI",
            f"NDVI peaked at {_ndvi(ndvi_peak['ndvi'])} on {_day(ndvi_peak['date'])}"
            f"{accel}.",
        )
    if green_up:
        add(
            "ndvi_green_up",
            PANEL_NDVI,
            green_up["start"],
            round(green_up["delta"], 2),
            "NDVI change",
            f"NDVI rose {_ndvi(green_up['start_ndvi'])} → "
            f"{_ndvi(green_up['end_ndvi'])} between {_day(green_up['start'])} and "
            f"{_day(green_up['end'])}.",
            end_date=green_up["end"],
            start_ndvi=round(green_up["start_ndvi"], 2),
            end_ndvi=round(green_up["end_ndvi"], 2),
        )
    if drop:
        add(
            "ndvi_drop",
            PANEL_NDVI,
            drop["start"],
            round(drop["delta"], 2),
            "NDVI change",
            f"NDVI fell {_ndvi(drop['start_ndvi'])} → "
            f"{_ndvi(drop['end_ndvi'])} between {_day(drop['start'])} and "
            f"{_day(drop['end'])}.",
            end_date=drop["end"],
            start_ndvi=round(drop["start_ndvi"], 2),
            end_ndvi=round(drop["end_ndvi"], 2),
        )
    if gaps.get("scene_count") is not None:
        add(
            "ndvi_scenes",
            PANEL_NDVI,
            summary.start,
            gaps["scene_count"],
            "scenes",
            f"{gaps['scene_count']} clear Sentinel-2 scenes in the season"
            + (
                f", longest gap {gaps['max_gap_days']} days."
                if gaps.get("max_gap_days")
                else "."
            ),
        )

    # -------------------------------------------------------- Precipitation
    if summary.max_day_rain_mm >= WET_DAY_MM:
        add(
            "rain_max",
            PANEL_PRECIP,
            summary.max_day_rain_date,
            summary.max_day_rain_mm,
            "mm",
            f"Heaviest rain {summary.max_day_rain_mm:.1f} mm on "
            f"{_day(summary.max_day_rain_date)}.",
        )
    delta_precip = summary.precip_total_mm - climate.mean_precip_mm
    add(
        "rain_total",
        PANEL_PRECIP,
        summary.end,
        summary.precip_total_mm,
        "mm",
        f"Season rainfall {summary.precip_total_mm:,.0f} mm vs "
        f"{climate.mean_precip_mm:,.0f} mm in the {climate.years[0]}–"
        f"{climate.years[-1]} mean ({_signed(delta_precip)} mm).",
    )
    if summary.dry_spell:
        add(
            "dry_spell",
            PANEL_PRECIP,
            summary.dry_spell["start"],
            summary.dry_spell["days"],
            "days",
            f"{summary.dry_spell['days']} days with <1 mm from "
            f"{_day(summary.dry_spell['start'])} to "
            f"{_day(summary.dry_spell['end'])}.",
            end_date=summary.dry_spell["end"],
        )

    # ---------------------------------------------------------- Temperature
    if summary.heat_days:
        add(
            "heat",
            PANEL_TEMP,
            summary.hottest_date,
            summary.heat_days,
            "days >= 32 C",
            f"{summary.heat_days} days reached 32 °C; hottest "
            f"{summary.hottest_tmax_c:.1f} °C on {_day(summary.hottest_date)}.",
        )
    spring = summary.last_spring_frost
    autumn = summary.first_autumn_frost
    if spring or autumn:
        parts = []
        if spring:
            parts.append(
                f"last spring frost {_day(spring['date'])} "
                f"({_celsius(spring['tmin_c'])} °C)"
            )
        if autumn:
            parts.append(
                f"first autumn frost {_day(autumn['date'])} "
                f"({_celsius(autumn['tmin_c'])} °C)"
            )
        reference = autumn or spring
        add(
            "frost",
            PANEL_TEMP,
            reference["date"],
            summary.frost_days,
            "frost days",
            "Frost: " + "; ".join(parts) + ".",
        )

    # ---------------------------------------------------------------- GDD
    delta_gdd = summary.gdd_total - climate.mean_gdd_total
    add(
        "gdd_total",
        PANEL_GDD,
        summary.end,
        summary.gdd_total,
        "GDD10",
        f"{summary.gdd_total:,.0f} GDD₁₀ vs {climate.mean_gdd_total:,.0f} in the "
        f"{climate.years[0]}–{climate.years[-1]} mean ({_signed(delta_gdd)}).",
    )
    for target, iso in sorted(summary.gdd_milestones.items()):
        add(
            f"gdd_{target}",
            PANEL_GDD,
            iso,
            target,
            "GDD10",
            f"{target:,} GDD₁₀ reached {_day(iso)}.",
        )

    book.captions = _captions(book, summary, climate, crop_name)
    return book


def _captions(
    book: EventBook,
    summary: SeasonSummary,
    climate: ClimateReference,
    crop_name: str,
) -> list[str]:
    """One short sentence per panel, each tied to the plotted numbers."""
    captions: list[str] = []

    ndvi = [book.get(code) for code in ("ndvi_peak", "ndvi_green_up")]
    ndvi = [event for event in ndvi if event]
    if ndvi:
        lead = " · ".join(event["detail"].rstrip(".") for event in ndvi)
        captions.append(f"{PANEL_NDVI} — {lead}.")
    elif book.get("ndvi_scenes"):
        captions.append(f"{PANEL_NDVI} — {book.get('ndvi_scenes')['detail']}")

    rain = book.get("rain_max")
    total = book.get("rain_total")
    dry = book.get("dry_spell")
    precip_parts = [
        event["detail"] for event in (rain, total, dry) if event
    ]
    if precip_parts:
        captions.append(f"{PANEL_PRECIP} — {' '.join(precip_parts)}")

    heat = book.get("heat")
    frost = book.get("frost")
    if heat or frost:
        text = " ".join(event["detail"] for event in (heat, frost) if event)
        captions.append(f"{PANEL_TEMP} — {text}")

    gdd = book.get("gdd_total")
    if gdd:
        milestone = summary.gdd_milestones.get(1000)
        suffix = (
            f" 1,000 GDD₁₀ reached {_day(milestone)}." if milestone else ""
        )
        captions.append(f"{PANEL_GDD} — {gdd['detail']}{suffix}")

    return captions
