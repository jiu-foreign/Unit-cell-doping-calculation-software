#!/usr/bin/env python
"""Build the source + docs distribution zip (without runs/build artifacts).

Creates ``dist/CellDopeEnum_Source_v1.3.0.zip`` containing:

    CellDopeEnum_Source/
        dopenum/  desktop/  webapp/
        run_enum.py  run_desktop.py  run_web.py  run_selfcheck.py
        make_test_inputs.py  start_desktop.bat
        packaging/  tests/  docs/  examples/  outputs/  verification/*.md
        README.md  05_selfcheck_report.md  01_delivery_test_report.md  requirements.txt

Excluded: build/, dist/, dist_portable/, runs/, output run dirs, caches,
verification/tmp/ (large verification evidence stays inside the working repo).

Usage:
    python packaging/build_source_zip.py
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZIP_PATH = ROOT / "dist" / "CellDopeEnum_Source_v1.3.0.zip"

EXCLUDE_DIRS = {
    "build",
    "dist",
    "dist_portable",
    "runs",
    "__pycache__",
    ".pytest_cache",
    "verification/tmp",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo"}


def include(path: Path) -> bool:
    rel = path.relative_to(ROOT).as_posix()
    for excluded in EXCLUDE_DIRS:
        if rel == excluded or rel.startswith(excluded + "/"):
            return False
    if path.suffix.lower() in EXCLUDE_SUFFIXES:
        return False
    return True


def main() -> int:
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and include(p))
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in files:
            zf.write(path, arcname=f"CellDopeEnum_Source/{path.relative_to(ROOT).as_posix()}")
    size = ZIP_PATH.stat().st_size / (1024 * 1024)
    print(f"{len(files)} files -> {ZIP_PATH} ({size:.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
