"""Regression tests for the desktop layout and large-space truncation.

These complement tests/test_desktop.py (widget-level) with:
* the settings pane must have a real width after the window is mapped
  (a maximize-before-sash regression made the whole left panel invisible);
* the engine must fall back to the deterministic class-skeleton output when a
  colour count is astronomically large, instead of raising ENUMERATION_SCALE.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.app import DesktopApp  # noqa: E402


def test_left_settings_panel_visible_after_mapping():
    root = tk.Tk()
    try:
        root.geometry("1240x860")
        app = DesktopApp(root)
        app.pack(fill="both", expand=True)
        for _ in range(6):
            root.update()
        assert app.main_paned.winfo_width() >= 600, "panedwindow not mapped"
        assert app.left_panel.winfo_width() >= 300, (
            "left settings panel collapsed to width "
            f"{app.left_panel.winfo_width()}; users could not enter structure/dopants"
        )
        assert app.left_panel.winfo_ismapped()
        assert app.structure_entry.winfo_ismapped()
        assert app.left_inner.winfo_width() >= 300
        # all four section frames should be inside the scrollable settings pane
        assert len(app.left_inner.winfo_children()) >= 4
    finally:
        root.destroy()


def _run_engine(tmp_path, extra_args):
    out = tmp_path / "out"
    cmd = [
        sys.executable,
        str(ROOT / "run_enum.py"),
        "--structure",
        str(ROOT / "examples" / "input_synthetic"),
        "--supercell",
        "2",
        "2",
        "2",
        "--dopant",
        "Ba2+=8",
        "--max-combinations",
        "1e15",
        "--formats",
        "cif",
        "--out",
        str(out),
        *extra_args,
    ]
    proc = subprocess.run(
        cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    summary_path = out / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else None
    return proc, out, summary


def test_class_skeleton_fallback_for_astronomical_space(tmp_path):
    # C(96, 8) ~ 1.5e11 > 5e6 single-step guard -> class-skeleton fallback.
    proc, out, summary = _run_engine(tmp_path, ["--max-output", "50"])
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert summary is not None and summary["status"] == "ok"
    stats = summary["stats"]
    assert stats["mode"] == "class-skeleton"
    assert stats["truncated"] is True
    assert stats["raw_combinations"] == 132_601_016_340  # C(96, 8)
    # 9 class distributions of 8 Ba over the two Sr classes; v1.3 emits up to
    # three deterministic placements per class vector by default.
    assert stats["output_rows"] == 27
    assert stats["skeleton_variants"] == 3
    assert len(summary["configs"]) == 27
    assert (out / "report.md").is_file()
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "类分布骨架" in report
    # structures are readable and contain 288 atoms (96 Sr total, 8 substituted)
    from pymatgen.core import Structure

    for cfg in summary["configs"][:3]:
        for rel in cfg["files"]:
            path = out / rel
            if path.suffix == ".cif":
                assert len(Structure.from_file(str(path))) == 288


def test_prefix_strategy_still_available(tmp_path):
    proc, out, summary = _run_engine(
        tmp_path, ["--max-output", "10", "--truncation-strategy", "prefix"]
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert summary is not None and summary["status"] == "ok"
    stats = summary["stats"]
    assert stats["mode"] == "prefix"
    assert stats["truncated"] is True
    assert 0 < stats["output_rows"] <= 10
