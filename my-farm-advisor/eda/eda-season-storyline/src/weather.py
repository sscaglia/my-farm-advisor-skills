"""Seasonal weather metrics for one field-year.

Definitions are fixed here so the panel, the caption and the README cannot
drift apart:

* **GDD base 10 °C** — ``sum(max(T2M - 10, 0))`` over the season, where ``T2M``
  is the daily *mean* (the existing field-comparison EDA uses the same
  definition; the max/min average would give a slightly larger number).
* **Wet day** — ``PRECTOTCORR >= 1 mm``.
* **Heavy-rain day** — ``PRECTOTCORR >= 25 mm`` (a chart rule, not an agronomic
  threshold).
* **Heat day** — ``T2M_MAX >= 32 °C``; soybeans and corn both slow above this.
* **Frost day** — ``T2M_MIN <= 0 °C``.
* **Dry spell** — a run of consecutive days with ``PRECTOTCORR < 1 mm``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

GDD_BASE_C = 10.0
HEAT_THRESHOLD_C = 32.0
FROST_THRESHOLD_C = 0.0
WET_DAY_MM = 1.0
HEAVY_RAIN_MM = 25.0
MIN_DRY_SPELL_DAYS = 14
GDD_MILESTONES: tuple[int, ...] = (500, 1000, 1500)


@dataclass
class SeasonSummary:
    start: str
    end: str
    days: int
    missing_days: int
    precip_total_mm: float
    wet_days: int
    heavy_rain_days: int
    max_day_rain_mm: float
    max_day_rain_date: str
    heat_days: int
    hottest_tmax_c: float
    hottest_date: str
    frost_days: int
    first_frost: dict | None
    last_frost: dict | None
    last_spring_frost: dict | None
    first_autumn_frost: dict | None
    dry_spell: dict | None
    gdd_total: float
    gdd_milestones: dict[int, str] = field(default_factory=dict)
    tmax_max_c: float = float("nan")
    tmin_min_c: float = float("nan")
    mean_t2m_c: float = float("nan")
    wet_day_share: float = float("nan")


def season_slice(
    weather: pd.DataFrame, year: int, start_md: tuple[int, int], end_md: tuple[int, int]
) -> pd.DataFrame:
    start = pd.Timestamp(year=int(year), month=start_md[0], day=start_md[1])
    end = pd.Timestamp(year=int(year), month=end_md[0], day=end_md[1])
    frame = weather.loc[weather["date"].between(start, end)].copy()
    frame = frame.sort_values("date").reset_index(drop=True)
    frame["gdd"] = (frame["T2M"] - GDD_BASE_C).clip(lower=0.0)
    frame["cumulative_gdd"] = frame["gdd"].cumsum()
    return frame


def longest_dry_spell(frame: pd.DataFrame) -> dict | None:
    """Longest run of days below ``WET_DAY_MM``; NaN breaks a run."""
    best: dict | None = None
    ordered = frame.reset_index(drop=True)
    start = None
    for index, row in ordered.iterrows():
        dry = bool(np.isfinite(row["PRECTOTCORR"]) and row["PRECTOTCORR"] < WET_DAY_MM)
        if dry and start is None:
            start = index
        if (not dry or index == len(ordered) - 1) and start is not None:
            end = index if dry else index - 1
            days = end - start + 1
            if best is None or days > best["days"]:
                best = {
                    "start": ordered.loc[start, "date"].date().isoformat(),
                    "end": ordered.loc[end, "date"].date().isoformat(),
                    "days": int(days),
                }
            start = None
    if best is None or best["days"] < MIN_DRY_SPELL_DAYS:
        return None
    return best


def summarize(frame: pd.DataFrame) -> SeasonSummary:
    if frame.empty:
        raise ValueError("cannot summarise an empty season window")
    precip = frame["PRECTOTCORR"]
    wet = frame.loc[precip >= WET_DAY_MM]
    max_index = precip.idxmax()
    gdd_total = float(frame["gdd"].sum())
    milestones: dict[int, str] = {}
    for target in GDD_MILESTONES:
        hits = frame.loc[frame["cumulative_gdd"] >= target, "date"]
        if not hits.empty:
            milestones[target] = hits.iloc[0].date().isoformat()

    frost = frame.loc[frame["T2M_MIN"] <= FROST_THRESHOLD_C]
    frost_rows = [
        {
            "date": row["date"].date().isoformat(),
            "tmin_c": round(float(row["T2M_MIN"]), 1),
        }
        for _, row in frost.iterrows()
    ]
    spring_frost = [row for row in frost_rows if row["date"][5:7] <= "06"]
    autumn_frost = [row for row in frost_rows if row["date"][5:7] >= "08"]
    hot = frame.loc[frame["T2M_MAX"] >= HEAT_THRESHOLD_C]
    hottest_index = frame["T2M_MAX"].idxmax()

    expected = int((frame["date"].max() - frame["date"].min()).days + 1)
    return SeasonSummary(
        start=frame["date"].min().date().isoformat(),
        end=frame["date"].max().date().isoformat(),
        days=int(len(frame)),
        missing_days=max(0, expected - int(len(frame))),
        precip_total_mm=round(float(precip.sum()), 1),
        wet_days=int(len(wet)),
        heavy_rain_days=int((precip >= HEAVY_RAIN_MM).sum()),
        max_day_rain_mm=round(float(precip.loc[max_index]), 1),
        max_day_rain_date=frame.loc[max_index, "date"].date().isoformat(),
        heat_days=int(len(hot)),
        hottest_tmax_c=round(float(frame.loc[hottest_index, "T2M_MAX"]), 1),
        hottest_date=frame.loc[hottest_index, "date"].date().isoformat(),
        frost_days=int(len(frost)),
        first_frost=frost_rows[0] if frost_rows else None,
        last_frost=frost_rows[-1] if frost_rows else None,
        last_spring_frost=spring_frost[-1] if spring_frost else None,
        first_autumn_frost=autumn_frost[0] if autumn_frost else None,
        dry_spell=longest_dry_spell(frame),
        gdd_total=round(gdd_total, 1),
        gdd_milestones=milestones,
        tmax_max_c=round(float(frame["T2M_MAX"].max()), 1),
        tmin_min_c=round(float(frame["T2M_MIN"].min()), 1),
        mean_t2m_c=round(float(frame["T2M"].mean()), 1),
        wet_day_share=round(len(wet) / len(frame), 3),
    )


@dataclass
class ClimateReference:
    """Same-field, same-window context across the years in the runtime."""

    years: list[int]
    per_year: pd.DataFrame
    mean_precip_mm: float
    mean_gdd_total: float
    mean_cumulative_gdd: pd.DataFrame
    precipitation_min: float = float("nan")
    precipitation_max: float = float("nan")


def climate_reference(
    weather: pd.DataFrame,
    years: list[int],
    start_md: tuple[int, int],
    end_md: tuple[int, int],
) -> ClimateReference:
    rows = []
    curves: dict[int, pd.DataFrame] = {}
    for year in years:
        frame = season_slice(weather, year, start_md, end_md)
        if frame.empty:
            continue
        summary = summarize(frame)
        rows.append(
            {
                "year": int(year),
                "precip_total_mm": summary.precip_total_mm,
                "gdd_total": summary.gdd_total,
                "heat_days": summary.heat_days,
                "frost_days": summary.frost_days,
                "wet_days": summary.wet_days,
                "max_day_rain_mm": summary.max_day_rain_mm,
                "days": summary.days,
            }
        )
        curve = frame[["date", "cumulative_gdd"]].copy()
        # Align by month-day so the leap-year February does not shift the
        # Apr-Oct window; the window itself is the same calendar range.
        curve["month_day"] = curve["date"].dt.strftime("%m-%d")
        curves[int(year)] = curve.set_index("month_day")["cumulative_gdd"]

    per_year = pd.DataFrame(rows).sort_values("year").reset_index(drop=True)
    if per_year.empty:
        return ClimateReference([], per_year, float("nan"), float("nan"), pd.DataFrame())
    mean_curve = pd.concat(curves, axis=1).mean(axis=1).rename("mean_cumulative_gdd")
    mean_frame = mean_curve.reset_index()
    mean_frame.columns = ["month_day", "mean_cumulative_gdd"]
    return ClimateReference(
        years=[int(y) for y in per_year["year"]],
        per_year=per_year,
        mean_precip_mm=round(float(per_year["precip_total_mm"].mean()), 1),
        mean_gdd_total=round(float(per_year["gdd_total"].mean()), 1),
        mean_cumulative_gdd=mean_frame,
        precipitation_min=float(per_year["precip_total_mm"].min()),
        precipitation_max=float(per_year["precip_total_mm"].max()),
    )
