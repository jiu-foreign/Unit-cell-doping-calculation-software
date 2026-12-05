"""Tests for frozen (PyInstaller) path handling.

A one-file build runs from a temporary ``_MEIPASS`` extraction directory, so
``Path(__file__).parent`` must never be used for user-visible paths (runs,
examples, docs).  Freezing is simulated by monkeypatching ``sys.frozen`` and
``sys.executable``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import run_desktop  # noqa: E402
from desktop.engine import default_engine_cmd  # noqa: E402
from desktop.validation import default_output_dir  # noqa: E402


def test_source_mode_app_root():
    assert run_desktop._app_root() == ROOT
    assert default_output_dir(ROOT).parent == ROOT / "runs"


def test_frozen_mode_app_root_uses_exe_dir(monkeypatch, tmp_path):
    fake_exe = tmp_path / "CellDopeEnum.exe"
    fake_exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    assert run_desktop._app_root() == tmp_path.resolve()
    assert default_output_dir(run_desktop._app_root()).parent == tmp_path.resolve() / "runs"


def test_frozen_mode_resolves_sibling_engine(monkeypatch, tmp_path):
    fake_exe = tmp_path / "CellDopeEnum.exe"
    fake_exe.write_bytes(b"")
    engine = tmp_path / "engine" / "CellDopeEnum_Engine.exe"
    engine.parent.mkdir()
    engine.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    cmd, cwd = default_engine_cmd()
    assert Path(cmd[0]) == engine
    assert cwd == tmp_path.resolve()


def test_write_defaults_hook_source_mode(tmp_path):
    target = tmp_path / "defaults.json"
    rc = run_desktop.main(["--write-defaults", str(target), "--skip-dependency-check"])
    assert rc == 0
    info = json.loads(target.read_text(encoding="utf-8"))
    assert info["frozen"] is False
    assert Path(info["app_root"]) == ROOT
    assert Path(info["default_output_dir"]).parent == ROOT / "runs"
