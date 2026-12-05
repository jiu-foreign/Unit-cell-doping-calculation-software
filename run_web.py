#!/usr/bin/env python
"""Start the local Web UI for the CellDopeEnum doping-configuration enumeration tool.

Usage:
    python run_web.py
    python run_web.py --port 8765
    python run_web.py --engine-cmd "python D:\\path\\to\\run_enum.py"

The server binds to 127.0.0.1 only and never accesses the internet.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="晶胞掺杂构型枚举工具 - 本地 Web UI",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（仅允许本机回环地址）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口")
    parser.add_argument("--debug", action="store_true", help="开启 Flask 调试模式")
    parser.add_argument(
        "--engine-cmd",
        default=None,
        help=(
            "覆盖默认引擎命令，默认使用 <当前Python> run_enum.py。"
            "例如 --engine-cmd \"python D:\\other\\run_enum.py\"（含空格路径请用引号包住整段命令）"
        ),
    )
    parser.add_argument(
        "--runs-dir",
        default=None,
        help="任务输出目录，默认 webapp/runs",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover - unusual streams
        pass

    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.host not in LOOPBACK_HOSTS:
        parser.error(
            f"出于安全考虑，--host 仅允许 {', '.join(sorted(LOOPBACK_HOSTS))}；"
            "本工具不应对局域网或互联网开放。"
        )
    if not (1 <= args.port <= 65535):
        parser.error("--port 必须在 1 到 65535 之间。")

    from webapp.app import create_app, DEFAULT_ENGINE, _engine_display, _normalize_engine_cmd
    from webapp.app import DEFAULT_RUNS_DIR

    config = {}
    if args.engine_cmd:
        try:
            config["ENGINE_CMD"] = _normalize_engine_cmd(args.engine_cmd)
        except ValueError as exc:
            parser.error(f"--engine-cmd 无效：{exc}")
    if args.runs_dir:
        config["RUNS_DIR"] = str(Path(args.runs_dir).expanduser().resolve())

    app = create_app(config)
    engine_cmd = app.config["ENGINE_CMD"]
    runs_dir = app.config["RUNS_DIR"]
    url = f"http://{args.host}:{args.port}/"

    print("=" * 72)
    print("晶胞掺杂构型枚举 - 本地 Web UI")
    print(f"访问地址：{url}")
    print(f"引擎命令：{_engine_display(engine_cmd)}")
    if _engine_display(engine_cmd) == _engine_display(_normalize_engine_cmd(None)):
        print(f"引擎脚本：{DEFAULT_ENGINE}（{'存在' if DEFAULT_ENGINE.is_file() else '不存在！'}）")
    print(f"任务目录：{runs_dir}")
    print(f"默认任务目录：{DEFAULT_RUNS_DIR}")
    print("仅本机可用，不会访问互联网。按 Ctrl+C 停止服务器。")
    print("=" * 72, flush=True)

    try:
        app.run(
            host=args.host,
            port=args.port,
            debug=bool(args.debug),
            use_reloader=False,
            threaded=True,
        )
    except OSError as exc:
        print(f"启动失败：无法监听 {args.host}:{args.port}（{exc}）。", file=sys.stderr)
        print("请换一个端口，例如：python run_web.py --port 8766", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover - interactive stop
        print("\n服务器已停止。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
