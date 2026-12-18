#!/usr/bin/env python3
"""Runtime entrypoint for the field-season storyline subskill.

Thin by design: resolve the skill source directory, then hand every argument
to ``eda-season-storyline/src/cli.py``.  The reusable logic lives in the skill
tree; this wrapper keeps one command surface next to the other
``src/scripts/eda`` entrypoints.

Run:

    export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime
    cd "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/src"
    .venv/bin/python scripts/eda/run_season_storyline.py \
        --grower ia-grower --field ia-r3 --years 2021 2022 2023 2024 2025
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from reporting_bootstrap import ensure_skill_path  # noqa: E402

SKILL_NAME = "eda-season-storyline"


def main(argv: list[str] | None = None) -> int:
    ensure_skill_path(SKILL_NAME)
    from cli import main as run  # noqa: PLC0415 — after sys.path setup

    return run(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
