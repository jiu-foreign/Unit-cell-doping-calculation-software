"""Background engine process runner with streaming output and tree-kill cancel.

The GUI thread owns the :class:`queue.Queue`; the worker thread only appends
``("line", text)`` events and one final ``("done", RunResult)`` event.  This
keeps every Tk call on the main thread while still giving a live log.
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


@dataclass
class RunResult:
    """Outcome of a completed (or failed to start) engine process."""

    exit_code: int | None
    cancelled: bool
    out_dir: Path
    log_path: Path | None
    started_at: float
    finished_at: float
    error: str | None = None  # set when the process could not be started
    fallback_log: Path | None = None
    command: list[str] = field(default_factory=list)
    cwd: Path | None = None

    @property
    def elapsed_seconds(self) -> float:
        return max(0.0, self.finished_at - self.started_at)


class EngineRunner:
    """Runs the enumeration engine in a daemon thread.

    Parameters
    ----------
    events:
        Queue shared with the GUI.  Events are ``("line", str)`` and
        ``("done", RunResult)``.
    line_limit:
        Engine output is unbounded in theory; the log file gets everything, but
        the UI queue drops lines after this many to keep the UI responsive.
    """

    def __init__(self, events: queue.Queue, line_limit: int = 20000):
        self.events = events
        self.line_limit = line_limit
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._line_count = 0
        self._started_at = 0.0

    # -- state ------------------------------------------------------------
    @property
    def is_running(self) -> bool:
        thread = self._thread
        return bool(thread is not None and thread.is_alive())

    @property
    def pid(self) -> int | None:
        proc = self._proc
        return proc.pid if proc is not None else None

    @property
    def started_at(self) -> float:
        return self._started_at

    # -- lifecycle --------------------------------------------------------
    def start(
        self,
        cmd: list[str],
        cwd: Path,
        out_dir: Path,
        log_path: Path,
    ) -> None:
        """Start the engine.  Raises ``RuntimeError`` if already running."""
        if self.is_running:
            raise RuntimeError("引擎已经在运行中。")
        self._cancel.clear()
        self._line_count = 0
        self._started_at = time.time()
        self._thread = threading.Thread(
            target=self._run,
            args=(list(cmd), Path(cwd), Path(out_dir), Path(log_path)),
            name="desktop-engine-runner",
            daemon=True,
        )
        self._thread.start()

    def cancel(self) -> bool:
        """Terminate the engine process tree.  Returns True if a kill was sent."""
        self._cancel.set()
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return False
        self._emit_line("[桌面端] 正在终止引擎进程树…")
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                    timeout=15,
                )
            else:  # pragma: no cover - Windows-only product, but stay portable
                proc.terminate()
            return True
        except (OSError, subprocess.SubprocessError) as exc:
            self._emit_line(f"[桌面端] 终止进程失败：{exc}")
            try:
                proc.kill()
            except OSError:
                pass
            return False

    def wait(self, timeout: float | None = None) -> bool:
        """Join the worker thread (used by tests / shutdown)."""
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    # -- internals --------------------------------------------------------
    def _emit_line(self, text: str) -> None:
        if text is None:
            return
        self.events.put(("line", str(text)))

    def _emit_done(self, result: RunResult) -> None:
        self.events.put(("done", result))

    def _run(self, cmd: list[str], cwd: Path, out_dir: Path, log_path: Path) -> None:
        started_at = self._started_at
        log_handle = None
        temp_log: Path | None = None
        final_log: Path | None = None
        error: str | None = None
        exit_code: int | None = None
        try:
            out_dir.parent.mkdir(parents=True, exist_ok=True)
            # Write the live desktop log outside the engine output dir first:
            # with --overwrite the engine deletes everything inside out_dir,
            # and a file opened by us would make that deletion fail on Windows.
            temp_log = out_dir.parent / f".{out_dir.name}.desktop.log.tmp"
            try:
                log_handle = open(temp_log, "w", encoding="utf-8", errors="replace", newline="\n")
            except OSError:
                temp_log = None
                log_handle = None

            header = [
                "=" * 78,
                "晶胞掺杂构型枚举器 - 桌面端运行日志",
                f"开始时间: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(started_at))}",
                f"工作目录: {cwd}",
                f"输出目录: {out_dir}",
                f"命令: {subprocess.list2cmdline(cmd)}",
                "=" * 78,
            ]
            for line in header:
                if log_handle is not None:
                    log_handle.write(line + "\n")
                    log_handle.flush()
                self._emit_line(line)

            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            env["PYTHONUNBUFFERED"] = "1"

            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(cwd),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    env=env,
                    creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                    close_fds=True,
                )
            except OSError as exc:
                error = f"无法启动引擎进程：{exc}"
                self._emit_line(f"[桌面端] {error}")
                exit_code = None
                return

            with self._lock:
                self._proc = proc

            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                if log_handle is not None:
                    log_handle.write(line + "\n")
                    log_handle.flush()
                self._line_count += 1
                if self._line_count <= self.line_limit:
                    self._emit_line(line)

            exit_code = proc.wait()
            footer = [
                "=" * 78,
                f"结束时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
                f"退出码: {exit_code}",
                f"是否取消: {'是' if self._cancel.is_set() else '否'}",
                "=" * 78,
            ]
            for line in footer:
                if log_handle is not None:
                    log_handle.write(line + "\n")
                    log_handle.flush()
                self._emit_line(line)
        except Exception as exc:  # pragma: no cover - defensive
            error = f"桌面端运行器异常：{type(exc).__name__}: {exc}"
            self._emit_line(f"[桌面端] {error}")
        finally:
            with self._lock:
                proc = self._proc
                self._proc = None
            try:
                if log_handle is not None:
                    log_handle.close()
            except OSError:  # pragma: no cover
                pass

            # Move the live log into the final <run_dir>/desktop.log location.
            if temp_log is not None:
                try:
                    out_dir.mkdir(parents=True, exist_ok=True)
                    final_log = Path(log_path)
                    final_log.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.replace(temp_log, final_log)
                    except OSError:
                        # Different drive/permission issue: copy instead.
                        import shutil

                        shutil.copyfile(temp_log, final_log)
                except OSError:
                    final_log = None
            fallback_log = final_log if final_log is not None else temp_log

            result = RunResult(
                exit_code=exit_code if error is None else None,
                cancelled=self._cancel.is_set(),
                out_dir=out_dir,
                log_path=fallback_log,
                started_at=started_at,
                finished_at=time.time(),
                error=error,
                fallback_log=temp_log if fallback_log is None else None,
                command=cmd,
                cwd=cwd,
            )
            self._emit_done(result)
