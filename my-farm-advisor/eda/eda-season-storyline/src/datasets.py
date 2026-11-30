"""Runtime discovery and loading for the field-season storyline.

The workflow reads only what the data pipeline already materialises under
``$DATA_PIPELINE_DATA_ROOT/data-pipeline``:

* ``<farm>/fields/<field>/field.json`` — field identity (area, county, state)
* ``<farm>/fields/<field>/weather/daily_weather.csv`` — daily NASA POWER
* ``<farm>/derived/tables/<code>_<year>_cdl.csv`` — USDA CDL crop-year table
* ``<farm>/fields/<field>/satellite/sentinel/<year>/.../*_ndvi.tif`` — scenes

Two rules are enforced here rather than left to convention:

1. **Crop class comes from the CDL table, never from the boundary hint.**  The
   table must declare ``crop_source=cdl``.  An Argentine MNC table (which the
   pipeline writes with a ``*_cdl.csv`` filename for schema compatibility) is
   rejected with a message naming the real source.
2. **Weather is read for the selected field only.**  A field-level dashboard
   does not need the farm rollup, and reading the per-field CSV keeps the
   documented input identical to the one the assignment names.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

#: Weather columns the dashboard consumes.  NASA POWER names, unchanged.
WEATHER_COLUMNS: tuple[str, ...] = (
    "T2M",
    "T2M_MAX",
    "T2M_MIN",
    "PRECTOTCORR",
    "ALLSKY_SFC_SW_DWN",
    "RH2M",
    "WS10M",
)

#: The crop-year source this workflow requires.
REQUIRED_CROP_SOURCE = "cdl"

#: A field-year whose dominant CDL class is below this share is "split" and is
#: flagged (same threshold as the field-comparison EDA).
SPLIT_DOMINANCE_PCT = 60.0

#: Scenes below this share of valid (non-nodata, in-range) pixels are dropped.
MIN_NDVI_VALID_FRACTION = 0.30

_FALLBACK_LABELS = {"il": "Illinois", "ia": "Iowa", "ne": "Nebraska", "ar": "Argentina"}


class DatasetError(RuntimeError):
    """Raised when the runtime tree is missing or inconsistent."""


def pipeline_root() -> Path:
    """``$DATA_PIPELINE_DATA_ROOT/data-pipeline``, resolved and absolute."""
    raw = os.environ.get("DATA_PIPELINE_DATA_ROOT", "~/my-farm-advisor-runtime")
    return Path(raw).expanduser().resolve() / "data-pipeline"


def default_output_root() -> Path:
    """Default artifact root: ``<runtime>/data-pipeline/eda/season-storyline``."""
    return pipeline_root() / "eda" / "season-storyline"


def grower_code(grower_slug: str) -> str:
    """``ia-grower`` -> ``ia``."""
    return str(grower_slug).split("-")[0].lower()


def natural_key(value: object) -> list[object]:
    """Sort ``ia-r2`` before ``ia-r10`` instead of lexicographically."""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", str(value))
    ]


def resolve_farm(grower_slug: str, field_slug: str, farm_slug: str | None = None) -> Path:
    """Return the farm directory that contains ``field_slug``."""
    farms_root = pipeline_root() / "growers" / grower_slug / "farms"
    if not farms_root.exists():
        raise DatasetError(
            f"grower tree not found: {farms_root}; set DATA_PIPELINE_DATA_ROOT"
        )
    candidates = (
        [farms_root / farm_slug] if farm_slug else sorted(farms_root.iterdir())
    )
    for farm_dir in candidates:
        if (farm_dir / "fields" / field_slug / "field.json").exists():
            return farm_dir
    raise DatasetError(
        f"field {field_slug!r} not found under {farms_root}"
        + (f" (farm {farm_slug!r})" if farm_slug else "")
    )


@dataclass
class CropRecord:
    """The dominant CDL class for one field-year."""

    field_id: str
    year: int
    crop_name: str
    crop_code: int | None
    pct: float
    pixel_count: int | None
    crop_source: str | None
    source_table: str

    @property
    def is_split(self) -> bool:
        return self.pct < SPLIT_DOMINANCE_PCT


@dataclass
class FieldData:
    """Everything the storyline needs for one field."""

    grower_slug: str
    farm_slug: str
    field_slug: str
    code: str
    farm_dir: Path
    field_dir: Path
    identity: dict
    weather: pd.DataFrame
    warnings: list[str] = field(default_factory=list)
    _crop_cache: dict[int, CropRecord] = field(default_factory=dict, repr=False)

    @property
    def display_name(self) -> str:
        county = str(self.identity.get("county") or "").strip()
        state = str(self.identity.get("state") or "").strip()
        if county and state:
            return f"{county} County, {state}"
        if state:
            return state
        return _FALLBACK_LABELS.get(self.code, self.code.upper())

    @property
    def crop_table_dir(self) -> Path:
        return self.farm_dir / "derived" / "tables"

    def crop(self, year: int) -> CropRecord:
        """Load and validate the CDL dominant class for ``year``."""
        year = int(year)
        if year in self._crop_cache:
            return self._crop_cache[year]
        path = _crop_table_path(self.crop_table_dir, self.code, year)
        frame = pd.read_csv(path)
        for column in ("field_id", "crop_name"):
            if column not in frame.columns:
                raise DatasetError(f"{path}: CDL table missing column {column!r}")
        if "crop_source" in frame.columns:
            sources = {
                str(value).strip().lower()
                for value in frame["crop_source"].dropna().unique()
            }
            bad = sources - {REQUIRED_CROP_SOURCE}
            if bad:
                raise DatasetError(
                    f"{path}: crop_source is {sorted(bad)}, not "
                    f"{REQUIRED_CROP_SOURCE!r}. This workflow needs a USDA CDL "
                    "table for the crop-year selection; an INTA MNC table "
                    "written with a *_cdl.csv name is not CDL."
                )
        rows = frame.loc[frame["field_id"].astype(str).eq(self.field_slug)]
        if rows.empty:
            raise DatasetError(
                f"{path}: no row for field {self.field_slug!r}; cannot confirm "
                "the CDL crop for the year"
            )
        rows = rows.copy()
        rows["pct"] = pd.to_numeric(
            rows["pct"] if "pct" in rows.columns else pd.Series(0.0, index=rows.index),
            errors="coerce",
        ).fillna(0.0)
        rows = rows.sort_values("pct", ascending=False)
        top = rows.iloc[0]
        code_value = top.get("crop_code")
        pixel_value = top.get("pixel_count")
        record = CropRecord(
            field_id=str(top["field_id"]),
            year=year,
            crop_name=str(top["crop_name"]).strip(),
            crop_code=int(code_value) if pd.notna(code_value) else None,
            pct=float(top["pct"]),
            pixel_count=int(pixel_value) if pd.notna(pixel_value) else None,
            crop_source=str(top.get("crop_source") or "") or None,
            source_table=path.name,
        )
        if record.is_split:
            self.warnings.append(
                f"{year}: dominant CDL class {record.crop_name} holds only "
                f"{record.pct:.1f}% (<{SPLIT_DOMINANCE_PCT:.0f}%); field-year is split"
            )
        self._crop_cache[year] = record
        return record


def _crop_table_path(directory: Path, code: str, year: int) -> Path:
    preferred = directory / f"{code}_{year}_cdl.csv"
    if preferred.exists():
        return preferred
    matches = sorted(directory.glob(f"*_{year}_cdl.csv"))
    if matches:
        return matches[0]
    raise DatasetError(
        f"no CDL table for {year} under {directory} "
        f"(expected {code}_{year}_cdl.csv)"
    )


def load_field(
    grower_slug: str, field_slug: str, farm_slug: str | None = None
) -> FieldData:
    """Load field identity and daily weather, and validate both."""
    farm_dir = resolve_farm(grower_slug, field_slug, farm_slug)
    field_dir = farm_dir / "fields" / field_slug
    identity = json.loads((field_dir / "field.json").read_text(encoding="utf-8"))
    warnings: list[str] = []

    weather_path = field_dir / "weather" / "daily_weather.csv"
    if not weather_path.exists():
        raise DatasetError(f"weather file not found: {weather_path}")
    weather = pd.read_csv(weather_path)
    missing = [c for c in ("date", *WEATHER_COLUMNS) if c not in weather.columns]
    if missing:
        raise DatasetError(f"{weather_path}: missing {', '.join(missing)}")
    weather["date"] = pd.to_datetime(weather["date"], errors="coerce")
    if weather["date"].isna().any():
        raise DatasetError(f"{weather_path}: unparseable dates")
    for column in WEATHER_COLUMNS:
        weather[column] = pd.to_numeric(weather[column], errors="coerce")
    duplicates = int(weather.duplicated(subset=["date"]).sum())
    if duplicates:
        warnings.append(f"{weather_path.name}: dropped {duplicates} duplicate date rows")
        weather = weather.drop_duplicates(subset=["date"], keep="first")
    weather = weather.sort_values("date").reset_index(drop=True)

    expected = int(
        (weather["date"].max() - weather["date"].min()).days + 1
    ) if len(weather) else 0
    if len(weather) and len(weather) != expected:
        warnings.append(
            f"{weather_path.name}: {len(weather)} rows for a {expected}-day span "
            "(calendar gaps present)"
        )

    metadata_path = field_dir / "weather" / "metadata.json"
    if metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            identity.setdefault("weather_source", metadata.get("source", ""))
            identity.setdefault(
                "weather_spatial_scope", metadata.get("spatial_scope", "")
            )
        except (OSError, json.JSONDecodeError):
            warnings.append(f"{metadata_path.name}: unreadable weather metadata")

    return FieldData(
        grower_slug=grower_slug,
        farm_slug=farm_dir.name,
        field_slug=field_slug,
        code=grower_code(grower_slug),
        farm_dir=farm_dir,
        field_dir=field_dir,
        identity=identity,
        weather=weather,
        warnings=warnings,
    )


def weather_coverage(weather: pd.DataFrame) -> pd.DataFrame:
    """One row per calendar year: days present vs days expected."""
    rows = []
    for year, group in weather.groupby(weather["date"].dt.year):
        start = pd.Timestamp(year=int(year), month=1, day=1)
        end = pd.Timestamp(year=int(year), month=12, day=31)
        expected = int((end - start).days + 1)
        rows.append(
            {
                "year": int(year),
                "days_present": int(group["date"].nunique()),
                "days_expected": expected,
                "coverage": round(group["date"].nunique() / expected, 4),
                "first_date": group["date"].min().date().isoformat(),
                "last_date": group["date"].max().date().isoformat(),
            }
        )
    return pd.DataFrame(rows).sort_values("year").reset_index(drop=True)
