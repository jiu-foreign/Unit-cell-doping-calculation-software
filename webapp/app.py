"""Local Flask Web UI for the CellDopeEnum doping-configuration enumeration engine.

The application wraps ``python run_enum.py ...`` in a background subprocess and
shows status, log tail, results and downloads in a single-page browser UI.
It is intended to run on 127.0.0.1 only and never accesses the internet.
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

WEBAPP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WEBAPP_DIR.parent
if str(PROJECT_ROOT) not in sys.path:  # allow importing the engine package
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_RUNS_DIR = WEBAPP_DIR / "runs"
DEFAULT_ENGINE = PROJECT_ROOT / "run_enum.py"

ALLOWED_STRUCTURE_EXT = {".xsd", ".cif"}
COMPENSATION_CHOICES = {"vacancy", "Li", "Na", "K", "none"}
COMPENSATION_LABELS = {
    "vacancy": "空位补偿（2 个三价掺杂 : 1 个 Sr 空位）",
    "Li": "Li 补偿",
    "Na": "Na 补偿",
    "K": "K 补偿",
    "none": "不补偿",
}
COMPENSATION_OPTIONS = [
    ("vacancy", COMPENSATION_LABELS["vacancy"]),
    ("Li", COMPENSATION_LABELS["Li"]),
    ("Na", COMPENSATION_LABELS["Na"]),
    ("K", COMPENSATION_LABELS["K"]),
    ("none", COMPENSATION_LABELS["none"]),
]
STATUS_LABELS = {
    "queued": "排队中",
    "running": "运行中",
    "done": "已完成",
    "error": "出错",
}
FORMAT_TOKENS = {"cif", "xsd", "poscar"}
MAX_FORMATS = 3
JOB_ID_RE = re.compile(r"^[0-9a-f]{12}$")
ELEMENT_RE = re.compile(r"^[A-Z][a-z]?$")
MAX_DOPANT_ROWS = 8
COMMON_ELEMENTS = [
    "Eu", "Ba", "Li", "Na", "K", "Ca", "Mg", "Sr", "Y", "La", "Ce", "Pr", "Nd",
    "Sm", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu", "Mn", "Fe", "Co", "Ni",
    "Cu", "Zn", "Al", "Ga", "In", "Bi", "Pb", "Sn", "Ti", "Zr", "Hf", "Nb", "Ta",
    "W", "Mo", "V", "Cr", "Si", "B", "P", "N", "F", "Cl", "S",
]
MAX_LOG_TAIL = 20000


# ---------------------------------------------------------------------------
# small generic helpers
# ---------------------------------------------------------------------------
def _iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _fmt_value(value) -> str:
    """Jinja filter: render arbitrary summary values as readable Chinese text."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        if not math.isfinite(value):
            return str(value)
        if value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.6g}"
    if isinstance(value, dict):
        return "，".join(f"{k}={_fmt_value(v)}" for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return "，".join(_fmt_value(v) for v in value)
    return str(value)


def _occ_text(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, dict):
        parts = []
        for key, inner in value.items():
            parts.append(f"{key}: {_fmt_value(inner)}")
        return "; ".join(parts) if parts else "—"
    return _fmt_value(value)


def _human_size(num: int) -> str:
    size = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} GB"


def _split_engine_cmd(text: str) -> list[str]:
    text = (text or "").strip()
    if not text:
        raise ValueError("engine-cmd must not be empty")
    try:
        tokens = shlex.split(text, posix=(os.name != "nt"))
    except ValueError:
        tokens = [text]
    if os.name == "nt":
        cleaned = []
        for token in tokens:
            if len(token) >= 2 and token[0] == '"' and token[-1] == '"':
                token = token[1:-1]
            cleaned.append(token)
        tokens = cleaned
    return [t for t in tokens if t]


def _normalize_engine_cmd(raw) -> list[str]:
    if raw is None:
        return [sys.executable, str(DEFAULT_ENGINE)]
    if isinstance(raw, (list, tuple)):
        return [str(item) for item in raw]
    return _split_engine_cmd(str(raw))


def _tail_text(path: Path, limit: int = MAX_LOG_TAIL) -> str:
    if not path.is_file():
        return ""
    try:
        size = path.stat().st_size
        with open(path, "rb") as handle:
            if size > limit * 6:
                handle.seek(size - limit * 6)
            data = handle.read()
    except OSError:
        return ""
    text = data.decode("utf-8", errors="replace")
    if len(text) > limit:
        text = text[-limit:]
    return text


def _write_meta(job_dir: Path, meta: dict) -> None:
    meta["updated_at"] = _iso_now()
    tmp = job_dir / "meta.json.tmp"
    tmp.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    os.replace(tmp, job_dir / "meta.json")


def _read_meta(job_dir: Path) -> dict | None:
    path = job_dir / "meta.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _load_summary(path: Path) -> tuple[dict | None, str | None]:
    """Return (summary, problem). problem is None, 'missing' or 'invalid'."""
    if not path.is_file():
        return None, "missing"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None, "invalid"
    if not isinstance(data, dict):
        return None, "invalid"
    return data, None


def _rel_within(base: Path, target: Path) -> str | None:
    try:
        base_res = base.resolve()
        target_res = target.resolve()
    except OSError:
        return None
    try:
        rel = target_res.relative_to(base_res)
    except ValueError:
        return None
    return rel.as_posix()


def _path_links(value, out_dir: Path) -> list[dict]:
    """Turn summary path fields (str/list/dict) into safe download links."""
    links: list[dict] = []
    if value is None:
        return links
    if isinstance(value, dict):
        candidates = list(value.items())
    elif isinstance(value, (list, tuple)):
        candidates = [(None, item) for item in value]
    else:
        candidates = [(None, value)]
    for label_hint, item in candidates:
        if not isinstance(item, (str, os.PathLike)):
            continue
        raw = str(item).strip()
        if not raw:
            continue
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = out_dir / candidate
        rel = _rel_within(out_dir, candidate)
        if rel is None:
            continue
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        name = resolved.name
        label = f"{label_hint}: {name}" if label_hint else name
        links.append(
            {"rel": rel, "name": name, "label": label, "exists": resolved.is_file()}
        )
    # de-duplicate by relative path, keeping the first label
    seen = set()
    unique = []
    for link in links:
        if link["rel"] in seen:
            continue
        seen.add(link["rel"])
        unique.append(link)
    return unique


def _list_output_files(out_dir: Path, limit: int = 400) -> dict:
    if not out_dir.is_dir():
        return {"files": [], "total": 0, "truncated": False}
    collected = []
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = _rel_within(out_dir, path)
        if rel is None:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        collected.append(
            {"rel": rel, "name": path.name, "size": size, "size_h": _human_size(size)}
        )
    return {
        "files": collected[:limit],
        "total": len(collected),
        "truncated": len(collected) > limit,
    }


# ---------------------------------------------------------------------------
# form handling / validation
# ---------------------------------------------------------------------------
def _default_form_state() -> dict:
    return {
        "server_path": "",
        "na": "1",
        "nb": "1",
        "nc": "1",
        "compensation": "vacancy",
        "dopants": [
            {"element": "Eu", "valence": "3", "value": "2", "unit": "count"},
            {"element": "Ba", "valence": "2", "value": "2", "unit": "count"},
        ],
        "advanced": {
            "max_output": "",
            "max_combinations": "",
            "symprec": "",
            "cn_cutoff": "",
            "formats": "cif,xsd,poscar",
            "geometry_only": False,
            "allow_sr2sio4": False,
            "allow_extra": False,
        },
    }


def _read_form_state(form) -> dict:
    elements = form.getlist("dopant_element")
    valences = form.getlist("dopant_valence")
    values = form.getlist("dopant_value")
    units = form.getlist("dopant_unit")
    rows = []
    if elements:
        for idx in range(len(elements)):
            rows.append(
                {
                    "element": (elements[idx] if idx < len(elements) else "").strip(),
                    "valence": (valences[idx] if idx < len(valences) else "").strip(),
                    "value": (values[idx] if idx < len(values) else "").strip(),
                    "unit": (units[idx] if idx < len(units) else "count").strip()
                    or "count",
                }
            )
    formats = (form.get("adv_formats") or "").strip()
    return {
        "server_path": (form.get("server_path") or "").strip(),
        "na": (form.get("na") or "").strip(),
        "nb": (form.get("nb") or "").strip(),
        "nc": (form.get("nc") or "").strip(),
        "compensation": (form.get("compensation") or "vacancy").strip(),
        "dopants": rows,
        "advanced": {
            "max_output": (form.get("adv_max_output") or "").strip(),
            "max_combinations": (form.get("adv_max_combinations") or "").strip(),
            "symprec": (form.get("adv_symprec") or "").strip(),
            "cn_cutoff": (form.get("adv_cn_cutoff") or "").strip(),
            "formats": formats,
            "geometry_only": bool(form.get("adv_geometry_only")),
            "allow_sr2sio4": bool(form.get("adv_allow_sr2sio4")),
            "allow_extra": bool(form.get("adv_allow_extra")),
        },
    }


def _advanced_is_open(state: dict) -> bool:
    adv = state.get("advanced") or {}
    if adv.get("geometry_only") or adv.get("allow_sr2sio4") or adv.get("allow_extra"):
        return True
    if any(
        (adv.get(key) or "").strip()
        for key in ("max_output", "max_combinations", "symprec", "cn_cutoff")
    ):
        return True
    return (adv.get("formats") or "") not in ("", "cif,xsd,poscar")


def _parse_int_field(text: str, label: str, lo: int, hi: int, errors: list[str]) -> int | None:
    text = (text or "").strip()
    if not text:
        errors.append(f"{label}不能为空。")
        return None
    try:
        value = int(text)
    except ValueError:
        errors.append(f"{label}必须是整数（当前为“{text}”）。")
        return None
    if value < lo or value > hi:
        errors.append(f"{label}必须在 {lo} 到 {hi} 之间（当前为 {value}）。")
        return None
    return value


def _parse_optional_int(text: str, label: str, lo: int, errors: list[str]) -> int | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        value = int(text)
    except ValueError:
        errors.append(f"{label}必须是整数（当前为“{text}”）。")
        return None
    if value < lo:
        errors.append(f"{label}必须大于等于 {lo}（当前为 {value}）。")
        return None
    return value


def _parse_optional_float(text: str, label: str, lo: float, hi: float, errors: list[str]) -> float | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        errors.append(f"{label}必须是数字（当前为“{text}”）。")
        return None
    if not math.isfinite(value):
        errors.append(f"{label}必须是有限数字。")
        return None
    if value <= lo or value > hi:
        errors.append(f"{label}必须大于 {lo} 且不超过 {hi}（当前为 {value}）。")
        return None
    return value


def _validate_state(state: dict, has_upload: bool, max_upload_mb: int | None = None) -> tuple[dict | None, list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    # -- structure source ---------------------------------------------------
    server_path = state["server_path"]
    if has_upload and server_path:
        errors.append("请只选择一种结构来源：上传文件或服务器端路径，二者不要同时填写。")
    if not has_upload and not server_path:
        errors.append("请上传结构文件（.xsd / .cif），或填写服务器端的结构文件 / 目录路径。")

    structure = None
    if server_path:
        candidate = Path(server_path)
        if not candidate.exists():
            errors.append(f"服务器端路径不存在：{server_path}")
        elif candidate.is_dir():
            structure = {
                "source": "server",
                "kind": "dir",
                "path": str(candidate.resolve()),
                "display": f"{server_path}（目录）",
            }
        elif candidate.suffix.lower() not in ALLOWED_STRUCTURE_EXT:
            errors.append(
                f"服务器端文件类型不受支持：{candidate.name}（仅支持 .xsd / .cif，或包含它们的目录）。"
            )
        else:
            structure = {
                "source": "server",
                "kind": "file",
                "path": str(candidate.resolve()),
                "display": server_path,
            }

    # -- supercell ----------------------------------------------------------
    na = _parse_int_field(state["na"], "超胞 a 方向倍数", 1, 20, errors)
    nb = _parse_int_field(state["nb"], "超胞 b 方向倍数", 1, 20, errors)
    nc = _parse_int_field(state["nc"], "超胞 c 方向倍数", 1, 20, errors)

    # -- doping -------------------------------------------------------------
    dopants: list[dict] = []
    seen_elements: dict[str, int] = {}
    for idx, row in enumerate(state["dopants"], start=1):
        element_raw = row["element"].strip()
        valence_raw = row["valence"].strip()
        value_raw = row["value"].strip()
        unit = row["unit"].strip() or "count"
        if not element_raw and not valence_raw and not value_raw:
            continue  # completely empty row: ignore (JS added blank row)
        if idx > MAX_DOPANT_ROWS:
            errors.append(f"最多支持 {MAX_DOPANT_ROWS} 行掺杂设置。")
            break
        if not element_raw:
            errors.append(f"第 {idx} 行：请填写掺杂元素符号（例如 Eu）。")
            continue
        element = element_raw[:1].upper() + element_raw[1:].lower()
        if not ELEMENT_RE.match(element):
            errors.append(f"第 {idx} 行：元素符号“{element_raw}”格式不正确（例如 Eu、Ba）。")
            continue
        if element in seen_elements:
            errors.append(f"第 {idx} 行：元素 {element} 重复（已出现在第 {seen_elements[element]} 行），请合并为一行。")
            continue
        if element in ("Sr", "Si", "O"):
            errors.append(
                f"第 {idx} 行：掺杂元素不能是母体元素 Sr / Si / O（本工具只枚举 Sr 位取代）。"
            )
            continue
        if unit not in ("count", "at%"):
            errors.append(f"第 {idx} 行：单位必须是“个数”或“at%”。")
            continue
        try:
            valence = int(valence_raw)
        except ValueError:
            errors.append(f"第 {idx} 行：价态必须是整数（当前为“{valence_raw}”）。")
            continue
        if valence < 1 or valence > 8:
            errors.append(f"第 {idx} 行：价态必须在 1 到 8 之间（当前为 {valence}）。")
            continue
        try:
            value = float(value_raw)
        except ValueError:
            errors.append(f"第 {idx} 行：掺杂量必须是数字（当前为“{value_raw}”）。")
            continue
        if not math.isfinite(value) or value <= 0:
            errors.append(f"第 {idx} 行：掺杂量必须为正数。")
            continue
        if unit == "count":
            rounded = round(value)
            if abs(value - rounded) > 1e-6:
                errors.append(f"第 {idx} 行：以“个数”为单位时掺杂量必须是整数（当前为 {value_raw}）。")
                continue
            count = int(rounded)
            if count < 1:
                errors.append(f"第 {idx} 行：掺杂个数至少为 1。")
                continue
        else:
            if value > 100:
                errors.append(f"第 {idx} 行：at% 不能超过 100（当前为 {value}）。")
                continue
            count = 0  # filled by at% conversion later
        seen_elements[element] = idx
        dopants.append(
            {
                "element": element,
                "valence": valence,
                "value": value,
                "unit": unit,
                "count": count,
                "row": idx,
            }
        )
    if not state["dopants"]:
        errors.append("至少需要添加一个掺杂元素（例如 Eu3+）。")
    if not dopants and state["dopants"]:
        pass  # specific row errors already reported

    if any(row["unit"] == "at%" for row in dopants) and structure and structure["kind"] == "dir":
        errors.append("使用 at%（相对 Sr 位点）单位时，结构来源必须是单个 .xsd / .cif 文件，暂不支持目录。")

    # -- compensation -------------------------------------------------------
    compensation = state["compensation"] or "vacancy"
    if compensation not in COMPENSATION_CHOICES:
        errors.append(f"未知的电荷补偿方式：{compensation}")
        compensation = "vacancy"

    # -- advanced -----------------------------------------------------------
    advanced = state["advanced"]
    max_output = _parse_optional_int(advanced["max_output"], "最大输出构型数", 1, errors)
    max_combinations = _parse_optional_int(
        advanced["max_combinations"], "最大组合数", 1, errors
    )
    symprec = _parse_optional_float(advanced["symprec"], "对称性容差 symprec", 0.0, 10.0, errors)
    cn_cutoff = _parse_optional_float(advanced["cn_cutoff"], "配位数截断 cn-cutoff", 0.0, 20.0, errors)
    formats_raw = (advanced["formats"] or "").strip()
    formats = None
    if formats_raw:
        tokens = [token.strip().lower() for token in formats_raw.split(",") if token.strip()]
        bad = [token for token in tokens if token not in FORMAT_TOKENS]
        if bad:
            errors.append("输出格式只能包含 cif、xsd、poscar，并用英文逗号分隔。")
        elif not tokens:
            errors.append("输出格式不能为空（可留空以使用引擎默认值）。")
        else:
            deduped = []
            for token in tokens:
                if token not in deduped:
                    deduped.append(token)
            formats = ",".join(deduped[:MAX_FORMATS])

    if errors:
        return None, errors

    params = {
        "structure": structure,
        "supercell": [na, nb, nc],
        "dopants": dopants,
        "compensation": compensation,
        "advanced": {
            "max_output": max_output,
            "max_combinations": max_combinations,
            "symprec": symprec,
            "cn_cutoff": cn_cutoff,
            "formats": formats,
            "geometry_only": bool(advanced["geometry_only"]),
            "allow_sr2sio4": bool(advanced["allow_sr2sio4"]),
            "allow_extra": bool(advanced["allow_extra"]),
        },
        "warnings": warnings,
        "n_sr": None,
    }
    return params, []


def _finalize_dopant_counts(params: dict) -> list[str]:
    """Fill ``count`` for count/at% dopants; at% needs the parent structure."""
    errors: list[str] = []
    supercell = params["supercell"]
    needs_sr = any(row["unit"] == "at%" for row in params["dopants"])
    structure_path = params["structure"]["path"]
    if needs_sr:
        try:
            from dopenum.model import read_structure  # local import: only needed for at%
        except Exception as exc:  # pragma: no cover - engine package broken
            return [f"无法导入 dopenum 以换算 at%：{exc}"]
        try:
            crystal = read_structure(structure_path)
        except Exception as exc:
            return [f"无法解析结构文件以换算 at%：{exc}"]
        n_sr_parent = sum(1 for element in crystal.elements if element == "Sr")
        if n_sr_parent <= 0:
            return ["结构中未找到 Sr 位点，无法使用 at% 单位。"]
        n_sr = n_sr_parent * int(supercell[0]) * int(supercell[1]) * int(supercell[2])
        params["n_sr"] = n_sr
        for row in params["dopants"]:
            if row["unit"] != "at%":
                continue
            count = int(math.floor(row["value"] / 100.0 * n_sr + 0.5))
            if count < 1:
                errors.append(
                    f"掺杂元素 {row['element']}：{row['value']:g} at% 相对 {n_sr} 个 Sr 位点换算为 0 个原子，"
                    "请提高比例或扩大超胞。"
                )
                continue
            if count > n_sr:
                errors.append(
                    f"掺杂元素 {row['element']}：换算得到 {count} 个原子，超过 Sr 位点数 {n_sr}。"
                )
                continue
            row["count"] = count
    for row in params["dopants"]:
        if row["unit"] == "count":
            row["count"] = int(row["value"])
    total = sum(int(row["count"]) for row in params["dopants"])
    n_sr = params.get("n_sr")
    if n_sr:
        if total > n_sr:
            errors.append(f"掺杂原子总数（{total}）超过超胞中的 Sr 位点数（{n_sr}）。")
        for row in params["dopants"]:
            if int(row["count"]) > n_sr:
                errors.append(
                    f"掺杂元素 {row['element']} 的个数（{row['count']}）超过 Sr 位点数（{n_sr}）。"
                )
    return errors


def _build_command(engine_cmd: list[str], params: dict, out_dir: Path, summary_path: Path) -> list[str]:
    cmd = list(engine_cmd)
    cmd += ["--structure", params["structure"]["path"]]
    cmd += ["--supercell", *[str(item) for item in params["supercell"]]]
    for row in params["dopants"]:
        cmd += ["--dopant", f"{row['element']}{row['valence']}+={row['count']}"]
    cmd += ["--compensation", params["compensation"]]
    cmd += ["--out", str(out_dir), "--json-summary", str(summary_path)]
    adv = params["advanced"]
    if adv["max_output"] is not None:
        cmd += ["--max-output", str(adv["max_output"])]
    if adv["max_combinations"] is not None:
        cmd += ["--max-combinations", str(adv["max_combinations"])]
    if adv["symprec"] is not None:
        cmd += ["--symprec", f"{adv['symprec']:g}"]
    if adv["formats"]:
        cmd += ["--formats", adv["formats"]]
    if adv["cn_cutoff"] is not None:
        cmd += ["--cn-cutoff", f"{adv['cn_cutoff']:g}"]
    if adv["geometry_only"]:
        cmd.append("--geometry-only")
    if adv["allow_sr2sio4"]:
        cmd.append("--allow-sr2sio4")
    if adv["allow_extra"]:
        cmd.append("--allow-extra")
    return cmd


# ---------------------------------------------------------------------------
# job execution
# ---------------------------------------------------------------------------
def _engine_script_missing(cmd: list[str], cwd: Path) -> bool:
    if not cmd:
        return True
    first = Path(cmd[0])
    if len(cmd) >= 2 and first.name.lower().startswith("python") and cmd[1].lower().endswith(
        (".py", ".pyw")
    ):
        script = Path(cmd[1])
        if not script.is_absolute():
            script = cwd / script
        return not script.is_file()
    if first.suffix.lower() == ".exe" or os.sep in str(first) or "/" in str(first):
        return not first.is_file()
    return False


def _job_env() -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env["NO_COLOR"] = "1"
    env["FORCE_COLOR"] = "0"
    return env


def _run_job_worker(
    job_dir: Path,
    out_dir: Path,
    cmd: list[str],
    cwd: Path,
    summary_path: Path,
) -> None:
    """Run the engine subprocess and persist the final job metadata."""
    meta = _read_meta(job_dir) or {}
    meta["status"] = "running"
    meta["phase"] = "正在运行枚举引擎…"
    meta["started_at"] = _iso_now()
    _write_meta(job_dir, meta)

    stdout_path = job_dir / "engine_stdout.log"
    stderr_path = job_dir / "engine_stderr.log"
    exit_code: int | None = None
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        with open(stdout_path, "w", encoding="utf-8", errors="replace", newline="\n") as out_fh, open(
            stderr_path, "w", encoding="utf-8", errors="replace", newline="\n"
        ) as err_fh:
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                stdout=out_fh,
                stderr=err_fh,
                env=_job_env(),
                creationflags=creationflags,
            )
            exit_code = proc.wait()
    except OSError as exc:
        meta = _read_meta(job_dir) or meta
        meta["status"] = "error"
        meta["exit_code"] = None
        meta["error"] = {
            "code": "ENGINE_START_FAILED",
            "message": f"无法启动枚举引擎进程：{exc}。请检查 Python 解释器与引擎脚本路径。",
        }
        meta["phase"] = "启动失败"
        meta["finished_at"] = _iso_now()
        _write_meta(job_dir, meta)
        return

    summary, problem = _load_summary(summary_path)
    meta = _read_meta(job_dir) or meta
    meta["exit_code"] = exit_code

    if summary is None:
        if problem == "invalid":
            meta["error"] = {
                "code": "ENGINE_BAD_SUMMARY",
                "message": "引擎生成了 summary.json，但内容不是合法的 JSON。请查看下方日志末尾。",
            }
        else:
            meta["error"] = {
                "code": "ENGINE_NO_SUMMARY",
                "message": (
                    f"引擎运行结束（退出码 {exit_code}），但没有生成 summary.json。"
                    "请查看下方 stderr / 日志末尾。"
                ),
            }
        meta["status"] = "error"
        meta["phase"] = "运行失败"
    elif summary.get("status") == "error":
        raw_error = summary.get("error") or {}
        code = str(raw_error.get("code") or f"ENGINE_EXIT_{exit_code}")
        message = str(raw_error.get("message") or "引擎报告了输入或运行错误。")
        meta["status"] = "error"
        meta["error"] = {"code": code, "message": message}
        meta["phase"] = "运行失败"
    elif exit_code != 0:
        meta["status"] = "error"
        meta["error"] = {
            "code": f"ENGINE_EXIT_{exit_code}",
            "message": f"引擎以非零退出码 {exit_code} 结束。请查看下方日志末尾。",
        }
        meta["phase"] = "运行失败"
    else:
        meta["status"] = "done"
        meta["error"] = None
        meta["phase"] = "处理完成"
    meta["finished_at"] = _iso_now()
    _write_meta(job_dir, meta)


# ---------------------------------------------------------------------------
# view helpers
# ---------------------------------------------------------------------------
def _summary_view(summary: dict | None, out_dir: Path) -> dict | None:
    if not isinstance(summary, dict):
        return None
    raw_input = summary.get("input")
    raw_doping = summary.get("doping")
    raw_stats = summary.get("stats")
    raw_error = summary.get("error")
    input_info = {
        "structure": (raw_input or {}).get("structure") if isinstance(raw_input, dict) else None,
        "supercell": (raw_input or {}).get("supercell") if isinstance(raw_input, dict) else None,
        "host": (raw_input or {}).get("host") if isinstance(raw_input, dict) else None,
        "spacegroup": (raw_input or {}).get("spacegroup") if isinstance(raw_input, dict) else None,
        "it_number": (raw_input or {}).get("it_number") if isinstance(raw_input, dict) else None,
        "n_sr_parent": (raw_input or {}).get("n_sr_parent") if isinstance(raw_input, dict) else None,
    }
    doping_info = {
        "compensation": (raw_doping or {}).get("compensation") if isinstance(raw_doping, dict) else None,
        "requested": (raw_doping or {}).get("requested") if isinstance(raw_doping, dict) else None,
        "counts": (raw_doping or {}).get("counts") if isinstance(raw_doping, dict) else None,
        "vacancies": (raw_doping or {}).get("vacancies") if isinstance(raw_doping, dict) else None,
        "net_charge": (raw_doping or {}).get("net_charge") if isinstance(raw_doping, dict) else None,
        "messages": (raw_doping or {}).get("messages") if isinstance(raw_doping, dict) else None,
    }
    stats = raw_stats if isinstance(raw_stats, dict) else {}
    stat_cards = [
        ("原始组合数", stats.get("raw_combinations")),
        ("去重后构型数", stats.get("unique_configurations")),
        ("已枚举构型数", stats.get("enumerated")),
        ("是否截断", stats.get("truncated")),
        ("最大输出", stats.get("max_output")),
        ("最小简并度", stats.get("degeneracy_min")),
        ("最大简并度", stats.get("degeneracy_max")),
        ("枚举简并度总和", stats.get("sum_degeneracy_enumerated")),
    ]
    classes = [item for item in (summary.get("classes") or []) if isinstance(item, dict)]
    configs = []
    for item in summary.get("configs") or []:
        if not isinstance(item, dict):
            continue
        cfg = dict(item)
        cfg["_occ_text"] = _occ_text(item.get("occupancy_by_class"))
        cfg["_file_links"] = _path_links(item.get("files"), out_dir)
        configs.append(cfg)
    warnings = [str(item) for item in (summary.get("warnings") or [])]
    links: list[dict] = []
    for key, label in (("csv", "配置清单 (CSV)"), ("report", "分析报告 (Markdown)"), ("log", "运行日志")):
        for link in _path_links(summary.get(key), out_dir):
            link["label"] = f"{label}: {link['name']}"
            links.append(link)
    for name, label in (
        ("configurations.csv", "配置清单 (CSV)"),
        ("report.md", "分析报告 (Markdown)"),
        ("run.log", "运行日志"),
    ):
        candidate = out_dir / name
        if not candidate.is_file():
            continue
        rel = _rel_within(out_dir, candidate)
        if rel and all(link["rel"] != rel for link in links):
            links.append(
                {"rel": rel, "name": name, "label": f"{label}: {name}", "exists": True}
            )
    error_info = None
    if isinstance(raw_error, dict):
        error_info = {
            "code": str(raw_error.get("code") or ""),
            "message": str(raw_error.get("message") or ""),
        }
    return {
        "status": str(summary.get("status") or "unknown"),
        "ok": summary.get("status") == "ok",
        "error": error_info,
        "input": input_info,
        "doping": doping_info,
        "stats": stats,
        "stat_cards": stat_cards,
        "classes": classes,
        "configs": configs,
        "warnings": warnings,
        "links": links,
    }


def _recent_jobs(runs_dir: Path, limit: int = 8) -> list[dict]:
    if not runs_dir.is_dir():
        return []
    rows = []
    for job_dir in runs_dir.iterdir():
        if not job_dir.is_dir() or not JOB_ID_RE.fullmatch(job_dir.name):
            continue
        meta = _read_meta(job_dir)
        if not meta:
            continue
        rows.append(
            {
                "job_id": job_dir.name,
                "created_at": meta.get("created_at") or "",
                "status": meta.get("status") or "unknown",
                "status_label": STATUS_LABELS.get(meta.get("status") or "", "未知"),
                "structure": ((meta.get("params") or {}).get("structure") or {}).get("display")
                or "—",
                "supercell": "×".join(
                    str(item) for item in ((meta.get("params") or {}).get("supercell") or [])
                )
                or "—",
            }
        )
    rows.sort(key=lambda row: row["created_at"], reverse=True)
    return rows[:limit]


def _engine_display(cmd: list[str]) -> str:
    return subprocess.list2cmdline([str(item) for item in cmd])


# ---------------------------------------------------------------------------
# application factory
# ---------------------------------------------------------------------------
def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.update(
        SECRET_KEY=uuid.uuid4().hex,
        MAX_CONTENT_LENGTH=64 * 1024 * 1024,
        RUNS_DIR=str(DEFAULT_RUNS_DIR),
        ENGINE_CMD=None,
        ENGINE_CWD=str(PROJECT_ROOT),
        TEMPLATES_AUTO_RELOAD=True,
    )
    if config:
        app.config.update(config)
    runs_dir = Path(app.config["RUNS_DIR"])
    runs_dir.mkdir(parents=True, exist_ok=True)
    app.config["RUNS_DIR"] = str(runs_dir)
    app.config["ENGINE_CMD"] = _normalize_engine_cmd(app.config.get("ENGINE_CMD"))
    app.config["ENGINE_CWD"] = str(Path(app.config.get("ENGINE_CWD") or PROJECT_ROOT))
    app.jinja_env.filters["fmt"] = _fmt_value
    app.jinja_env.filters["human_size"] = _human_size

    def _index_context(state: dict, errors: list[str], warnings: list[str], status: int = 200):
        engine_cmd = app.config["ENGINE_CMD"]
        cwd = Path(app.config["ENGINE_CWD"])
        return (
            render_template(
                "index.html",
                state=state,
                errors=errors,
                warnings=warnings,
                advanced_open=_advanced_is_open(state),
                compensation_options=COMPENSATION_OPTIONS,
                common_elements=COMMON_ELEMENTS,
                status_labels=STATUS_LABELS,
                recent_jobs=_recent_jobs(runs_dir),
                engine_display=_engine_display(engine_cmd),
                engine_available=not _engine_script_missing(engine_cmd, cwd),
            ),
            status,
        )

    @app.get("/")
    def index():
        body, status = _index_context(_default_form_state(), [], [])
        return body, status

    def _job_dir_or_404(job_id: str) -> Path:
        if not JOB_ID_RE.fullmatch(job_id or ""):
            abort(404)
        job_dir = runs_dir / job_id
        if not job_dir.is_dir():
            abort(404)
        return job_dir

    @app.post("/run")
    def run():
        form = request.form
        state = _read_form_state(form)
        upload = request.files.get("structure_file")
        has_upload = bool(upload and upload.filename)
        params, errors = _validate_state(state, has_upload)
        if has_upload and not errors:
            extension = Path(upload.filename or "").suffix.lower()
            if extension not in ALLOWED_STRUCTURE_EXT:
                errors.append(
                    f"上传文件类型不受支持：{upload.filename}（仅支持 .xsd / .cif）。"
                )
        if errors:
            body, status = _index_context(state, errors, [], status=400)
            return body, status

        job_id = uuid.uuid4().hex[:12]
        job_dir = runs_dir / job_id
        out_dir = job_dir / "out"
        upload_dir = job_dir / "upload"
        try:
            upload_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)
        except OSError as exc:
            body, status = _index_context(state, [f"无法创建任务目录：{exc}"], [], status=400)
            return body, status

        try:
            if has_upload:
                assert upload is not None
                extension = Path(upload.filename or "").suffix.lower()
                stored_name = f"structure_{uuid.uuid4().hex[:10]}{extension}"
                stored_path = upload_dir / stored_name
                upload.save(stored_path)
                if stored_path.stat().st_size == 0:
                    raise ValueError("上传的结构文件为空。")
                params["structure"] = {
                    "source": "upload",
                    "kind": "file",
                    "path": str(stored_path.resolve()),
                    "display": upload.filename,
                    "original_name": upload.filename,
                    "stored_name": stored_name,
                }
            count_errors = _finalize_dopant_counts(params)
            if count_errors:
                shutil.rmtree(job_dir, ignore_errors=True)
                body, status = _index_context(state, count_errors, [], status=400)
                return body, status
        except (OSError, ValueError) as exc:
            shutil.rmtree(job_dir, ignore_errors=True)
            body, status = _index_context(state, [f"保存上传文件失败：{exc}"], [], status=400)
            return body, status

        summary_path = out_dir / "summary.json"
        cmd = _build_command(app.config["ENGINE_CMD"], params, out_dir, summary_path)
        engine_cwd = Path(app.config["ENGINE_CWD"])
        structure_meta = dict(params["structure"])
        structure_meta.pop("path", None)
        if params["structure"].get("source") == "upload":
            structure_meta["stored_rel"] = f"upload/{structure_meta.get('stored_name')}"
        meta = {
            "job_id": job_id,
            "created_at": _iso_now(),
            "status": "queued",
            "phase": "排队中…",
            "params": {
                "structure": structure_meta,
                "supercell": params["supercell"],
                "dopants": [
                    {
                        "element": row["element"],
                        "valence": row["valence"],
                        "value": row["value"],
                        "unit": row["unit"],
                        "count": row["count"],
                    }
                    for row in params["dopants"]
                ],
                "compensation": params["compensation"],
                "advanced": params["advanced"],
                "n_sr": params["n_sr"],
            },
            "warnings": params.get("warnings") or [],
            "cmd": cmd,
            "cwd": str(engine_cwd),
            "out_dir": "out",
            "summary_rel": "out/summary.json",
            "exit_code": None,
            "error": None,
        }
        if _engine_script_missing(cmd, engine_cwd):
            meta["status"] = "error"
            meta["phase"] = "引擎缺失"
            meta["error"] = {
                "code": "ENGINE_MISSING",
                "message": (
                    f"找不到引擎脚本：{cmd[1] if len(cmd) > 1 else cmd[0]}。"
                    "请确认 run_enum.py 存在，或启动时使用 --engine-cmd 指定引擎命令。"
                ),
            }
            meta["finished_at"] = _iso_now()
            _write_meta(job_dir, meta)
        else:
            _write_meta(job_dir, meta)
            thread = threading.Thread(
                target=_run_job_worker,
                args=(job_dir, out_dir, cmd, engine_cwd, summary_path),
                name=f"job-{job_id}",
                daemon=True,
            )
            thread.start()
        return redirect(url_for("job_page", job_id=job_id), code=303)

    @app.get("/jobs/<job_id>")
    def job_page(job_id: str):
        job_dir = _job_dir_or_404(job_id)
        meta = _read_meta(job_dir)
        if meta is None:
            abort(404)
        out_dir = job_dir / "out"
        summary, problem = _load_summary(out_dir / "summary.json")
        summary_view = _summary_view(summary, out_dir)
        log_text = _tail_text(out_dir / "run.log", 12000)
        if not log_text:
            log_text = _tail_text(job_dir / "engine_stdout.log", 12000)
        stderr_tail = _tail_text(job_dir / "engine_stderr.log", 8000)
        status = str(meta.get("status") or "unknown")
        return render_template(
            "job.html",
            meta=meta,
            job_id=job_id,
            status=status,
            status_label=STATUS_LABELS.get(status, status),
            summary_view=summary_view,
            summary_problem=problem,
            log_text=log_text,
            stderr_tail=stderr_tail,
            output_files=_list_output_files(out_dir),
            engine_display=_engine_display(app.config["ENGINE_CMD"]),
            compensation_labels=COMPENSATION_LABELS,
        )

    @app.get("/api/jobs/<job_id>")
    def api_job(job_id: str):
        job_dir = _job_dir_or_404(job_id)
        meta = _read_meta(job_dir)
        if meta is None:
            abort(404)
        out_dir = job_dir / "out"
        log_text = _tail_text(out_dir / "run.log")
        if not log_text:
            log_text = _tail_text(job_dir / "engine_stdout.log")
        summary, problem = _load_summary(out_dir / "summary.json")
        payload = {
            "job_id": job_id,
            "status": meta.get("status"),
            "status_label": STATUS_LABELS.get(str(meta.get("status")), str(meta.get("status"))),
            "phase": meta.get("phase"),
            "created_at": meta.get("created_at"),
            "started_at": meta.get("started_at"),
            "finished_at": meta.get("finished_at"),
            "exit_code": meta.get("exit_code"),
            "error": meta.get("error"),
            "log": log_text,
            "stdout_tail": _tail_text(job_dir / "engine_stdout.log", 8000),
            "stderr_tail": _tail_text(job_dir / "engine_stderr.log", 8000),
            "summary_present": summary is not None,
            "summary_problem": problem,
            "refresh": meta.get("status") in ("queued", "running"),
        }
        return jsonify(payload)

    @app.get("/jobs/<job_id>/download/<path:relpath>")
    def download_file(job_id: str, relpath: str):
        job_dir = _job_dir_or_404(job_id)
        out_dir = job_dir / "out"
        rel = _rel_within(out_dir, out_dir / relpath)
        if rel is None:
            abort(404)
        target = (out_dir / rel).resolve()
        if not target.is_file():
            abort(404)
        return send_file(target, as_attachment=True, download_name=target.name)

    @app.get("/jobs/<job_id>/download.zip")
    def download_zip(job_id: str):
        job_dir = _job_dir_or_404(job_id)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(job_dir.rglob("*")):
                if not path.is_file():
                    continue
                if path.suffix.lower() == ".zip":
                    continue
                if "__pycache__" in path.parts:
                    continue
                archive.write(path, path.relative_to(job_dir).as_posix())
        buffer.seek(0)
        return send_file(
            buffer,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"run_{job_id}.zip",
        )

    @app.get("/healthz")
    def healthz():
        return jsonify({"status": "ok", "engine": _engine_display(app.config["ENGINE_CMD"])})

    @app.errorhandler(404)
    def not_found(_error):
        return (
            render_template(
                "error.html",
                title="页面或文件不存在",
                message="请求的页面、任务或文件不存在，可能任务编号有误，或文件已经不在运行目录中。",
            ),
            404,
        )

    @app.errorhandler(413)
    def too_large(_error):
        return (
            render_template(
                "error.html",
                title="上传文件过大",
                message="上传文件超过 64 MB 限制。请直接在表单里填写服务器端结构路径，或减小文件后重试。",
            ),
            413,
        )

    @app.errorhandler(500)
    def internal_error(_error):
        return (
            render_template(
                "error.html",
                title="服务器内部错误",
                message="服务器处理请求时发生内部错误。请查看运行窗口中的 Python 异常信息并重试。",
            ),
            500,
        )

    return app
