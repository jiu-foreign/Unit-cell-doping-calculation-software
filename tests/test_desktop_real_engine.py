"""End-to-end desktop-GUI tests using the REAL engine (not the stub).

These are slower but verify the actual user path: form -> argv -> engine
subprocess -> summary.json -> result tabs.  The second test reproduces the
user's real task (ICSD-18151 CIF, 1x3x2 supercell, 1 Eu3+ + 8 Ba2+) through the
GUI with default limits; the engine must fall back to class-skeleton output.
"""

from __future__ import annotations

import json
import sys
import time
import tkinter as tk
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.app import DesktopApp  # noqa: E402

REAL_CIF = Path(r"D:\桌面\ICSD-18151-Sr3SiO5.cif")


class SilentDialogs:
    def showerror(self, *_a, **_k):
        return "ok"

    def showinfo(self, *_a, **_k):
        return "ok"

    def askyesno(self, *_a, **_k):
        return False


@pytest.fixture
def root():
    r = tk.Tk()
    r.withdraw()
    try:
        yield r
    finally:
        try:
            r.destroy()
        except tk.TclError:
            pass


def wait_until(predicate, root, timeout=60.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        root.update()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def make_app(root, engine_cmd=None):
    app = DesktopApp(
        root,
        engine_cmd=engine_cmd,
        ask_overwrite=lambda _p: False,
        messagebox_module=SilentDialogs(),
    )
    app.pack(fill="both", expand=True)
    for _ in range(3):
        root.update()
    return app


def _set_two_rows(app, first, second):
    rows = app._dopant_rows
    assert len(rows) == 2
    for row, (el, val, value) in zip(rows, (first, second)):
        row["element_var"].set(el)
        row["valence_var"].set(val)
        row["value_var"].set(value)
        row["unit_var"].set("个数")


def test_gui_real_engine_synthetic(root, tmp_path):
    app = make_app(root)
    try:
        app.set_structure(str(ROOT / "examples" / "input_synthetic"))
        app.cell_vars[0].set("1")
        app.cell_vars[1].set("1")
        app.cell_vars[2].set("1")
        _set_two_rows(app, ("Eu", "3", "2"), ("Ba", "2", "2"))
        app.format_vars["xsd"].set(False)
        app.format_vars["poscar"].set(False)
        out_dir = tmp_path / "gui_run"
        app.out_dir_var.set(str(out_dir))
        assert app.start_run() is True
        assert wait_until(lambda: app.last_result is not None, root), "GUI run did not finish"
        summary = app.last_summary
        assert summary is not None and summary["status"] == "ok"
        assert summary["stats"]["unique_configurations"] == 1512
        assert summary["stats"]["output_rows"] > 0
        assert (out_dir / "summary.json").is_file()
        assert app.run_active is False
    finally:
        app.shutdown()


@pytest.mark.skipif(not REAL_CIF.is_file(), reason="user real CIF not present on this machine")
def test_gui_real_engine_user_task_class_skeleton(root, tmp_path):
    app = make_app(root)
    try:
        app.set_structure(str(REAL_CIF))
        app.cell_vars[0].set("1")
        app.cell_vars[1].set("3")
        app.cell_vars[2].set("2")
        _set_two_rows(app, ("Eu", "3", "1"), ("Ba", "2", "8"))
        app.set_compensation("none")
        app.geometry_only_var.set(True)
        app.format_vars["xsd"].set(False)
        app.format_vars["poscar"].set(False)
        out_dir = tmp_path / "gui_user_task"
        app.out_dir_var.set(str(out_dir))
        assert app.start_run() is True
        assert wait_until(lambda: app.last_result is not None, root, timeout=90), (
            "GUI user-task run did not finish"
        )
        summary = app.last_summary
        assert summary is not None and summary["status"] == "ok"
        assert summary["input"]["host"] == "Sr3SiO5"
        assert summary["input"]["n_sr_supercell"] == 72
        assert summary["stats"]["raw_combinations"] == 766_017_046_080
        assert summary["stats"]["unique_configurations"] == 15_958_767_312
        assert summary["stats"]["mode"] == "class-skeleton"
        assert summary["stats"]["skeleton_variants"] == 3
        # v1.3: each class-occupancy vector emits up to three deterministic
        # placements instead of only one; the raw / unique counts above are
        # intentionally unchanged.
        assert summary["stats"]["output_rows"] > 18
        assert app.run_active is False
        # result table populated
        assert len(app.configs_tree.get_children()) == summary["stats"]["output_rows"]
        # structures written and readable
        csv = out_dir / "configurations.csv"
        assert csv.is_file()
        first = summary["configs"][0]["files"][0]
        assert (out_dir / first).is_file()
    finally:
        app.shutdown()

@pytest.mark.skipif(not (ROOT / "plugins" / "yag" / "host.cif").is_file(), reason="YAG plugin missing")
def test_gui_real_engine_yag_ce(root, tmp_path):
    app = make_app(root)
    try:
        app.set_structure(str(ROOT / "plugins" / "yag" / "host.cif"))
        app.cell_vars[0].set("1")
        app.cell_vars[1].set("1")
        app.cell_vars[2].set("1")
        app.remove_last_dopant_row()
        row = app._dopant_rows[0]
        row["element_var"].set("Ce")
        row["valence_var"].set("3")
        row["value_var"].set("1")
        app.set_compensation("none")
        app.format_vars["xsd"].set(False)
        app.format_vars["poscar"].set(False)
        out_dir = tmp_path / "gui_yag"
        app.out_dir_var.set(str(out_dir))
        assert app.start_run() is True
        assert wait_until(lambda: app.last_result is not None, root, timeout=90)
        summary = app.last_summary
        assert summary is not None and summary["status"] == "ok"
        assert summary["plugin"]["id"] == "yag"
        assert summary["input"]["substitution_element"] == "Y"
        assert summary["input"]["n_sub_supercell"] == 24
        assert summary["stats"]["output_rows"] == 1
        assert len(app.configs_tree.get_children()) == 1
    finally:
        app.shutdown()

@pytest.mark.skipif(not (ROOT / "plugins" / "yag" / "host.cif").is_file(), reason="YAG plugin missing")
def test_gui_real_engine_yag_auto_concentration(root, tmp_path):
    app = make_app(root)
    try:
        app.set_structure(str(ROOT / "plugins" / "yag" / "host.cif"))
        app.auto_supercell_var.set(True)
        app._on_auto_supercell_toggle()
        app.remove_last_dopant_row()
        row = app._dopant_rows[0]
        row["element_var"].set("Ce")
        row["valence_var"].set("3")
        row["value_var"].set("5")
        row["unit_var"].set(app._unit_value_to_display["at%"])
        app.set_compensation("none")
        app.format_vars["xsd"].set(False)
        app.format_vars["poscar"].set(False)
        out_dir = tmp_path / "gui_yag_auto"
        app.out_dir_var.set(str(out_dir))
        assert app.start_run() is True
        assert wait_until(lambda: app.last_result is not None, root, timeout=120)
        summary = app.last_summary
        assert summary is not None and summary["status"] == "ok"
        assert summary["input"]["supercell_mode"] == "auto"
        assert summary["input"]["supercell"] == [1, 1, 5]
        assert summary["supercell_selection"]["chosen"]["counts"]["Ce"] == 6
        assert summary["supercell_selection"]["chosen"]["actual_atpct"]["Ce"] == 5.0
        assert len(app.configs_tree.get_children()) >= 1
    finally:
        app.shutdown()
