#!/usr/bin/env python
"""Head-less tests for the native Tkinter desktop front-end.

The tests create real Tk roots (withdrawn), so no window flashes on the screen:

    python -m pytest tests/test_desktop.py -q

They never invoke the scientific engine: the injectable ``engine_cmd`` points at
``desktop/_stub_engine.py``, which follows the real engine's CLI/summary
contract.  This keeps the suite fast and independent of pymatgen/spglib.
"""

from __future__ import annotations

import json
import sys
import time
import tkinter as tk
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop import __version__  # noqa: E402
from desktop.app import APP_TITLE, DesktopApp  # noqa: E402
from desktop.engine import (  # noqa: E402
    EngineNotFound,
    default_engine_cmd,
    engine_command_problem,
    parse_engine_cmd,
)
from desktop.summary import (  # noqa: E402
    card_values,
    error_info,
    load_summary,
    truncation_message,
)
from desktop.validation import (  # noqa: E402
    build_command,
    default_output_dir,
    unique_output_dir,
    validate_form,
    validate_output_dir,
)

STUB_ENGINE = ROOT / "desktop" / "_stub_engine.py"
EXAMPLE_STRUCTURE = ROOT / "examples" / "input_synthetic" / "Sr3SiO5_synthetic.xsd"


# ---------------------------------------------------------------------------
# helpers / fixtures
# ---------------------------------------------------------------------------
class SilentDialogs:
    """Records dialogs instead of blocking on messageboxes."""

    def __init__(self) -> None:
        self.errors: list[tuple[str, str]] = []
        self.infos: list[tuple[str, str]] = []
        self.questions: list[tuple[str, str]] = []

    def showerror(self, title, message, **_kwargs):
        self.errors.append((str(title), str(message)))
        return "ok"

    def showinfo(self, title, message, **_kwargs):
        self.infos.append((str(title), str(message)))
        return "ok"

    def askyesno(self, title, message, **_kwargs):
        self.questions.append((str(title), str(message)))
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


@pytest.fixture
def app_factory(root):
    created: list[DesktopApp] = []

    def make(**kwargs) -> DesktopApp:
        kwargs.setdefault("engine_cmd", [sys.executable, str(STUB_ENGINE)])
        kwargs.setdefault("ask_overwrite", lambda _path: False)
        dialogs = kwargs.pop("dialogs", SilentDialogs())
        kwargs.setdefault("messagebox_module", dialogs)
        app = DesktopApp(root, **kwargs)
        app.pack(fill="both", expand=True)
        app.dialogs = dialogs
        created.append(app)
        return app

    yield make
    for app in created:
        try:
            app.shutdown()
        except Exception:
            pass


def _write_structure(tmp_path: Path, content: str = "<?xml version=\"1.0\"?><stub/>\n") -> Path:
    struct = tmp_path / "input.xsd"
    struct.write_text(content, encoding="utf-8")
    return struct


def wait_until(predicate, root: tk.Tk, timeout: float = 25.0, interval: float = 0.02) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        root.update()
        if predicate():
            return True
        time.sleep(interval)
    return False


def wait_for_run(app: DesktopApp, root: tk.Tk, timeout: float = 25.0) -> bool:
    return wait_until(lambda: app.last_result is not None, root, timeout)


def fake_summary(*, truncated: bool = False, status: str = "ok") -> dict:
    return {
        "status": status,
        "error": None if status == "ok" else {"code": "DOPANT_RATIO", "message": "bad ratio"},
        "run_dir": str(ROOT / "runs" / "desktop_fake"),
        "input": {
            "structure": str(EXAMPLE_STRUCTURE),
            "supercell": [2, 1, 1],
            "host": "Sr3SiO5",
            "spacegroup": "P n m a",
            "it_number": 62,
            "n_sr_parent": 12,
            "n_sr_supercell": 24,
        },
        "stats": {
            "raw_combinations": 1234,
            "unique_configurations": 55,
            "enumerated": 2 if truncated else 55,
            "output_rows": 2 if truncated else 55,
            "merged_fingerprint_groups": 3,
            "merged_removed": 4,
            "truncated": truncated,
            "max_output": 2 if truncated else 0,
            "degeneracy_min": 1,
            "degeneracy_max": 8,
        },
        "classes": [
            {
                "id": 1,
                "wyckoff": "4c",
                "multiplicity": 4,
                "cn": 9,
                "mean_bond": 2.7123,
                "min_bond": 2.55,
                "max_bond": 2.95,
            }
        ],
        "configs": [
            {
                "id": 1,
                "signature_short": "sig0001",
                "degeneracy": 2,
                "formula": "Sr3SiO5",
                "spacegroup": "P1",
                "spacegroup_number": 1,
                "net_charge": 0,
                "files": ["structures/conf_0001.cif"],
                "occupancy_by_class": {"C1": {"Eu": 1}},
            }
        ],
        "warnings": ["fake warning"],
        "report": "report.md",
        "csv": "configurations.csv",
        "log": "run.log",
        "elapsed_seconds": 12.5,
    }


# ---------------------------------------------------------------------------
# window / widgets
# ---------------------------------------------------------------------------
def test_window_builds(app_factory, root):
    app = app_factory()
    root.update_idletasks()
    assert app.winfo_exists()
    assert app.tabs.index("end") == 4
    assert [app.tabs.tab(i, "text") for i in range(4)] == [
        "运行日志",
        "结果",
        "掺杂位点",
        "构型列表",
    ]
    for name in (
        "structure_entry",
        "browse_file_button",
        "browse_dir_button",
        "dopant_rows_frame",
        "add_dopant_button",
        "remove_dopant_button",
        "compensation_combo",
        "advanced_frame",
        "out_dir_entry",
        "browse_output_button",
        "log_text",
        "results_placeholder",
        "classes_tree",
        "configs_tree",
        "run_button",
        "cancel_button",
        "progressbar",
        "status_label",
        "elapsed_label",
        "truncation_label",
        "error_frame",
    ):
        assert hasattr(app, name), name
    assert len(app.cell_vars) == 3
    assert [var.get() for var in app.cell_vars] == ["1", "1", "1"]
    assert app.run_button.instate(["!disabled"])
    assert app.cancel_button.instate(["disabled"])
    assert __version__ and APP_TITLE


def test_default_dopant_rows_and_dynamic_add_remove(app_factory, root):
    app = app_factory()
    rows = app.get_dopant_rows()
    assert rows == [
        {"element": "Eu", "valence": "3", "value": "2", "unit": "count"},
        {"element": "Ba", "valence": "2", "value": "2", "unit": "count"},
    ]

    app.add_dopant_row("Li", "1", "2", "count")
    assert len(app.get_dopant_rows()) == 3
    assert app.get_dopant_rows()[-1]["element"] == "Li"

    app.remove_last_dopant_row()
    assert len(app.get_dopant_rows()) == 2

    # removing the last remaining row keeps one (cleared) row
    app.remove_dopant_row(0)
    app.remove_dopant_row(0)
    assert app.get_dopant_rows() == [
        {"element": "", "valence": "", "value": "", "unit": "count"}
    ]
    root.update_idletasks()


def test_collect_state_and_validation_errors(app_factory, root, tmp_path):
    app = app_factory()

    _params, errors = app.validate_form()
    assert any("结构" in item for item in errors)

    struct = _write_structure(tmp_path)
    app.set_structure(str(struct))
    _params, errors = app.validate_form()
    assert errors == []

    # invalid supercell
    app.cell_vars[0].set("0")
    _params, errors = app.validate_form()
    assert any("超胞 a" in item for item in errors)
    app.cell_vars[0].set("1")

    # unsupported extension
    txt = tmp_path / "structure.txt"
    txt.write_text("nope", encoding="utf-8")
    app.set_structure(str(txt))
    _params, errors = app.validate_form()
    assert any("不支持的结构文件类型" in item for item in errors)
    app.set_structure(str(struct))

    # duplicate element
    app.add_dopant_row("Eu", "3", "2", "count")
    _params, errors = app.validate_form()
    assert any("重复" in item for item in errors)
    app.remove_last_dopant_row()

    # valence out of range
    app.add_dopant_row("Gd", "8", "2", "count")
    _params, errors = app.validate_form()
    assert any("价态必须在" in item for item in errors)
    app.remove_last_dopant_row()

    # fractional count
    app.add_dopant_row("Gd", "3", "2.5", "count")
    _params, errors = app.validate_form()
    assert any("必须是整数" in item for item in errors)
    app.remove_last_dopant_row()

    # at% over 100
    app.add_dopant_row("Gd", "3", "120", "at%")
    _params, errors = app.validate_form()
    assert any("at% 不能超过 100" in item for item in errors)
    app.remove_last_dopant_row()

    # host-element dopants are rejected by the engine (plugin-specific), not by
    # the generic form validator; the GUI stays material-agnostic.
    app.add_dopant_row("Sr", "2", "2", "count")
    _params, errors = app.validate_form()
    assert not any("母体元素" in item for item in errors)
    app.remove_last_dopant_row()

    # "none" compensation is plugin/dopant dependent (e.g. YAG:Ce3+ is
    # isovalent and neutral); the GUI must not force geometry-only.
    app.set_compensation("none")
    _params, errors = app.validate_form()
    assert not any("geometry-only" in item for item in errors)
    app.geometry_only_var.set(True)
    _params, errors = app.validate_form()
    assert errors == []
    root.update_idletasks()


def test_blank_dopant_row_is_ignored(app_factory, tmp_path):
    app = app_factory()
    app.set_structure(str(_write_structure(tmp_path)))
    app.add_dopant_row("", "", "", "count")
    params, errors = app.validate_form()
    assert errors == []
    assert [row["element"] for row in params["dopants"]] == ["Eu", "Ba"]


# ---------------------------------------------------------------------------
# command construction
# ---------------------------------------------------------------------------
def test_command_builder_count_mode(app_factory, tmp_path):
    app = app_factory()
    app.set_structure(str(_write_structure(tmp_path)))
    params, errors = app.validate_form()
    assert errors == []

    out_dir = tmp_path / "run_out"
    summary = out_dir / "summary.json"
    cmd = build_command([sys.executable, "run_enum.py"], params, out_dir, summary)

    assert cmd[0] == sys.executable
    assert cmd[cmd.index("--structure") + 1] == str((tmp_path / "input.xsd").resolve())
    assert cmd[cmd.index("--supercell") + 1 : cmd.index("--supercell") + 4] == ["1", "1", "1"]
    dopants = [cmd[index + 1] for index, item in enumerate(cmd) if item == "--dopant"]
    assert dopants == ["Eu3+=2", "Ba2+=2"]
    assert cmd[cmd.index("--compensation") + 1] == "vacancy"
    assert cmd[cmd.index("--out") + 1] == str(out_dir)
    assert cmd[cmd.index("--json-summary") + 1] == str(summary)
    # flags equal to engine defaults are omitted
    for flag in ("--max-output", "--max-combinations", "--symprec", "--cn-cutoff",
                 "--formats", "--jobs", "--geometry-only", "--overwrite"):
        assert flag not in cmd


def test_command_builder_concentration_and_advanced_modes(app_factory, tmp_path):
    app = app_factory()
    app.set_structure(str(_write_structure(tmp_path)))
    row = app._dopant_rows[0]
    row["value_var"].set("6.25")
    row["unit_var"].set("at%（相对可替代位点）")

    app.adv_max_output_var.set("500")
    app.adv_max_combinations_var.set("2000000")
    app.adv_symprec_var.set("0.01")
    app.adv_cn_cutoff_var.set("3.1")
    app.adv_jobs_var.set("4")
    app.format_vars["poscar"].set(False)
    app.allow_sr2sio4_var.set(True)
    app.allow_extra_var.set(True)

    params, errors = app.validate_form()
    assert errors == []
    cmd = build_command(
        [sys.executable, "run_enum.py"],
        params,
        tmp_path / "out",
        tmp_path / "out" / "summary.json",
        overwrite=True,
    )
    dopants = [cmd[index + 1] for index, item in enumerate(cmd) if item == "--dopant"]
    assert dopants == ["Eu3+=6.25at%", "Ba2+=2"]
    assert cmd[cmd.index("--max-output") + 1] == "500"
    assert cmd[cmd.index("--max-combinations") + 1] == "2000000"
    assert cmd[cmd.index("--symprec") + 1] == "0.01"
    assert cmd[cmd.index("--cn-cutoff") + 1] == "3.1"
    assert cmd[cmd.index("--formats") + 1] == "cif,xsd"
    assert cmd[cmd.index("--jobs") + 1] == "4"
    assert "--allow-sr2sio4" in cmd
    assert "--allow-extra" in cmd
    assert "--overwrite" in cmd


def test_validation_rejects_bad_advanced_values(app_factory, tmp_path):
    app = app_factory()
    app.set_structure(str(_write_structure(tmp_path)))
    app.adv_max_output_var.set("-1")
    _params, errors = app.validate_form()
    assert any("最大输出构型数" in item for item in errors)
    app.adv_max_output_var.set("")
    app.adv_symprec_var.set("abc")
    _params, errors = app.validate_form()
    assert any("symprec" in item for item in errors)
    app.adv_symprec_var.set("")
    for token in app.format_vars:
        app.format_vars[token].set(False)
    _params, errors = app.validate_form()
    assert any("输出格式" in item for item in errors)
    for token in app.format_vars:
        app.format_vars[token].set(True)
    _params, errors = app.validate_form()
    assert errors == []


# ---------------------------------------------------------------------------
# output directory resolution
# ---------------------------------------------------------------------------
def test_output_dir_helpers(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    default = default_output_dir(project)
    assert default.parent == project / "runs"
    assert default.name.startswith("desktop_")

    existing = tmp_path / "out"
    existing.mkdir()
    (existing / "old.txt").write_text("old", encoding="utf-8")
    suffixed = unique_output_dir(existing)
    assert suffixed.name == "out_2"
    assert not suffixed.exists()

    path, error = validate_output_dir(str(project), project)
    assert path is None and error
    path, error = validate_output_dir(str(tmp_path / "new_dir"), project)
    assert error is None and path == (tmp_path / "new_dir").resolve()


def test_output_dir_auto_suffix_keeps_existing_results(app_factory, root, tmp_path):
    app = app_factory(ask_overwrite=lambda _path: False)
    app.set_structure(str(_write_structure(tmp_path)))
    out_dir = tmp_path / "existing_run"
    out_dir.mkdir()
    keep = out_dir / "keep_me.txt"
    keep.write_text("precious", encoding="utf-8")
    app.out_dir_var.set(str(out_dir))

    assert app.start_run() is True
    assert wait_for_run(app, root)
    assert keep.read_text(encoding="utf-8") == "precious"
    assert app.last_out_dir is not None
    assert app.last_out_dir.name == "existing_run_2"
    assert "--overwrite" not in app.last_command
    assert (app.last_out_dir / "summary.json").is_file()


def test_output_dir_overwrite_choice_adds_flag(app_factory, root, tmp_path):
    app = app_factory(ask_overwrite=lambda _path: True)
    app.set_structure(str(_write_structure(tmp_path)))
    out_dir = tmp_path / "existing_run"
    out_dir.mkdir()
    (out_dir / "stale.txt").write_text("old", encoding="utf-8")
    app.out_dir_var.set(str(out_dir))
    assert app.start_run() is True
    assert wait_for_run(app, root)
    assert "--overwrite" in app.last_command
    assert app.last_out_dir == out_dir.resolve()


# ---------------------------------------------------------------------------
# summary parsing / results rendering
# ---------------------------------------------------------------------------
def test_load_summary_variants(tmp_path):
    path = tmp_path / "summary.json"
    summary, problem = load_summary(path)
    assert summary is None and problem == "missing"

    path.write_text("{not json", encoding="utf-8")
    summary, problem = load_summary(path)
    assert summary is None and problem and "JSON" in problem

    path.write_text(json.dumps({"status": "ok"}), encoding="utf-8")
    summary, problem = load_summary(path)
    assert problem is None and summary == {"status": "ok"}


def test_card_values_truncation_and_error_info():
    summary = fake_summary(truncated=True)
    values = card_values(summary)
    assert values["host"] == "Sr3SiO5"
    assert values["spacegroup"] == "P n m a (#62)"
    assert values["supercell"] == "2 × 1 × 1"
    assert values["n_sr"] == "24"
    assert values["raw"] == "1,234"
    assert values["unique"] == "55"
    assert values["output_rows"] == "2"
    assert values["merged"].startswith("3 组")
    assert values["degeneracy"] == "1 – 8"
    assert values["elapsed"] == "12.5 s"

    message = truncation_message(summary)
    assert message and "截断" in message
    assert truncation_message(fake_summary(truncated=False)) is None

    info = error_info({"status": "error", "error": {"code": "OUTPUT_NOT_EMPTY", "message": "x"}})
    assert info and info["code"] == "OUTPUT_NOT_EMPTY" and info["hint"]
    assert error_info({"status": "ok", "error": None}) is None


def test_results_tab_filled_from_summary(app_factory, tmp_path):
    app = app_factory()
    out_dir = tmp_path / "filled_run"
    out_dir.mkdir()
    app.last_out_dir = out_dir
    app.last_command = ["python", "run_enum.py", "--supercell", "2", "1", "1"]
    app._populate_results(fake_summary(truncated=True))
    app.root.update_idletasks()

    assert app.results_body.winfo_manager() == "grid"
    assert app.card_value("host") == "Sr3SiO5"
    assert app.card_value("unique") == "55"
    assert len(app.classes_tree.get_children()) == 1
    assert len(app.configs_tree.get_children()) == 1
    first = app.configs_tree.item(app.configs_tree.get_children()[0], "values")
    assert first[1] == "sig0001"
    assert "截断" in app.truncation_label.cget("text")
    assert app.truncation_label.winfo_manager() == "grid"
    assert "fake warning" in app.warnings_text.get("1.0", "end-1c")


def test_results_tab_error_panel(app_factory):
    app = app_factory()
    app.last_out_dir = Path(ROOT / "runs" / "desktop_fake")
    app._fill_error_panel(
        code="DOPANT_RATIO",
        message="模拟错误",
        hint="检查输入",
    )
    app.root.update_idletasks()
    assert "DOPANT_RATIO" in app.error_code_label.cget("text")
    assert app.error_frame.winfo_manager() == "grid"
    assert app.cards_frame.winfo_manager() == ""


# ---------------------------------------------------------------------------
# full fake runs through the worker -> UI path
# ---------------------------------------------------------------------------
def test_full_fake_run_success(app_factory, root, tmp_path):
    app = app_factory()
    struct = _write_structure(tmp_path)
    out_dir = tmp_path / "run_ok"
    app.set_structure(str(struct))
    app.out_dir_var.set(str(out_dir))

    assert app.start_run() is True
    assert app.run_active is True
    assert app.run_button.instate(["disabled"])
    assert app.cancel_button.instate(["!disabled"])
    assert app.progressbar.instate(["!disabled"])
    assert app.tabs.select() == str(app.log_tab)

    assert wait_for_run(app, root), "engine run did not finish in time"
    assert app.run_active is False
    assert app.last_result is not None and app.last_result.exit_code == 0
    assert app.last_summary is not None and app.last_summary["status"] == "ok"
    assert app.card_value("host") == "Sr3SiO5"
    assert app.card_value("unique") == "3"
    assert app.card_value("output_rows") == "2"
    assert len(app.classes_tree.get_children()) == 2
    assert len(app.configs_tree.get_children()) == 2
    assert app.run_button.instate(["!disabled"])
    assert app.cancel_button.instate(["disabled"])

    for key in ("open_output", "open_report", "open_csv", "copy_command", "open_log"):
        assert app.action_buttons[key].instate(["!disabled"]), key

    assert (out_dir / "summary.json").is_file()
    assert (out_dir / "configurations.csv").is_file()
    assert (out_dir / "report.md").is_file()
    assert (out_dir / "structures").is_dir()
    desktop_log = (out_dir / "desktop.log").read_text(encoding="utf-8")
    assert "stub engine start" in desktop_log
    assert "退出码" in desktop_log
    assert "stub engine done" in app.log_text.get("1.0", "end-1c")


def test_full_fake_run_engine_error_exit_2(app_factory, root, tmp_path):
    app = app_factory()
    struct = _write_structure(tmp_path, "STUB_FAIL")
    app.set_structure(str(struct))
    app.out_dir_var.set(str(tmp_path / "run_fail"))
    assert app.start_run() is True
    assert wait_for_run(app, root)
    assert app.last_summary is not None
    assert app.last_summary["status"] == "error"
    assert app.last_result is not None and app.last_result.exit_code == 2
    assert "DOPANT_RATIO" in app.error_code_label.cget("text")
    assert app.dialogs.errors, "engine failure should raise an error dialog"
    assert "DOPANT_RATIO" in app.dialogs.errors[-1][1]
    assert "报错" in app.status_var.get() or "失败" in app.status_var.get()


def test_full_fake_run_crash_without_summary(app_factory, root, tmp_path):
    app = app_factory()
    struct = _write_structure(tmp_path, "STUB_CRASH")
    app.set_structure(str(struct))
    app.out_dir_var.set(str(tmp_path / "run_crash"))
    assert app.start_run() is True
    assert wait_for_run(app, root)
    assert app.last_summary is None
    assert "ENGINE_NO_SUMMARY" in app.error_code_label.cget("text")
    assert app.dialogs.errors
    assert "ENGINE_NO_SUMMARY" in app.dialogs.errors[-1][1]


def test_full_fake_run_truncation_warning(app_factory, root, tmp_path):
    app = app_factory()
    struct = _write_structure(tmp_path, "STUB_TRUNCATE")
    app.set_structure(str(struct))
    app.out_dir_var.set(str(tmp_path / "run_trunc"))
    assert app.start_run() is True
    assert wait_for_run(app, root)
    assert app.last_summary is not None
    assert (app.last_summary.get("stats") or {}).get("truncated") is True
    assert app.truncation_label.winfo_manager() == "grid"
    assert "截断" in app.truncation_label.cget("text")


def test_cancel_terminates_engine_process_tree(app_factory, root, tmp_path, monkeypatch):
    monkeypatch.setenv("STUB_ENGINE_DELAY", "15")
    app = app_factory()
    app.set_structure(str(_write_structure(tmp_path)))
    app.out_dir_var.set(str(tmp_path / "run_cancel"))
    assert app.start_run() is True
    assert wait_until(lambda: app.runner.pid is not None, root, timeout=10)
    app.cancel_run()
    assert wait_for_run(app, root, timeout=20)
    assert app.last_result is not None
    assert app.last_result.cancelled is True
    assert app.run_active is False
    assert app.runner.is_running is False
    assert "取消" in app.status_var.get()
    assert app.run_button.instate(["!disabled"])


def test_run_rejected_on_invalid_input(app_factory, tmp_path):
    app = app_factory()
    app.out_dir_var.set(str(tmp_path / "never"))
    app.cell_vars[0].set("0")
    assert app.start_run() is False
    assert app.dialogs.errors
    assert app.last_result is None
    assert not (tmp_path / "never").exists()


# ---------------------------------------------------------------------------
# engine command resolution
# ---------------------------------------------------------------------------
def test_parse_engine_cmd_windows_style():
    assert parse_engine_cmd("python run_enum.py") == ["python", "run_enum.py"]
    parsed = parse_engine_cmd(
        '"C:\\Program Files\\Python\\python.exe" "D:\\my data\\run_enum.py"'
    )
    assert parsed == [
        "C:\\Program Files\\Python\\python.exe",
        "D:\\my data\\run_enum.py",
    ]
    with pytest.raises(ValueError):
        parse_engine_cmd('"unclosed')


def test_default_engine_cmd_source_mode():
    cmd, cwd = default_engine_cmd(ROOT)
    assert Path(cmd[-1]) == (ROOT / "run_enum.py").resolve()
    assert Path(cwd) == ROOT.resolve()
    assert engine_command_problem(cmd, cwd) is None
    assert engine_command_problem([sys.executable, str(ROOT / "missing.py")], cwd)


def test_default_engine_cmd_frozen_mode(tmp_path, monkeypatch):
    import desktop.engine as engine_module

    app_dir = tmp_path / "app"
    app_dir.mkdir()
    fake_exe = app_dir / "Sr3SiO5_Desktop.exe"
    fake_exe.write_bytes(b"")
    monkeypatch.setattr(engine_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(engine_module.sys, "executable", str(fake_exe))

    with pytest.raises(EngineNotFound):
        default_engine_cmd()

    engine_dir = app_dir / "engine"
    engine_dir.mkdir()
    engine_exe = engine_dir / "CellDopeEnum_Engine.exe"
    engine_exe.write_bytes(b"")
    cmd, cwd = default_engine_cmd()
    assert Path(cmd[0]) == engine_exe.resolve()
    assert Path(cwd) == app_dir.resolve()


def test_example_structure_exists_for_manual_smoke():
    # The manual smoke command in docs/desktop_usage.md relies on this fixture.
    assert EXAMPLE_STRUCTURE.is_file()
    assert STUB_ENGINE.is_file()
