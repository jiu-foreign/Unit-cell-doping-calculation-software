"""Reading and presenting ``summary.json`` produced by the enumeration engine.

The engine writes a rich JSON document; the GUI only needs a stable view of it.
This module is pure Python (no Tk, no engine imports) so it can be unit-tested.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

#: card key -> Chinese title (order matters: results grid fills in this order).
CARD_TITLES: tuple[tuple[str, str], ...] = (
    ("host", "基体"),
    ("spacegroup", "空间群"),
    ("supercell", "超晶胞"),
    ("n_sr", "可替代位点数"),
    ("raw", "原始组合数"),
    ("unique", "对称唯一构型"),
    ("output_rows", "输出套数"),
    ("merged", "指纹合并组"),
    ("degeneracy", "简并度范围"),
    ("elapsed", "引擎耗时"),
)


class SummaryError(Exception):
    """Raised for a summary file that exists but cannot be used."""


def load_summary(path: Path) -> tuple[dict | None, str | None]:
    """Load ``summary.json``.

    Returns ``(summary, problem)`` where ``problem`` is ``None``, ``"missing"``
    or a human-readable Chinese string for malformed/unreadable JSON.
    """
    path = Path(path)
    if not path.is_file():
        return None, "missing"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return None, f"无法读取 summary.json：{exc}"
    if not text.strip():
        return None, "summary.json 是空文件。"
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"summary.json 不是合法 JSON（第 {exc.lineno} 行）：{exc.msg}"
    if not isinstance(data, dict):
        return None, "summary.json 的顶层内容不是 JSON 对象。"
    return data, None


def format_int(value) -> str:
    """Format an integer-ish value with thousands separators, or ``-``."""
    if value is None or value == "":
        return "-"
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return str(value)
    return f"{number:,}"


def format_number(value) -> str:
    """Format an arbitrary numeric summary value."""
    if value is None or value == "":
        return "-"
    if isinstance(value, bool):
        return "是" if value else "否"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(number):
        return str(value)
    if number.is_integer():
        return f"{int(number):,}"
    return f"{number:g}"


def format_duration(seconds) -> str:
    """Human friendly duration: ``0.8 s`` / ``1 min 23 s``."""
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(value) or value < 0:
        return "-"
    if value < 60:
        return f"{value:.1f} s"
    minutes, secs = divmod(int(round(value)), 60)
    if minutes < 60:
        return f"{minutes} min {secs:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


def _section(summary: dict, key: str) -> dict:
    value = summary.get(key)
    return value if isinstance(value, dict) else {}


def error_info(summary: dict | None) -> dict | None:
    """Return ``{"code", "message", "hint"}`` for an error summary, else None."""
    if not isinstance(summary, dict):
        return None
    raw = summary.get("error")
    if not isinstance(raw, dict):
        if str(summary.get("status") or "") == "error":
            return {"code": "UNKNOWN", "message": "引擎报告失败，但没有给出错误详情。", "hint": ""}
        return None
    code = str(raw.get("code") or "UNKNOWN")
    message = str(raw.get("message") or "引擎报告了一个未知错误。")
    hint = ""
    try:
        from .validation import ERROR_HINTS

        hint = ERROR_HINTS.get(code, "")
    except Exception:  # pragma: no cover - defensive only
        hint = ""
    return {"code": code, "message": message, "hint": hint}


def truncation_message(summary: dict) -> str | None:
    """Return a red-warning string when the run was truncated, else None."""
    stats = _section(summary, "stats")
    if not stats.get("truncated"):
        return None
    max_output = stats.get("max_output")
    limit = format_int(max_output) if max_output else "指定上限"
    unique = format_int(stats.get("unique_configurations"))
    written = format_int(stats.get("output_rows"))
    return (
        "⚠ 本次为截断输出：对称唯一构型共 "
        f"{unique} 个，仅写出前 {written} 套（上限 {limit}）。"
        "这不是全量穷举结果，报告与 CSV 中已标注，请勿据此声称完整枚举。"
    )


def card_values(summary: dict) -> dict[str, str]:
    """Map :data:`CARD_TITLES` keys to display strings."""
    source = _section(summary, "input")
    stats = _section(summary, "stats")
    supercell = source.get("supercell")
    if isinstance(supercell, (list, tuple)) and len(supercell) == 3:
        supercell_text = " × ".join(str(int(item)) for item in supercell)
    else:
        supercell_text = "-"

    deg_min = stats.get("degeneracy_min")
    deg_max = stats.get("degeneracy_max")
    if deg_min is None and deg_max is None:
        degeneracy = "-"
    elif deg_min == deg_max:
        degeneracy = format_int(deg_min)
    else:
        degeneracy = f"{format_int(deg_min)} – {format_int(deg_max)}"

    merged_groups = stats.get("merged_fingerprint_groups")
    merged_removed = stats.get("merged_removed")
    if merged_groups:
        merged = f"{format_int(merged_groups)} 组"
        if merged_removed:
            merged += f"（少写 {format_int(merged_removed)} 套）"
    else:
        merged = "无"

    spacegroup = source.get("spacegroup") or "-"
    it_number = source.get("it_number")
    if it_number:
        spacegroup = f"{spacegroup} (#{it_number})"

    n_sr = source.get("n_sub_supercell")
    if n_sr is None:
        n_sr = source.get("n_sr_supercell")
    if n_sr is None:
        n_sr = source.get("n_sub_parent")
    if n_sr is None:
        n_sr = source.get("n_sr_parent")
    if n_sr is not None:
        n_sr = format_int(n_sr)
    else:
        n_sr = "-"

    return {
        "host": str(source.get("host") or "-"),
        "spacegroup": str(spacegroup),
        "supercell": supercell_text,
        "n_sr": n_sr,
        "raw": format_int(stats.get("raw_combinations")),
        "unique": format_int(stats.get("unique_configurations")),
        "output_rows": format_int(stats.get("output_rows")),
        "merged": merged,
        "degeneracy": degeneracy,
        "elapsed": format_duration(summary.get("elapsed_seconds")),
    }


def class_rows(summary: dict) -> list[dict]:
    """Normalize ``classes[]`` entries for the Sr-site Treeview."""
    rows: list[dict] = []
    for item in summary.get("classes") or []:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "id": item.get("id"),
                "wyckoff": item.get("wyckoff") or "-",
                "multiplicity": item.get("multiplicity"),
                "cn": item.get("cn"),
                "mean_bond": item.get("mean_bond"),
                "min_bond": item.get("min_bond"),
                "max_bond": item.get("max_bond"),
            }
        )
    return rows


def _file_list(raw) -> list[str]:
    """Normalize the several ``files`` shapes into a list of relative paths."""
    if isinstance(raw, dict):
        # legacy/stub shape: {"cif": "structures/x.cif", ...}
        return [str(value) for value in raw.values() if value]
    if isinstance(raw, str):
        return [part for part in raw.split(";") if part]
    if isinstance(raw, (list, tuple)):
        return [str(part) for part in raw if part]
    return []


def config_rows(summary: dict) -> list[dict]:
    """Normalize ``configs[]`` entries for the configurations Treeview."""
    rows: list[dict] = []
    for item in summary.get("configs") or []:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "id": item.get("id"),
                "signature_short": item.get("signature_short") or "-",
                "formula": item.get("formula") or "-",
                "spacegroup": item.get("spacegroup") or "-",
                "spacegroup_number": item.get("spacegroup_number"),
                "net_charge": item.get("net_charge"),
                "degeneracy": item.get("degeneracy"),
                "files": _file_list(item.get("files")),
            }
        )
    return rows


def warnings_list(summary: dict) -> list[str]:
    """Normalize ``warnings[]`` into stripped strings."""
    warnings: list[str] = []
    for item in summary.get("warnings") or []:
        text = str(item).strip()
        if text:
            warnings.append(text)
    return warnings


def output_dir_from_summary(summary: dict, fallback: Path) -> Path:
    """Best-effort output directory from the summary, else the fallback."""
    raw = summary.get("run_dir")
    if raw:
        try:
            candidate = Path(str(raw))
            if candidate.is_dir():
                return candidate
        except OSError:  # pragma: no cover
            pass
    return Path(fallback)
