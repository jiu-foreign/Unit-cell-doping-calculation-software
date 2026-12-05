#!/usr/bin/env python
"""Desktop entry point for the CellDopeEnum doping-configuration enumerator.

Launch options::

    python  run_desktop.py                 # console attached (debug)
    pythonw run_desktop.py                 # no console window (normal)
    start_desktop.bat                      # double-click launcher

Optional::

    python run_desktop.py --engine-cmd "D:\\tools\\engine\\CellDopeEnum_Engine.exe"
    python run_desktop.py --engine-cmd "python D:\\path\\run_enum.py"
    python run_desktop.py --structure examples\\input_synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
import tempfile
import traceback
from pathlib import Path

def _app_root() -> Path:
    """Directory that owns ``runs/``, ``examples/`` and bundled docs.

    In a PyInstaller one-file build ``__file__`` points inside the temporary
    ``_MEIPASS`` extraction directory, so writing user results there would lose
    them when the app exits.  Frozen builds therefore use the directory that
    contains the .exe; source runs use the directory containing this script.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


PROJECT_ROOT = _app_root()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _safe_print(message: str) -> None:
    stream = sys.stdout
    if stream is None:
        return
    try:
        stream.write(message + "\n")
        stream.flush()
    except (OSError, ValueError, AttributeError):
        pass


def _show_fatal(title: str, message: str, detail: str | None = None) -> None:
    """Show a startup/exit error with a messagebox, even under ``pythonw``."""
    text = message
    if detail:
        text += f"\n\n技术细节：{detail}"
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(title, text)
        root.destroy()
        return
    except Exception:
        pass
    _safe_print(f"[{title}] {text}")
    if detail:
        _safe_print(detail)


def _write_crash_log(detail: str) -> Path | None:
    try:
        path = Path(tempfile.gettempdir()) / "celldopeenum_desktop_crash.log"
        path.write_text(detail, encoding="utf-8", errors="replace")
        return path
    except OSError:
        return None


def missing_dependencies() -> list[str]:
    """Return scientific engine dependencies that are not importable.

    ``importlib.util.find_spec`` only inspects the import system, so the GUI
    itself still never imports numpy/pymatgen/spglib at startup.
    """
    missing: list[str] = []
    for name in ("numpy", "pymatgen", "spglib"):
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError, AttributeError):
            found = False
        if not found:
            missing.append(name)
    return missing


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="晶胞掺杂构型枚举器 - 桌面图形界面（本地运行，无需浏览器/联网）",
    )
    parser.add_argument(
        "--engine-cmd",
        default=None,
        metavar="COMMAND",
        help=(
            "覆盖引擎命令，例如 \"python D:\\\\x\\\\run_enum.py\" 或 "
            "\"D:\\\\tools\\\\engine\\\\CellDopeEnum_Engine.exe\"。"
        ),
    )
    parser.add_argument(
        "--engine-cwd",
        default=None,
        metavar="DIR",
        help="引擎进程的工作目录（默认项目根目录）。",
    )
    parser.add_argument(
        "--structure",
        default=None,
        metavar="PATH",
        help="启动时预填未掺杂结构文件或目录路径。",
    )
    parser.add_argument(
        "--skip-dependency-check",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--version", action="store_true", help="显示版本号后退出。")
    parser.add_argument(
        "--write-defaults",
        default=None,
        metavar="PATH",
        help=argparse.SUPPRESS,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:  # argparse already printed usage/help
        return int(exc.code or 0)

    # Late imports: argparse/--version should work even on a broken install.
    from desktop import __version__
    from desktop.app import APP_TITLE, DesktopApp, enable_dpi_awareness
    from desktop.engine import is_frozen, parse_engine_cmd

    if args.version:
        _safe_print(f"{APP_TITLE} {__version__}")
        return 0

    if args.write_defaults:
        # Packaging self-check hook: lets a frozen .exe report where it will
        # write user results without opening a window or needing stdout.
        import json

        from desktop.validation import default_output_dir

        info = {
            "version": __version__,
            "frozen": bool(is_frozen()),
            "app_root": str(PROJECT_ROOT),
            "default_output_dir": str(default_output_dir(PROJECT_ROOT)),
            "engine_cmd": parse_engine_cmd(args.engine_cmd)
            if args.engine_cmd
            else None,
        }
        try:
            Path(args.write_defaults).write_text(
                json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            _safe_print(f"无法写入 {args.write_defaults}: {exc}")
            return 2
        return 0

    if args.engine_cmd:
        try:
            parse_engine_cmd(args.engine_cmd)
        except ValueError as exc:
            _show_fatal("启动参数错误", "--engine-cmd 无法解析。", str(exc))
            return 2

    # Source mode needs the scientific stack for run_enum.py.  A frozen build
    # ships engine/CellDopeEnum_Engine.exe and does not need Python packages, and
    # an explicit --engine-cmd means the user knows which engine they launch.
    if not is_frozen() and not args.engine_cmd and not args.skip_dependency_check:
        missing = missing_dependencies()
        if missing:
            _show_fatal(
                "缺少运行依赖",
                "缺少运行所需的科学计算依赖：" + ", ".join(missing) + "\n\n"
                "请在项目目录下运行：\n"
                "    python -m pip install -r requirements.txt\n\n"
                "安装完成后重新启动本程序。",
            )
            return 2

    try:
        import tkinter as tk
    except Exception as exc:  # pragma: no cover - Python without Tk
        _show_fatal(
            "无法启动图形界面",
            "当前 Python 没有可用的 tkinter。请在安装 Python 时勾选 "
            "\"tcl/tk and IDLE\"，或改用官方 python.org 安装包。",
            str(exc),
        )
        return 1

    enable_dpi_awareness()

    root = None
    app = None
    try:
        root = tk.Tk()
        root.title(APP_TITLE)
        root.minsize(1180, 800)
        try:
            root.state("zoomed")
        except tk.TclError:  # pragma: no cover - non-Windows / tests
            root.geometry("1240x860")

        engine_cmd = parse_engine_cmd(args.engine_cmd) if args.engine_cmd else None
        engine_cwd = Path(args.engine_cwd).expanduser().resolve() if args.engine_cwd else None
        app = DesktopApp(
            root,
            engine_cmd=engine_cmd,
            engine_cwd=engine_cwd if engine_cwd else PROJECT_ROOT,
        )
        app.pack(fill="both", expand=True)
        root.protocol("WM_DELETE_WINDOW", app.on_close)
        root.report_callback_exception = app.report_callback_exception

        if args.structure:
            app.structure_var.set(str(Path(args.structure).expanduser()))

        root.mainloop()
        return 0
    except Exception as exc:  # pragma: no cover - defensive
        detail = traceback.format_exc()
        crash_log = _write_crash_log(detail)
        message = "桌面程序启动失败。"
        if crash_log is not None:
            message += f"\n\n详细错误日志已写入：\n{crash_log}"
        _show_fatal("桌面程序错误", message, f"{type(exc).__name__}: {exc}")
        return 1
    finally:
        if app is not None:
            try:
                app.shutdown()
            except Exception:
                pass
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
