"""CLI entrypoint for the row-crop intelligence dashboard skill.

Builds the compact dashboard bundle from the runtime, then (unless
``--build-only`` is passed) launches the Streamlit application.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from build_bundle import build_bundle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build and launch the reusable row-crop intelligence dashboard"
    )
    parser.add_argument("--grower", required=True, help="Grower slug, e.g. ar-grower")
    parser.add_argument("--farm", default=None, help="Farm slug; defaults to the first farm")
    parser.add_argument("--out", default=None, help="Optional bundle output directory")
    parser.add_argument(
        "--build-only",
        action="store_true",
        help="Only build the compact bundle and do not launch Streamlit",
    )
    parser.add_argument("--port", type=int, default=8501, help="Streamlit port (default 8501)")
    parser.add_argument(
        "--address",
        default="localhost",
        help="Streamlit bind address (use 0.0.0.0 to expose on a VPS)",
    )
    args = parser.parse_args(argv)

    manifest = build_bundle(
        args.grower,
        args.farm,
        Path(args.out).expanduser().resolve() if args.out else None,
    )
    print(f"Built {manifest['skill']} bundle at {manifest['bundle_dir']}")
    print(f"Core fields ({len(manifest['core_fields'])}): {', '.join(manifest['core_fields'])}")
    excluded = manifest.get("excluded_fields", {})
    if excluded:
        print("Excluded fields:")
        for fid, reason in excluded.items():
            print(f"  {fid}: {reason}")
    if args.build_only:
        return 0

    app_path = Path(__file__).resolve().parent / "app.py"
    env = os.environ.copy()
    env["ROW_CROP_DASHBOARD_BUNDLE"] = str(manifest["bundle_dir"])
    env.setdefault("DATA_PIPELINE_DATA_ROOT", str(Path(manifest["runtime_root"]).parent))
    cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(app_path),
        "--server.port",
        str(args.port),
        "--server.address",
        str(args.address),
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
    ]
    print(f"Launching Streamlit at http://{args.address}:{args.port}")
    return subprocess.call(cmd, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
