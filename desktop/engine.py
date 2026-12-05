"""Engine command resolution and Windows shell helpers.

The GUI never imports the scientific engine (``dopenum`` / ``pymatgen`` /
``spglib``); it only launches it as a subprocess.  This module owns:

* locating the default engine command in **source** and **frozen** (PyInstaller
  style) deployments;
* parsing ``--engine-cmd`` strings from the command line;
* small helpers to reveal files in Windows Explorer / open them with the
  default application.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

#: Project root when running from source (``desktop/`` -> project root).
PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: Windowless subprocess flag (0 on non-Windows platforms).
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class EngineNotFound(RuntimeError):
    """Raised when the enumeration engine executable/script cannot be found."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def is_frozen() -> bool:
    """True when running inside a packaged/frozen distribution."""
    return bool(getattr(sys, "frozen", False))


def default_engine_cmd(project_root: Path | None = None) -> tuple[list[str], Path]:
    """Return ``(argv, cwd)`` for the default enumeration engine.

    * Source mode: ``[python, <project>/run_enum.py]``, cwd = project root.
    * Frozen mode: ``<app dir>/engine/CellDopeEnum_Engine.exe``, cwd = app dir.

    Raises :class:`EngineNotFound` with a user-readable Chinese message when the
    engine cannot be located.
    """
    if is_frozen():
        app_dir = Path(sys.executable).resolve().parent
        engine_exe = app_dir / "engine" / "CellDopeEnum_Engine.exe"
        if not engine_exe.is_file():
            raise EngineNotFound(
                "找不到随程序打包的枚举引擎：\n"
                f"{engine_exe}\n\n"
                "请重新解压/安装完整发行包（engine 子目录必须与程序放在一起），"
                "或使用 --engine-cmd 指定引擎命令。"
            )
        return [str(engine_exe)], app_dir

    root = Path(project_root) if project_root else PROJECT_ROOT
    script = (root / "run_enum.py").resolve()
    if not script.is_file():
        raise EngineNotFound(
            "找不到枚举引擎脚本：\n"
            f"{script}\n\n"
            "请从项目根目录启动本程序（start_desktop.bat 会做 cd /d \"%~dp0\"），"
            "或用 --engine-cmd 指定引擎命令。"
        )
    return [sys.executable, str(script)], root.resolve()


def _split_command_line(text: str) -> list[str]:
    """Split a Windows-style command line, keeping backslashes intact.

    ``shlex.split(posix=True)`` eats backslashes (``C:\\x`` -> ``C:x``) which is
    unacceptable for Windows paths, so a tiny quote-aware splitter is used.
    Single/double quotes group arguments; a backslash only escapes a quote
    character.  Unbalanced quotes raise ``ValueError``.
    """
    args: list[str] = []
    current: list[str] = []
    quote: str | None = None
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if quote is not None:
            if char == quote:
                quote = None
            elif char == "\\" and index + 1 < length and text[index + 1] == quote:
                current.append(quote)
                index += 1
            else:
                current.append(char)
        else:
            if char in ("'", '"'):
                quote = char
            elif char.isspace():
                if current:
                    args.append("".join(current))
                    current = []
            else:
                current.append(char)
        index += 1
    if quote is not None:
        raise ValueError("命令中的引号没有闭合。")
    if current:
        args.append("".join(current))
    return args


def parse_engine_cmd(text: str) -> list[str]:
    """Parse an ``--engine-cmd`` string into argv (raises ``ValueError``)."""
    argv = _split_command_line(str(text or "").strip())
    if not argv:
        raise ValueError("--engine-cmd 不能为空。")
    return argv


def engine_command_problem(cmd: list[str], cwd: Path) -> str | None:
    """Return a user-readable problem string, or ``None`` if the engine exists.

    Handles both ``python script.py`` commands and direct executables, without
    launching anything.
    """
    if not cmd:
        return "引擎命令为空。"
    first = Path(cmd[0])
    looks_like_python = first.name.lower().startswith("python")
    if looks_like_python and len(cmd) >= 2:
        script = Path(cmd[1])
        if not script.is_absolute():
            script = Path(cwd) / script
        if script.suffix.lower() in (".py", ".pyw", ".exe") and not script.is_file():
            return f"找不到引擎脚本：{script}"
        if script.suffix.lower() not in (".py", ".pyw", ".exe") and not first.is_file():
            return f"找不到 Python 解释器：{first}"
        return None
    if first.is_absolute() or os.sep in cmd[0] or "/" in cmd[0]:
        candidate = first if first.is_absolute() else Path(cwd) / first
        if not candidate.is_file():
            return f"找不到引擎可执行文件：{candidate}"
        return None
    # Bare executable name: let the OS resolve it via PATH.
    return None


def format_command(cmd: list[str]) -> str:
    """Readable one-line representation of an argv list (Windows quoting)."""
    if not cmd:
        return ""
    return subprocess.list2cmdline(cmd)


def open_in_explorer(path: Path) -> None:
    """Open a file's containing folder with the file selected in Explorer."""
    path = Path(path)
    if path.is_file():
        subprocess.Popen(
            ["explorer", "/select,", str(path)],
            creationflags=CREATE_NO_WINDOW,
            close_fds=True,
        )
    else:
        open_with_default_app(path)


def open_with_default_app(path: Path) -> None:
    """Open a file/folder with the Windows default application."""
    path = Path(path)
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606
        return
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, str(path)])
