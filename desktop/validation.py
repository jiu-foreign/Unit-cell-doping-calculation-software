"""Form validation and engine argv construction for the desktop GUI.

Everything here is pure Python (no Tk, no engine imports) so the rules can be
unit-tested directly and reused by future front-ends.

The GUI collects a plain-dict *form state*::

    {
        "structure": "D:/data/Sr3SiO5.xsd",
        "supercell": ["1", "1", "1"],
        "dopants": [
            {"element": "Eu", "valence": "3", "value": "2", "unit": "count"},
            {"element": "Ba", "valence": "2", "value": "2", "unit": "at%"},
        ],
        "compensation": "vacancy",
        "geometry_only": False,
        "advanced": {
            "max_output": "",          # empty -> engine default (all)
            "skeleton_variants": "3",  # class-skeleton: structures per class vector
            "max_combinations": "",    # empty -> engine default (1e7)
            "symprec": "",             # empty -> 1e-3
            "cn_cutoff": "",           # empty -> 3.05
            "formats": ["cif", "xsd", "poscar"],  # all = engine default
            "jobs": "",                # empty -> auto
            "allow_sr2sio4": False,
            "allow_extra": False,
        },
    }

``validate_form`` returns ``(params, errors)``; ``params`` is ``None`` when any
error was found.
"""

from __future__ import annotations

import math
import re
import time
from pathlib import Path

ELEMENT_RE = re.compile(r"^[A-Za-z]{1,2}$")
HOST_ELEMENTS = frozenset({"Sr", "Si", "O"})
STRUCTURE_SUFFIXES = (".xsd", ".cif")

COMPENSATION_CHOICES: tuple[tuple[str, str], ...] = (
    ("vacancy", "空位补偿"),
    ("Li", "Li⁺ 共掺"),
    ("Na", "Na⁺ 共掺"),
    ("K", "K⁺ 共掺"),
    ("none", "不补偿（仅几何模型）"),
)
COMPENSATION_VALUES: tuple[str, ...] = tuple(value for value, _label in COMPENSATION_CHOICES)

DOPANT_UNIT_CHOICES: tuple[tuple[str, str], ...] = (
    ("count", "个数"),
    ("at%", "at%（相对可替代位点）"),
)
DOPANT_UNIT_VALUES: tuple[str, ...] = tuple(value for value, _label in DOPANT_UNIT_CHOICES)

FORMAT_TOKENS: tuple[str, ...] = ("cif", "xsd", "poscar")
DEFAULT_FORMATS: tuple[str, ...] = FORMAT_TOKENS
FORMAT_LABELS = {"cif": "CIF", "xsd": "XSD", "poscar": "POSCAR"}

SUPERCELL_MIN = 1
SUPERCELL_MAX = 20
MAX_DOPANT_ROWS = 12
VALENCE_MIN = 1
VALENCE_MAX = 7

#: human-readable hints for engine error codes (shown in the error panel).
ERROR_HINTS: dict[str, str] = {
    "STRUCTURE_NOT_FOUND": "结构路径不存在。请重新选择 .xsd / .cif 文件或包含唯一结构文件的目录。",
    "MULTIPLE_XSD": "目录中有多个 .xsd 文件。请直接选择其中一个文件，而不是目录。",
    "STRUCTURE_READ": "结构文件无法读取。请确认它是未损坏的 Materials Studio .xsd 或标准 .cif。",
    "XSD_PARSE": "XSD 解析失败。请用 Materials Studio 重新导出未掺杂结构。",
    "HOST": "基体检查未通过（与所选晶胞插件不匹配，或含有额外元素）。可按提示勾选“忽略额外元素”。",
    "HOST_STOICH": "基体化学计量比不符。请确认输入是未掺杂的母体结构，且与所选晶胞插件一致。",
    "DOPANT_SYNTAX": "掺杂输入格式错误。个数写法如 Eu3+=2，浓度写法如 Eu3+=6.25at%。",
    "DOPANT_ELEMENT": "掺杂元素不合法（不能是母体元素）。",
    "DOPANT_DUPLICATE": "同一掺杂元素被填写了多次，请合并为一行。",
    "DOPANT_VALENCE": "掺杂元素缺少价态，请填写 1-7 的整数价态。",
    "DOPANT_COUNT": "掺杂个数不合法，请填写不小于 0 的整数。",
    "DOPANT_RATIO": "掺杂比例不合法，请检查 at% 与超胞可替代位点数的换算。",
    "TOO_MANY_DOPANTS": "掺杂原子总数超过超胞中的可替代位点数。请减小掺杂量或扩大超胞。",
    "CHARGE_COMPENSATION": "电荷补偿方案与掺杂价态不匹配。可改用 Li/Na/K 共掺，或选择“不补偿”+“仅几何”。",
    "CHARGE_NONNEUTRAL": "模型电荷不中性。若确实要输出非中性几何构型，请在高级选项勾选“仅几何(geometry-only)”。",
    "NO_SR": "结构中没有可替代位点，无法做替位掺杂。",
    "NO_DOPANT": "未指定任何掺杂剂，请至少添加一行。",
    "OUTPUT_NOT_EMPTY": "输出目录已存在且非空。请换一个新目录，或在弹窗中选择覆盖。",
    "OUTPUT_PATH": "输出目录不安全（例如盘符根目录或项目根目录）。请使用 runs/ 下的子目录。",
    "MAX_COMBINATIONS": "原始组合数超过上限。可提高“最大组合数”，或先扩大超胞/减少掺杂量。",
    "SYMMETRY": "对称性分析失败（spglib）。请检查结构文件是否完整、symprec 是否合理。",
    "UNEXPECTED": "引擎发生未预期错误。请查看运行日志末尾的 traceback 并反馈。",
    "ENGINE_MISSING": "找不到引擎。请确认 run_enum.py 存在，或使用 --engine-cmd 指定引擎命令。",
    "ENGINE_NO_SUMMARY": "引擎结束但没有生成 summary.json（通常意味着启动阶段崩溃）。请查看运行日志。",
}


# ---------------------------------------------------------------------------
# small parsing helpers
# ---------------------------------------------------------------------------
def _parse_optional_int(
    text: str,
    label: str,
    errors: list[str],
    *,
    minimum: int = 1,
    maximum: int | None = None,
) -> int | None:
    text = str(text or "").strip()
    if not text:
        return None
    try:
        value = int(text)
    except ValueError:
        errors.append(f"{label}必须是整数（当前为“{text}”）。")
        return None
    if value < minimum:
        errors.append(f"{label}必须大于等于 {minimum}（当前为 {value}）。")
        return None
    if maximum is not None and value > maximum:
        errors.append(f"{label}不能超过 {maximum}（当前为 {value}）。")
        return None
    return value


def _parse_optional_float(
    text: str,
    label: str,
    errors: list[str],
    *,
    minimum: float,
    maximum: float,
    strict_minimum: bool = True,
) -> float | None:
    text = str(text or "").strip()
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
    too_small = value <= minimum if strict_minimum else value < minimum
    if too_small or value > maximum:
        comparator = "大于" if strict_minimum else "大于等于"
        errors.append(
            f"{label}必须{comparator} {minimum:g} 且不超过 {maximum:g}（当前为 {value:g}）。"
        )
        return None
    return value


def _clean_path_text(text: str) -> str:
    text = str(text or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1]
    return text.strip()


def resolve_structure_path(text: str) -> Path:
    """Expand ``~``/env vars and make the path absolute (does not check types)."""
    path = Path(_clean_path_text(text)).expanduser()
    try:
        return path.resolve()
    except OSError:  # pragma: no cover - exotic broken paths
        return path.absolute()


def validate_output_dir(text: str, project_root: Path) -> tuple[Path | None, str | None]:
    """Validate a user-typed output directory; returns ``(path, error)``.

    Refuses drive roots, the project root itself and project parent folders so
    an accidental typo can never wipe/scribble over the source tree.
    """
    cleaned = _clean_path_text(text)
    if not cleaned:
        return None, "请填写输出目录。"
    path = Path(cleaned).expanduser()
    try:
        path = path.resolve()
    except OSError:  # pragma: no cover
        path = path.absolute()
    project_root = Path(project_root).resolve()
    if path == Path(path.anchor) or path == project_root or path in project_root.parents:
        return None, (
            "输出目录不能是盘符根目录、项目根目录或它的上级目录。"
            "请使用例如 runs/desktop_20250101_120000 这样的子目录。"
        )
    return path, None


def output_dir_nonempty(path: Path) -> bool:
    """True if ``path`` exists and contains at least one entry."""
    path = Path(path)
    if not path.exists():
        return False
    if not path.is_dir():
        return True
    try:
        return any(path.iterdir())
    except OSError:  # pragma: no cover
        return True


def unique_output_dir(path: Path) -> Path:
    """Return ``path`` if free, else ``<name>_2``, ``<name>_3``, ..."""
    path = Path(path)
    if not path.exists():
        return path
    index = 2
    while True:
        candidate = path.with_name(f"{path.name}_{index}")
        if not candidate.exists():
            return candidate
        index += 1
        if index > 9999:  # pragma: no cover - absurd guard
            raise RuntimeError(f"无法为输出目录生成唯一后缀：{path}")


def default_output_dir(project_root: Path, when: float | None = None) -> Path:
    """Default per-run output dir ``<project>/runs/desktop_YYYYmmdd_HHMMSS``."""
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(when))
    return Path(project_root) / "runs" / f"desktop_{stamp}"


def format_dopant_spec(element: str, valence: int, value: float, unit: str) -> str:
    """Build the engine ``--dopant`` value, e.g. ``Eu3+=2`` / ``Eu3+=6.25at%``."""
    if unit == "at%":
        return f"{element}{valence}+={_format_float(value)}at%"
    return f"{element}{valence}+={int(round(float(value)))}"


def _format_float(value: float) -> str:
    """Format a float for the command line without needless exponent notation."""
    number = float(value)
    if number.is_integer() and abs(number) < 1e15:
        return str(int(number))
    return f"{number:g}"


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
def _validate_structure(text: str, errors: list[str]) -> Path | None:
    cleaned = _clean_path_text(text)
    if not cleaned:
        errors.append("请选择或填写未掺杂结构文件（.xsd / .cif）或其所在目录。")
        return None
    path = resolve_structure_path(cleaned)
    if not path.exists():
        errors.append(f"结构路径不存在：{path}")
        return None
    if path.is_dir():
        try:
            candidates = sorted(
                item
                for item in path.iterdir()
                if item.is_file() and item.suffix.lower() in STRUCTURE_SUFFIXES
            )
        except OSError as exc:
            errors.append(f"无法读取结构目录 {path}：{exc}")
            return None
        if not candidates:
            errors.append(
                f"目录中没有任何 .xsd / .cif 文件：{path}。"
                "请把未掺杂结构放入该目录，或直接选择结构文件。"
            )
            return None
        return path
    if path.suffix.lower() not in STRUCTURE_SUFFIXES:
        errors.append(
            f"不支持的结构文件类型：{path.name}（仅支持 .xsd / .cif，或包含它们的目录）。"
        )
        return None
    return path


def _validate_dopants(rows: list[dict], errors: list[str]) -> list[dict]:
    dopants: list[dict] = []
    seen: dict[str, int] = {}
    usable_rows = 0
    for index, row in enumerate(rows, start=1):
        element_raw = str(row.get("element", "")).strip()
        valence_raw = str(row.get("valence", "")).strip()
        value_raw = str(row.get("value", "")).strip()
        unit_raw = str(row.get("unit", "count")).strip() or "count"
        if not element_raw and not valence_raw and not value_raw:
            continue  # completely empty row: ignore
        usable_rows += 1
        if usable_rows > MAX_DOPANT_ROWS:
            errors.append(f"最多支持 {MAX_DOPANT_ROWS} 行掺杂设置。")
            break
        if not element_raw:
            errors.append(f"第 {index} 行：请填写掺杂元素符号（例如 Eu）。")
            continue
        element = element_raw[:1].upper() + element_raw[1:].lower()
        if not ELEMENT_RE.match(element):
            errors.append(f"第 {index} 行：元素符号“{element_raw}”格式不正确（例如 Eu、Ba）。")
            continue
        if element in seen:
            errors.append(
                f"第 {index} 行：元素 {element} 重复（已出现在第 {seen[element]} 行），请合并为一行。"
            )
            continue
        if unit_raw not in DOPANT_UNIT_VALUES:
            errors.append(f"第 {index} 行：单位必须是“个数”或“at%”。")
            continue
        try:
            valence = int(valence_raw)
        except ValueError:
            errors.append(f"第 {index} 行：价态必须是整数（当前为“{valence_raw}”）。")
            continue
        if valence < VALENCE_MIN or valence > VALENCE_MAX:
            errors.append(
                f"第 {index} 行：价态必须在 {VALENCE_MIN} 到 {VALENCE_MAX} 之间（当前为 {valence}）。"
            )
            continue
        try:
            value = float(value_raw)
        except ValueError:
            errors.append(f"第 {index} 行：掺杂量必须是数字（当前为“{value_raw}”）。")
            continue
        if not math.isfinite(value) or value < 0:
            errors.append(f"第 {index} 行：掺杂量必须是不小于 0 的数字（当前为 {value_raw}）。")
            continue
        if unit_raw == "count":
            rounded = round(value)
            if abs(value - rounded) > 1e-9:
                errors.append(
                    f"第 {index} 行：以“个数”为单位时掺杂量必须是整数（当前为 {value_raw}）。"
                )
                continue
        else:
            if value > 100:
                errors.append(f"第 {index} 行：at% 不能超过 100（当前为 {value}）。")
                continue
        seen[element] = index
        dopants.append(
            {
                "row": index,
                "element": element,
                "valence": valence,
                "value": value,
                "unit": unit_raw,
                "spec": format_dopant_spec(element, valence, value, unit_raw),
            }
        )
    if usable_rows == 0:
        errors.append("至少需要添加一个掺杂元素（例如 Eu3+）。")
    return dopants


def validate_form(state: dict) -> tuple[dict | None, list[str]]:
    """Validate a GUI form state.

    Returns ``(params, errors)``.  ``params`` is ``None`` when ``errors`` is
    non-empty; otherwise it contains resolved absolute paths, integer
    supercell, normalized dopant rows with ready-to-use engine specs and
    parsed advanced options.
    """
    errors: list[str] = []

    structure = _validate_structure(str(state.get("structure", "")), errors)

    auto_supercell = bool(state.get("auto_supercell"))
    supercell_text = list(state.get("supercell") or [])
    supercell: list[int] = []
    if not auto_supercell:
        for label, axis in (("a", 0), ("b", 1), ("c", 2)):
            text = supercell_text[axis] if axis < len(supercell_text) else ""
            value = _parse_optional_int(
                text, f"超胞 {label} 方向倍数", errors, minimum=SUPERCELL_MIN, maximum=SUPERCELL_MAX
            )
            if value is not None:
                supercell.append(value)
        if len(supercell) != 3:
            supercell = []

    dopants = _validate_dopants(list(state.get("dopants") or []), errors)
    if auto_supercell and not any(row.get("unit") == "at%" for row in dopants):
        errors.append(
            "自动扩胞模式需要至少一个 at% 浓度输入（例如 Ce3+=5at%）；"
            "若要用固定个数请取消“按浓度自动扩胞”并填写超胞倍数。"
        )

    compensation = str(state.get("compensation") or "vacancy").strip()
    if compensation not in COMPENSATION_VALUES:
        errors.append(f"未知的电荷补偿方式：{compensation}")
        compensation = "vacancy"
    geometry_only = bool(state.get("geometry_only"))
    # NOTE: whether "none" is acceptable depends on the cell plugin and dopant
    # valences (e.g. YAG:Ce3+ is isovalent and needs no compensation).  The
    # engine performs the authoritative charge check, so the GUI does not
    # force geometry-only here.

    advanced_raw = dict(state.get("advanced") or {})
    max_output = _parse_optional_int(
        advanced_raw.get("max_output", ""), "最大输出构型数", errors, minimum=1
    )
    skeleton_variants = _parse_optional_int(
        advanced_raw.get("skeleton_variants", "3"),
        "类骨架每向量结构数",
        errors,
        minimum=1,
        maximum=50,
    )
    max_combinations = _parse_optional_float(
        advanced_raw.get("max_combinations", ""),
        "最大组合数",
        errors,
        minimum=0.0,
        maximum=1e18,
    )
    symprec = _parse_optional_float(
        advanced_raw.get("symprec", ""),
        "对称性容差 symprec",
        errors,
        minimum=0.0,
        maximum=10.0,
    )
    cn_cutoff = _parse_optional_float(
        advanced_raw.get("cn_cutoff", ""),
        "Sr-O 配位数截断",
        errors,
        minimum=0.0,
        maximum=20.0,
    )
    jobs = _parse_optional_int(
        advanced_raw.get("jobs", ""), "线程数", errors, minimum=0
    )

    raw_formats = advanced_raw.get("formats", list(DEFAULT_FORMATS))
    if raw_formats is None:
        raw_formats = []
    selected = [token for token in FORMAT_TOKENS if token in {str(x).lower() for x in raw_formats}]
    if not selected:
        errors.append("输出格式至少需要勾选一种（cif / xsd / poscar）。")
        formats: str | None = None
    elif selected == list(DEFAULT_FORMATS):
        formats = None  # all formats = engine default; do not pass --formats
    else:
        formats = ",".join(selected)

    if errors:
        return None, errors

    params = {
        "structure": str(structure),
        "structure_is_dir": bool(structure and structure.is_dir()),
        "auto_supercell": auto_supercell,
        "supercell": supercell,
        "dopants": dopants,
        "compensation": compensation,
        "advanced": {
            "max_output": max_output,
            "skeleton_variants": skeleton_variants,
            "max_combinations": max_combinations,
            "symprec": symprec,
            "cn_cutoff": cn_cutoff,
            "formats": formats,
            "jobs": jobs,
            "geometry_only": geometry_only,
            "allow_sr2sio4": bool(advanced_raw.get("allow_sr2sio4")),
            "allow_extra": bool(advanced_raw.get("allow_extra")),
        },
    }
    return params, []


def build_command(
    engine_cmd: list[str],
    params: dict,
    out_dir: Path,
    summary_path: Path,
    *,
    overwrite: bool = False,
) -> list[str]:
    """Build the engine argv from validated ``params``.

    Flags equal to the engine defaults are omitted; ``--max-combinations`` is
    passed whenever the user supplied a value (the web UI used to always pass
    it, but the desktop UI only passes explicit overrides).
    """
    cmd = list(engine_cmd)
    cmd += ["--structure", str(params["structure"])]
    if params.get("auto_supercell"):
        cmd.append("--auto-supercell")
    else:
        cmd += ["--supercell", *[str(int(item)) for item in params["supercell"]]]
    for row in params["dopants"]:
        cmd += ["--dopant", str(row["spec"])]
    cmd += ["--compensation", str(params["compensation"])]
    cmd += ["--out", str(out_dir), "--json-summary", str(summary_path)]

    advanced = params["advanced"]
    if advanced.get("max_output") is not None:
        cmd += ["--max-output", str(int(advanced["max_output"]))]
    if advanced.get("skeleton_variants") is not None:
        cmd += ["--skeleton-variants", str(int(advanced["skeleton_variants"]))]
    if advanced.get("max_combinations") is not None:
        cmd += ["--max-combinations", _format_float(advanced["max_combinations"])]
    if advanced.get("symprec") is not None:
        cmd += ["--symprec", _format_float(advanced["symprec"])]
    if advanced.get("cn_cutoff") is not None:
        cmd += ["--cn-cutoff", _format_float(advanced["cn_cutoff"])]
    if advanced.get("formats"):
        cmd += ["--formats", str(advanced["formats"])]
    if advanced.get("jobs"):
        cmd += ["--jobs", str(int(advanced["jobs"]))]
    if advanced.get("geometry_only"):
        cmd.append("--geometry-only")
    if advanced.get("allow_sr2sio4"):
        cmd.append("--allow-sr2sio4")
    if advanced.get("allow_extra"):
        cmd.append("--allow-extra")
    if overwrite:
        cmd.append("--overwrite")
    return cmd
