#!/usr/bin/env python3
"""Runtime entrypoint for the row-crop intelligence dashboard subskill.

Thin by design: resolve the skill source directory, then hand every argument
to ``dashboard/row-crop-intelligence/src/cli.py``.

Run:

    export DATA_PIPELINE_DATA_ROOT=~/my-farm-advisor-runtime
    cd "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/src"
    .venv/bin/python scripts/dashboard/run_row_crop_dashboard.py \
        --grower ar-grower --farm ar-farm
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from reporting_bootstrap import ensure_skill_path  # noqa: E402

SKILL_NAME = "row-crop-intelligence"


def main(argv: list[str] | None = None) -> int:
    ensure_skill_path(SKILL_NAME)
    from cli import main as run  # noqa: PLC0415 — after sys.path setup

    return run(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
