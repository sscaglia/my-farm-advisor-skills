"""The aligned field-season dashboard.

One figure, four stacked panels on a shared date axis, plus a generated
caption block.  The panels are deliberately plain static matplotlib: the
value is alignment and honest annotation, not chart variety.
"""

from __future__ import annotations

import textwrap
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.gridspec import GridSpec  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from datasets import CropRecord, FieldData  # noqa: E402
from events import EventBook, PANEL_GDD, PANEL_NDVI, PANEL_PRECIP, PANEL_TEMP  # noqa: E402
from weather import ClimateReference, SeasonSummary, GDD_BASE_C  # noqa: E402

CROP_COLORS = {"corn": "#C7861B", "soybeans": "#1F7A4D", "wheat": "#B58B2A"}
INK = "#111827"
MUTED = "#6B7280"
GRID = "#E5E7EB"
NDVI_COLOR = "#1B5E20"
RAIN_COLOR = "#1F6FB2"
TEMP_BAND = "#F4A261"
TEMP_LINE = "#B91C1C"
GDD_COLOR = "#6D28D9"
MEAN_COLOR = "#9CA3AF"
DRY_COLOR = "#D97706"


def _crop_color(name: str) -> str:
    return CROP_COLORS.get(str(name).strip().lower(), "#4B5563")


def _style() -> None:
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
            "font.size": 10.2,
            "axes.titlesize": 12.4,
            "axes.titleweight": "bold",
            "axes.labelsize": 10.2,
            "axes.edgecolor": "#4B5563",
            "axes.linewidth": 0.8,
            "axes.grid": True,
            "grid.color": GRID,
            "grid.linewidth": 0.7,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "legend.frameon": False,
            "xtick.labelsize": 9.6,
            "ytick.labelsize": 9.6,
        }
    )


def _panel_title(ax, text: str, subtitle: str | None = None) -> None:
    ax.set_title(text, loc="left", pad=16 if subtitle else 8)
    if subtitle:
        ax.text(
            0.0,
            1.005,
            subtitle,
            transform=ax.transAxes,
            ha="left",
            va="bottom",
            fontsize=9.3,
            color=MUTED,
        )


def _note(ax, text: str, loc: str = "upper right", size: float = 8.4) -> None:
    x, ha = (0.992, "right") if "right" in loc else (0.008, "left")
    y, va = (0.975, "top") if "upper" in loc else (0.03, "bottom")
    ax.text(
        x,
        y,
        text,
        transform=ax.transAxes,
        ha=ha,
        va=va,
        fontsize=size,
        color=INK,
        bbox=dict(
            boxstyle="round,pad=0.4", facecolor="white", edgecolor=GRID, alpha=0.94
        ),
        zorder=6,
    )


def _month_axis(ax, start: pd.Timestamp, end: pd.Timestamp, labels: bool) -> None:
    ax.set_xlim(start, end)
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%-d %b"))
    ax.xaxis.set_minor_locator(mdates.DayLocator(interval=7))
    ax.grid(axis="x", which="major", color=GRID, lw=0.8)
    ax.grid(axis="x", which="minor", color="#F3F4F6", lw=0.5)
    ax.tick_params(axis="x", which="major", labelsize=9 if labels else 0, pad=5)
    ax.tick_params(axis="x", which="minor", length=0)


def _wrap(text: str, width: int) -> str:
    return "\n".join(textwrap.wrap(text, width=width, break_long_words=False))


def render_dashboard(
    *,
    out: Path,
    field: FieldData,
    crop: CropRecord,
    year: int,
    scenes: pd.DataFrame,
    season: pd.DataFrame,
    summary: SeasonSummary,
    climate: ClimateReference,
    book: EventBook,
    captions: list[str],
    season_start: date,
    season_end: date,
    season_integral_value: float,
    scene_count: int,
    max_gap_days: int | None,
) -> Path:
    _style()
    start = pd.Timestamp(season_start)
    end = pd.Timestamp(season_end)
    crop_color = _crop_color(crop.crop_name)

    fig = plt.figure(figsize=(14.8, 15.2))
    grid = GridSpec(
        5,
        1,
        figure=fig,
        height_ratios=[1.15, 1.0, 1.0, 1.0, 0.70],
        hspace=0.40,
        left=0.075,
        right=0.982,
        top=0.842,
        bottom=0.055,
    )
    axes = [fig.add_subplot(grid[i, 0]) for i in range(4)]
    caption_ax = fig.add_subplot(grid[4, 0])
    caption_ax.axis("off")

    # ---------------------------------------------------------- title block
    area = field.identity.get("area_acres")
    fig.text(
        0.075,
        0.972,
        f"{field.field_slug}  ·  {field.display_name}  ·  {year}",
        fontsize=22,
        fontweight="bold",
        color=INK,
        ha="left",
        va="top",
    )
    chip = fig.text(
        0.075,
        0.933,
        f" {crop.crop_name} ",
        fontsize=12,
        fontweight="bold",
        color="white",
        ha="left",
        va="top",
        bbox=dict(boxstyle="round,pad=0.32", fc=crop_color, ec="none"),
    )
    fig.canvas.draw()
    chip_right = chip.get_window_extent().x1
    chip_right = fig.transFigure.inverted().transform((chip_right, 0))[0]
    detail = (
        f"{crop.pct:.1f}% of field pixels in the USDA CDL"
        f"  ·  {area:,.1f} ac" if area else f"{crop.pct:.1f}% of field pixels in the USDA CDL"
    )
    fig.text(
        chip_right + 0.008,
        0.9295,
        detail,
        fontsize=11.4,
        color="#374151",
        ha="left",
        va="top",
    )
    fig.text(
        0.075,
        0.905,
        f"Growing season {start.strftime('%-d %b')} – {end.strftime('%-d %b %Y')}"
        f" ({summary.days} days)  ·  Sentinel-2 NDVI + NASA POWER daily weather",
        fontsize=11,
        color=MUTED,
        ha="left",
        va="top",
    )
    fig.text(
        0.975,
        0.933,
        "CROP HEALTH & ENVIRONMENTAL ANALYSIS",
        fontsize=9,
        color="#9CA3AF",
        ha="right",
        va="top",
    )

    # ------------------------------------------------------------- 01 NDVI
    ax = axes[0]
    _month_axis(ax, start, end, labels=False)
    ax.set_ylabel("NDVI (field mean)")
    if scenes.empty:
        ax.set_ylim(0.0, 0.95)
    else:
        ax.set_ylim(0.0, min(1.0, max(0.72, float(scenes["ndvi"].max()) + 0.27)))
    if not scenes.empty:
        dates = scenes["scene_date"]
        values = scenes["ndvi"]
        ax.plot(
            dates,
            values,
            color=NDVI_COLOR,
            lw=1.5,
            zorder=3,
            alpha=0.85,
        )
        cloudy = scenes["cloud_cover"] >= 20.0
        ax.scatter(
            dates[~cloudy],
            values[~cloudy],
            s=52,
            facecolor="white",
            edgecolor=NDVI_COLOR,
            linewidth=1.6,
            zorder=4,
        )
        if cloudy.any():
            ax.scatter(
                dates[cloudy],
                values[cloudy],
                s=52,
                facecolor="white",
                edgecolor=DRY_COLOR,
                linewidth=1.8,
                zorder=4,
            )
            _note(
                ax,
                "open amber marker = scene with ≥20% tile cloud",
                loc="lower left",
                size=7.8,
            )

        peak = book.get("ndvi_peak")
        if peak:
            peak_date = pd.Timestamp(peak["date"])
            peak_value = float(peak["value"])
            ax.scatter(
                [peak_date], [peak_value], s=90, color=NDVI_COLOR, zorder=5
            )
            ax.annotate(
                f"peak {peak_value:.2f} · {peak_date.strftime('%-d %b')}",
                xy=(peak_date, peak_value),
                xytext=(peak_date - pd.Timedelta(days=52), min(peak_value + 0.17, 0.90)),
                fontsize=9.6,
                color=NDVI_COLOR,
                fontweight="bold",
                arrowprops=dict(arrowstyle="-", color=NDVI_COLOR, lw=0.9),
                bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.9),
                zorder=7,
            )
    integral = (
        f" · accumulation {season_integral_value:,.0f} NDVI·days"
        if np.isfinite(season_integral_value)
        else ""
    )
    gap_text = f" · max gap {max_gap_days} days" if max_gap_days else ""
    _panel_title(
        ax,
        f"{PANEL_NDVI} — Sentinel-2 field mean",
        f"{scene_count} clear scenes{gap_text}{integral}",
    )

    # ------------------------------------------------------ 02 Precipitation
    ax = axes[1]
    _month_axis(ax, start, end, labels=False)
    ax.set_ylabel("Daily precipitation (mm)")
    _panel_title(
        ax,
        f"{PANEL_PRECIP} — daily totals",
        f"season {summary.precip_total_mm:,.0f} mm · "
        f"{climate.years[0]}–{climate.years[-1]} mean {climate.mean_precip_mm:,.0f} mm · "
        f"{summary.wet_days} wet days",
    )
    rain = season["PRECTOTCORR"].fillna(0.0)
    top = float(rain.max()) if len(rain) else 0.0
    y_top = max(30.0, top * 1.30)
    ax.set_ylim(0, y_top)
    ax.bar(season["date"], rain, width=0.9, color=RAIN_COLOR, linewidth=0, zorder=2)
    ax.axhline(25, color=MUTED, lw=0.9, ls=(0, (4, 3)), zorder=1)
    ax.text(
        end - pd.Timedelta(days=3),
        25.8,
        "25 mm",
        ha="right",
        va="bottom",
        fontsize=8.2,
        color=MUTED,
    )
    dry = book.get("dry_spell")
    if dry:
        dry_start = pd.Timestamp(dry["date"])
        dry_end = pd.Timestamp(dry["end_date"])
        ax.axvspan(dry_start, dry_end, color=DRY_COLOR, alpha=0.10, zorder=0)
        ax.text(
            dry_start + (dry_end - dry_start) / 2,
            y_top * 0.72,
            f"{dry['value']}-day dry spell",
            ha="center",
            va="center",
            fontsize=9.0,
            color=DRY_COLOR,
            bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.9),
            zorder=5,
        )
    rain_event = book.get("rain_max")
    if rain_event:
        rain_date = pd.Timestamp(rain_event["date"])
        value = float(rain_event["value"])
        # Keep the callout inside the axes: a late-season peak flips the label
        # to the left instead of running past the right spine.
        offset = pd.Timedelta(days=18)
        label_x = rain_date + offset
        if label_x > end - pd.Timedelta(days=50):
            label_x = rain_date - offset
        ax.annotate(
            f"{value:.1f} mm · {rain_date.strftime('%-d %b')}",
            xy=(rain_date, value),
            xytext=(label_x, min(value + max(6.0, top * 0.22), y_top * 0.90)),
            ha="center",
            fontsize=9.6,
            color=RAIN_COLOR,
            fontweight="bold",
            arrowprops=dict(arrowstyle="-", color=RAIN_COLOR, lw=0.9),
            bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.9),
            zorder=7,
        )

    # -------------------------------------------------------- 03 Temperature
    ax = axes[2]
    _month_axis(ax, start, end, labels=False)
    ax.set_ylabel("Temperature (°C)")
    frost = book.get("frost")
    _panel_title(
        ax,
        f"{PANEL_TEMP} — daily mean with max/min extremes",
        f"{summary.heat_days} days ≥32 °C · hottest "
        f"{summary.hottest_tmax_c:.1f} °C on {pd.Timestamp(summary.hottest_date).strftime('%-d %b')}"
        + (f" · {summary.frost_days} frost days" if frost else ""),
    )
    ax.fill_between(
        season["date"],
        season["T2M_MIN"],
        season["T2M_MAX"],
        color=TEMP_BAND,
        alpha=0.30,
        linewidth=0,
        label="daily min–max",
        zorder=2,
    )
    ax.plot(
        season["date"],
        season["T2M"],
        color=TEMP_LINE,
        lw=1.1,
        label="daily mean",
        zorder=3,
    )
    ax.axhline(0, color="#1D4ED8", lw=0.9, ls=(0, (4, 3)), zorder=1)
    ax.axhline(32, color=TEMP_LINE, lw=0.9, ls=(0, (1, 2)), zorder=1)
    ax.set_ylim(min(float(season["T2M_MIN"].min()) - 2, -3), 41)
    ax.text(
        end - pd.Timedelta(days=3),
        0.9,
        "0 °C",
        ha="right",
        fontsize=8.2,
        color="#1D4ED8",
        bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="none", alpha=0.85),
        zorder=6,
    )
    ax.text(
        end - pd.Timedelta(days=3),
        32.9,
        "32 °C heat",
        ha="right",
        fontsize=8.2,
        color=TEMP_LINE,
        bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="none", alpha=0.85),
        zorder=6,
    )
    hot = book.get("heat")
    if hot:
        # The hottest day is named in the panel subtitle, so the curve only
        # needs a marker: a labelled arrow here would sit on the min–max band.
        hot_date = pd.Timestamp(hot["date"])
        ax.scatter(
            [hot_date],
            [summary.hottest_tmax_c],
            s=40,
            color=TEMP_LINE,
            edgecolor="white",
            linewidth=1.2,
            zorder=5,
        )
    ax.legend(
        loc="lower left",
        ncol=2,
        fontsize=8.8,
        handlelength=2.2,
        frameon=True,
        facecolor="white",
        framealpha=0.9,
        edgecolor="none",
    )

    # --------------------------------------------------------- 04 Cumulative
    ax = axes[3]
    _month_axis(ax, start, end, labels=True)
    ax.set_ylabel(f"Cumulative GDD (base {GDD_BASE_C:.0f} °C)")
    _panel_title(
        ax,
        f"{PANEL_GDD} — base {GDD_BASE_C:.0f} °C, mean-T method",
        f"season {summary.gdd_total:,.0f} GDD₁₀ · "
        f"{climate.years[0]}–{climate.years[-1]} mean {climate.mean_gdd_total:,.0f}",
    )
    ax.plot(
        season["date"],
        season["cumulative_gdd"],
        color=GDD_COLOR,
        lw=2.0,
        label=str(year),
        zorder=3,
    )
    if not climate.mean_cumulative_gdd.empty:
        mean = climate.mean_cumulative_gdd.copy()
        mean["date"] = pd.to_datetime(f"{year}-" + mean["month_day"], errors="coerce")
        mean = mean.dropna(subset=["date"])
        mean = mean.loc[mean["date"].between(start, end)]
        ax.plot(
            mean["date"],
            mean["mean_cumulative_gdd"],
            color=MEAN_COLOR,
            lw=1.6,
            ls=(0, (5, 3)),
            label=f"{climate.years[0]}–{climate.years[-1]} mean",
            zorder=2,
        )
    for target, iso in sorted(summary.gdd_milestones.items()):
        hit = pd.Timestamp(iso)
        ax.scatter([hit], [target], s=34, color="white", edgecolor=GDD_COLOR,
                   linewidth=1.4, zorder=4)
        if target == 1000:
            ax.annotate(
                f"1,000 GDD₁₀ · {hit.strftime('%-d %b')}",
                xy=(hit, target),
                xytext=(hit + pd.Timedelta(days=14), target - 120),
                fontsize=9.0,
                color=GDD_COLOR,
                arrowprops=dict(arrowstyle="-", color=GDD_COLOR, lw=0.8),
                bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="none", alpha=0.88),
                zorder=6,
            )
    ax.set_ylim(0, max(summary.gdd_total, climate.mean_gdd_total) * 1.10)
    ax.legend(loc="upper left", fontsize=9.2, handlelength=2.4)

    # ------------------------------------------------------------ captions
    caption_ax.add_patch(
        Rectangle(
            (0, 0),
            1,
            1,
            transform=caption_ax.transAxes,
            facecolor="#F9FAFB",
            edgecolor=GRID,
            linewidth=0.9,
            zorder=0,
        )
    )
    caption_ax.text(
        0.014,
        0.94,
        "What the panels show",
        transform=caption_ax.transAxes,
        fontsize=11.2,
        fontweight="bold",
        color=INK,
        va="top",
    )
    block = "\n".join(
        textwrap.fill(
            line,
            width=152,
            initial_indent="• ",
            subsequent_indent="   ",
            break_long_words=False,
        )
        for line in captions[:4]
    )
    caption_ax.text(
        0.014,
        0.76,
        block,
        transform=caption_ax.transAxes,
        fontsize=10.2,
        color="#1F2937",
        va="top",
        linespacing=1.55,
    )
    footer = (
        "NDVI: Sentinel-2 L2A field mean, polygon-masked; scenes with <30% valid "
        "pixels are dropped and the line interpolates between observations. "
        "Weather: NASA POWER daily series for the field. Crop: USDA CDL dominant "
        f"class. GDD base {GDD_BASE_C:.0f} °C using daily mean T2M."
    )
    fig.text(
        0.075,
        0.018,
        _wrap(footer, 196),
        fontsize=7.9,
        color=MUTED,
        ha="left",
        va="bottom",
        linespacing=1.35,
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=170, bbox_inches="tight", pad_inches=0.14)
    plt.close(fig)
    return out
