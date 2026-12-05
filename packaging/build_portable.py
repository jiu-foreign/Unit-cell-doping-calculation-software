#!/usr/bin/env python
"""Build the stand-alone Windows portable distribution.

Creates, using PyInstaller (already required only on the build machine):

    dist_portable/CellDopeEnum_Portable/
        CellDopeEnum.exe              GUI (windowed, one-file)
        engine/CellDopeEnum_Engine.exe   enumeration engine (console, one-file)
        examples/...
        README.md, docs/..., 使用说明.txt
    dist/CellDopeEnum_Portable_v1.2.0.zip

Users of the portable folder need no Python / pip: double-click
``CellDopeEnum.exe``.

The GUI resolves the engine as ``<exe dir>/engine/CellDopeEnum_Engine.exe`` when
frozen; in source mode it calls ``<project>/run_enum.py`` with the current
Python interpreter.

Usage:
    python packaging/build_portable.py            # full build + zip
    python packaging/build_portable.py --skip-engine
    python packaging/build_portable.py --skip-zip
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
ICON = PACKAGING / "app.ico"
BUILD = ROOT / "build"
DIST_PORTABLE = ROOT / "dist_portable"
STAGE = DIST_PORTABLE / "CellDopeEnum_Portable"
ZIP_PATH = ROOT / "dist" / "CellDopeEnum_Portable_v1.2.0.zip"

APP_VERSION = "1.2.0"


def run(cmd: list[str], cwd: Path = ROOT) -> None:
    print("+", " ".join(str(c) for c in cmd))
    result = subprocess.run(cmd, cwd=str(cwd))
    if result.returncode != 0:
        raise SystemExit(f"command failed ({result.returncode}): {' '.join(map(str, cmd))}")


def build_gui() -> Path:
    out = DIST_PORTABLE / "gui"
    icon_args = ["--icon", str(ICON)] if ICON.is_file() else []
    run(
        [
            sys.executable, "-m", "PyInstaller",
            "--noconfirm", "--clean", "--onefile", "--windowed",
            "--name", "CellDopeEnum",
            *icon_args,
            "--distpath", str(out),
            "--workpath", str(BUILD / "gui"),
            "--specpath", str(BUILD / "gui"),
            str(ROOT / "run_desktop.py"),
        ]
    )
    exe = out / "CellDopeEnum.exe"
    if not exe.is_file():
        raise SystemExit(f"GUI exe not found: {exe}")
    return exe


def build_engine() -> Path:
    out = DIST_PORTABLE / "engine"
    icon_args = ["--icon", str(ICON)] if ICON.is_file() else []
    run(
        [
            sys.executable, "-m", "PyInstaller",
            "--noconfirm", "--clean", "--onefile", "--console",
            "--name", "CellDopeEnum_Engine",
            *icon_args,
            "--collect-data", "pymatgen",
            "--hidden-import", "pymatgen.io.cif",
            "--hidden-import", "pymatgen.io.vasp",
            "--hidden-import", "pymatgen.core",
            "--hidden-import", "pymatgen.symmetry.groups",
            "--distpath", str(out),
            "--workpath", str(BUILD / "engine"),
            "--specpath", str(BUILD / "engine"),
            str(ROOT / "run_enum.py"),
        ]
    )
    exe = out / "CellDopeEnum_Engine.exe"
    if not exe.is_file():
        raise SystemExit(f"engine exe not found: {exe}")
    return exe


def stage(gui_exe: Path, engine_exe: Path) -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    shutil.copy2(gui_exe, STAGE / "CellDopeEnum.exe")
    (STAGE / "engine").mkdir()
    shutil.copy2(engine_exe, STAGE / "engine" / "CellDopeEnum_Engine.exe")
    for name in ("examples", "docs", "outputs", "plugins"):
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, STAGE / name)
    for name in ("README.md", "05_selfcheck_report.md", "01_delivery_test_report.md", "requirements.txt"):
        src = ROOT / name
        if src.is_file():
            shutil.copy2(src, STAGE / name)
    (STAGE / "README_PORTABLE.txt").write_text(
        "晶胞插件化掺杂构型枚举器  v" + APP_VERSION + "\n"
        "================================================\n\n"
        "【双击启动】CellDopeEnum.exe\n"
        "  本文件夹自带 Python 运行环境，无需安装 Python / pip。\n\n"
        "【输入】未掺杂结构 .xsd（或 CIF）。程序按结构自动匹配晶胞插件。\n"
        "  目录自动发现：给出只含一个 .xsd 的目录即可。\n"
        "  自带示例：examples\\input_synthetic（合成 P4/ncc Sr3SiO5 晶胞）\n"
        "  以及 examples\\ICSD-18151-Sr3SiO5.cif（真实 ICSD 晶胞）。\n\n"
        "【晶胞插件】plugins\\ 下每个具体晶胞一个目录（plugin.toml + host.cif）：\n"
        "  plugins\\sr3sio5\\   Sr3SiO5 (P4/ncc，替 Sr 位)\n"
        "  plugins\\yag\\       YAG:Y3Al5O12 (Ia-3d，替 Y 位；如 YAG:Ce3+)\n"
        "  命令行 --list-plugins 可列出；桌面版/CLI 默认自动匹配输入结构。\n\n"
        "【输出】默认写到本文件夹下 runs\\desktop_<时间戳>\\：\n"
        "  report.md、configurations.csv、structures\\、run.log。\n\n"
        "【已附结果】outputs\\UserTask_Eu1_Ba8_1x3x2\\\n"
        "  真实 CIF + 1×3×2 超胞 + 1 Eu3+ + 8 Ba2+ 的枚举结果\n"
        "  （exact_geometry_only 18 套；Li_neutral 36 套，含报告/CSV/结构）。\n\n"
        "【注意】\n"
        "  - 程序不调用 Materials Studio，也不需要联网。\n"
        "  - 首次运行 Windows SmartScreen 可能询问，选择“更多信息 -> 仍要运行”。\n"
        "  - 生成的 .xsd 按 MS 23.1 XML 容器格式构造，但未做 MS 真机验证；\n"
        "    如 MS 导入失败请使用 .cif。\n"
        "  - 结构不等价只是物性差异的必要代理，不保证带隙/发光/形成能不同。\n",
        encoding="utf-8",
    )


def make_zip() -> None:
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    files = sorted(p for p in STAGE.rglob("*") if p.is_file())
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in files:
            zf.write(path, arcname=path.relative_to(STAGE.parent).as_posix())
    size = ZIP_PATH.stat().st_size / (1024 * 1024)
    print(f"zip: {ZIP_PATH} ({size:.1f} MB)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the portable Windows desktop distribution")
    parser.add_argument("--skip-engine", action="store_true", help="reuse existing engine exe")
    parser.add_argument("--skip-gui", action="store_true", help="reuse existing GUI exe")
    parser.add_argument("--skip-zip", action="store_true")
    args = parser.parse_args(argv)

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        raise SystemExit(
            "PyInstaller is required on the *build* machine only:\n"
            "  python -m pip install pyinstaller"
        )
    gui_exe = (DIST_PORTABLE / "gui" / "CellDopeEnum.exe") if args.skip_gui else build_gui()
    engine_exe = (
        (DIST_PORTABLE / "engine" / "CellDopeEnum_Engine.exe") if args.skip_engine else build_engine()
    )
    stage(gui_exe, engine_exe)
    print(f"portable folder: {STAGE}")
    if not args.skip_zip:
        make_zip()
    print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
