"""Command line interface: one command end-to-end pipeline."""

from __future__ import annotations

import argparse
import logging
import math
import os
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import __version__
from .autocell import AutoCellError, choose_supercell
from .charge import DopingError, parse_dopant, plan_occupancies
from .classify import HostError, analyze_host, coordination_table
from .enumerate import (
    EnumerationError,
    enumerate_class_skeleton,
    enumerate_configurations,
    multinomial_count,
)
from .fingerprint import compute_metrics
from .model import build_supercell, formula_string, read_structure
from .plugins import (
    PluginError,
    discover_plugins,
    get_plugin,
    match_plugin,
)
from .output import (
    configuration_filename,
    make_output_structure,
    write_configuration_files,
    write_configurations_csv,
    write_report,
    write_summary_json,
)
from .symmetry import SymmetryError, build_site_permutations
from .xsd_io import XsdError, read_xsd

LOGGER = logging.getLogger("dopenum")
OUTPUT_TOO_LARGE_DEFAULT = 20000


class CliError(Exception):
    def __init__(self, code: str, message: str, exit_code: int = 2):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _setup_logging(out_dir: Path) -> None:
    LOGGER.setLevel(logging.INFO)
    LOGGER.handlers.clear()
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S")
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(fmt)
    LOGGER.addHandler(stream)
    file_handler = logging.FileHandler(out_dir / "run.log", encoding="utf-8")
    file_handler.setFormatter(fmt)
    LOGGER.addHandler(file_handler)


def _reconfigure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def discover_structure(path_arg: str) -> Path:
    """Auto-discover the (single) undoped *.xsd in a directory."""
    path = Path(path_arg or ".").expanduser().resolve()
    if path.is_file():
        return path
    if not path.is_dir():
        raise CliError("STRUCTURE_NOT_FOUND", f"结构路径不存在: {path}")
    xsds = sorted(p for p in path.iterdir() if p.suffix.lower() == ".xsd")
    if len(xsds) == 1:
        return xsds[0]
    if len(xsds) == 0:
        cifs = sorted(p for p in path.iterdir() if p.suffix.lower() == ".cif")
        if len(cifs) == 1:
            LOGGER.info("目录中没有 .xsd，使用唯一的 .cif: %s", cifs[0].name)
            return cifs[0]
        raise CliError(
            "STRUCTURE_NOT_FOUND",
            f"目录 {path} 中没有 .xsd（也没有唯一的 .cif）。请把未掺杂的 xsd 放入该目录，"
            "或用 --structure 指定文件。",
        )
    names = ", ".join(p.name for p in xsds)
    raise CliError(
        "MULTIPLE_XSD",
        f"目录 {path} 中有多个 .xsd: {names}。程序不猜文件，请用 --structure 指定其中一个。",
    )


def _prepare_out_dir(path_arg: str | None, overwrite: bool) -> Path:
    if path_arg:
        out = Path(path_arg).expanduser().resolve()
    else:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        out = (Path.cwd() / "runs" / f"run_{stamp}").resolve()
    project_root = Path(__file__).resolve().parents[1]
    if (
        out == Path(out.anchor)
        or out == Path.cwd().resolve()
        or out == project_root
        or out in project_root.parents
        or out in Path.cwd().resolve().parents
    ):
        raise CliError(
            "OUTPUT_PATH",
            f"拒绝把 {out} 当作输出目录（它是盘符根目录、当前目录或项目上级目录）。"
            "请使用例如 runs/run_xxx 这样的子目录。",
        )
    try:
        if out.exists():
            non_empty = any(out.iterdir()) if out.is_dir() else True
            if non_empty:
                if not overwrite:
                    raise CliError(
                        "OUTPUT_NOT_EMPTY",
                        f"输出目录已存在且非空: {out}。换一个 --out，或加 --overwrite 清空重跑。",
                    )
                import shutil

                for child in sorted(out.iterdir(), reverse=True):
                    if child.is_dir():
                        shutil.rmtree(child)
                    else:
                        child.unlink()
        out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CliError(
            "OUTPUT_PATH", f"无法创建/清理输出目录 {out}: {exc}"
        ) from exc
    return out


def _lattice_angles(lattice: np.ndarray) -> tuple[float, float, float]:
    lat = np.asarray(lattice, dtype=float)
    lengths = np.linalg.norm(lat, axis=1)

    def angle(i, j):
        c = float(np.dot(lat[i], lat[j]) / (lengths[i] * lengths[j]))
        return math.degrees(math.acos(max(-1.0, min(1.0, c))))

    return angle(1, 2), angle(0, 2), angle(0, 1)


def _literature_note(detected_sg: str) -> str:
    sg = (detected_sg or "").replace(" ", "").upper()
    note = (
        "文献核对提示（仅注释，不参与建模）：Sr3SiO5 常见 **I4/mcm**"
        "（2 个不等价 Sr：10 配位约 2.73/2.89 A、8 配位约 2.49-2.81 A）与 "
        "**P4/ncc**（两个 6 配位 Sr，约 2.45-2.97 / 2.52-2.63 A）；"
        "a=b≈7.127 A、c≈10.838 A、Z=4（Sr12Si4O20）。"
        "Shannon 半径 (A)：CN6 时 Sr2+ 1.18 / Ba2+ 1.35 / Eu3+ 0.947；"
        "CN8 时 1.26 / 1.42 / 1.066。Eu3+ 偏小偏紧凑位，Ba2+ 偏大偏宽松位；"
        "穷举会自然覆盖全部位点组合。文献中 Sr(I)/Sr(II) 分别为扭曲螺旋位与近平面位，"
        "Eu2+ 发射约 466/566 nm，因此不能随便抓一个 Sr 换掉，必须穷举位点组合。"
    )
    if sg == "P4/NCC":
        note += " 本次实际识别为 P4/ncc，与上述第二组文献值对应。"
    elif sg == "I4/MCM":
        note += " 本次实际识别为 I4/mcm，与上述第一组文献值对应。"
    return note


# ---------------------------------------------------------------------------
# main pipeline
# ---------------------------------------------------------------------------
def run(args) -> int:
    t0 = time.time()
    try:
        out_dir = _prepare_out_dir(args.out, args.overwrite)
    except CliError as exc:
        _reconfigure_stdout()
        print(f"[ERROR] {exc.code}: {exc.message}", file=sys.stderr)
        return exc.exit_code
    _setup_logging(out_dir)
    summary_path = (
        Path(args.json_summary).expanduser().resolve()
        if args.json_summary
        else out_dir / "summary.json"
    )

    summary: dict = {
        "status": "error",
        "error": None,
        "run_dir": str(out_dir),
        "command": " ".join(sys.argv),
    }

    try:
        # ---- input ------------------------------------------------------
        structure_file = discover_structure(args.structure)
        LOGGER.info("结构文件: %s", structure_file)
        try:
            crystal = read_structure(str(structure_file))
        except XsdError:
            raise
        except ValueError as exc:
            raise CliError(
                "STRUCTURE_READ",
                f"无法读取结构文件 {structure_file}: {exc}。"
                "支持 .xsd（Materials Studio）与 .cif；请检查文件是否损坏或格式是否受支持。",
            ) from exc
        for warning in crystal.warnings:
            LOGGER.warning(warning)
        plugins = discover_plugins()
        explicit_plugin = getattr(args, "plugin", None)
        plugin = (
            get_plugin(explicit_plugin)
            if explicit_plugin
            else match_plugin(crystal, plugins)
        )
        LOGGER.info(
            "晶胞插件: %s [%s] v%s，母体 %s，可替代子晶格 %s",
            plugin.display_name, plugin.id, plugin.version,
            plugin.cell_formula, plugin.element,
        )
        host = analyze_host(
            crystal,
            allow_sr2sio4=args.allow_sr2sio4,
            allow_extra=args.allow_extra,
            plugin=plugin,
            allow_flags={"allow_sr2sio4": bool(args.allow_sr2sio4)},
        )
        LOGGER.info(
            "基体: %s, 化学式 %s, Z=%d, 原子数 %d",
            host.host, host.formula, host.n_formula_units, crystal.n_atoms,
        )

        cutoff = args.cn_cutoff if args.cn_cutoff is not None else plugin.cutoff
        classes, site_class_parent, class_info = coordination_table(
            crystal, cutoff=cutoff, symprec=args.symprec,
            element=plugin.element, label=plugin.label,
        )
        if plugin.expected_classes:
            if len(classes) != len(plugin.expected_classes):
                raise HostError(
                    "HOST_CLASSES",
                    f"插件 {plugin.id} 期望 {len(plugin.expected_classes)} 个 "
                    f"{plugin.label} 位点类，实际 spglib 识别 {len(classes)} 类; "
                    "请检查输入晶胞/空间群/是否已展开不对称单元。",
                )
            for expected, cls in zip(plugin.expected_classes, classes):
                exp_multi = expected.get("multiplicity")
                exp_cn = expected.get("cn")
                if exp_multi is not None and int(exp_multi) != int(cls.multiplicity):
                    raise HostError(
                        "HOST_CLASSES",
                        f"插件 {plugin.id} 期望 Wyckoff {expected.get('wyckoff')} 位数 "
                        f"{exp_multi}，实际 {cls.multiplicity}; 输入可能与插件母体不一致。",
                    )
                if exp_cn is not None and int(exp_cn) != int(cls.cn):
                    note = (
                        f"插件 {plugin.id} 期望 Wyckoff {expected.get('wyckoff')} 的 CN="
                        f"{exp_cn}，当前结构实测 CN={cls.cn}（截断 {cutoff:.2f} A）；"
                        "按当前输入结构的实际几何继续（可能是同成分/同空间群的另一具体晶胞或弛豫后结构）。"
                    )
                    LOGGER.warning(note)
                    crystal.warnings.append(note)
        LOGGER.info(
            "%s 位点分型: %d 类, 空间群 %s (#%d)",
            plugin.label, len(classes), class_info["spglib_symbol"], class_info["spglib_number"],
        )
        declared_sg = crystal.spacegroup_name
        if declared_sg and declared_sg.replace(" ", "").upper() not in (
            class_info["spglib_symbol"].replace(" ", "").upper(),
        ):
            note = (
                f"文件声明空间群 {declared_sg} 与 spglib 识别的 "
                f"{class_info['spglib_symbol']} 不完全一致；对称性以 spglib 识别结果为准。"
            )
            LOGGER.warning(note)
            crystal.warnings.append(note)

        # ---- dopant specs + supercell decision -------------------------
        specs = [
            parse_dopant(text, host_elements=plugin.host_elements, host_element=plugin.element)
            for text in args.dopant
        ]
        concentration_specs = [s for s in specs if s.mode == "concentration"]
        auto_mode = bool(getattr(args, "auto_supercell", False))
        if args.supercell is not None and auto_mode:
            raise CliError(
                "AUTOCELL_CONFLICT",
                "--supercell 与 --auto-supercell 不能同时使用：前者是手动超胞模式，"
                "后者是按浓度自动扩胞模式。",
            )
        if args.supercell is None and not auto_mode and concentration_specs:
            auto_mode = True
            LOGGER.info("检测到 at%% 浓度输入且未指定 --supercell，启用按浓度自动扩胞。")
        auto_result = None
        if auto_mode:
            if not concentration_specs:
                raise CliError(
                    "AUTOCELL_NO_CONCENTRATION",
                    "自动扩胞模式需要至少一个 at% 浓度输入（如 Eu3+=6.25at%%）；"
                    "固定个数模式请显式给出 --supercell NA NB NC。",
                )
            auto_result = choose_supercell(
                plugin=plugin,
                n_sub_parent=len(class_info["sub_indices"]),
                specs=specs,
                compensation=args.compensation,
                geometry_only=args.geometry_only,
                tolerance_atpct=float(args.concentration_tolerance),
                max_unit_cells=int(args.auto_max_cells),
                max_sub_sites=int(args.auto_max_sites),
            )
            na, nb, nc = auto_result.chosen.na, auto_result.chosen.nb, auto_result.chosen.nc
            chosen = auto_result.chosen
            LOGGER.info(
                "自动扩胞（浓度模式，容差 %g at%%）：选定 %dx%dx%d，%d 个单胞，%d 个 %s 位",
                auto_result.tolerance_atpct, na, nb, nc, chosen.cells,
                chosen.n_sub_sites, plugin.label,
            )
            target_txt = ", ".join(
                f"{el} 目标 {auto_result.target_atpct[el]:g} at%% → 实际 "
                f"{chosen.actual_atpct[el]:.4f} at%%"
                for el in auto_result.target_atpct
            )
            LOGGER.info("  浓度实现: %s；最大偏差 %.4f at%%", target_txt, chosen.max_error_atpct)
            LOGGER.info(
                "  计数: %s；空位 %d；补偿 %s；净电荷 %d",
                ", ".join(f"{el}{n}" for el, n in chosen.counts.items()),
                chosen.vacancies, chosen.compensator or "-", chosen.net_charge,
            )
        else:
            na, nb, nc = [int(x) for x in (args.supercell or [1, 1, 1])]

        n_sr_parent = len(class_info["sub_indices"])
        n_sr_supercell = n_sr_parent * na * nb * nc
        plan = plan_occupancies(
            specs,
            n_sr_supercell,
            compensation=args.compensation,
            geometry_only=args.geometry_only,
            plugin=plugin,
        )
        for msg in plan.messages:
            LOGGER.info(msg)

        # ---- supercell + symmetry group --------------------------------
        supercell_crystal, parent_index = build_supercell(crystal, na, nb, nc)
        sr_sites = supercell_crystal.indices_of(plugin.element)
        if len(sr_sites) != n_sr_supercell:
            raise CliError(
                "INTERNAL",
                f"内部错误：超胞 {plugin.element} 位数 {len(sr_sites)} != 预期 {n_sr_supercell}",
                exit_code=1,
            )
        parent_sr_pos = {site: pos for pos, site in enumerate(class_info["sub_indices"])}
        parent_class = {
            site: int(site_class_parent[pos])
            for site, pos in parent_sr_pos.items()
        }
        class_of_site = np.array(
            [parent_class[int(parent_index[site])] for site in sr_sites], dtype=int
        )

        perms, group_meta = build_site_permutations(
            supercell_crystal, sr_sites, symprec=args.symprec
        )
        LOGGER.info(
            "对称群: |G| = %d（spglib 操作 %d），作用在 %d 个 %s 位",
            group_meta["n_unique_site_perms"], group_meta["n_spacegroup_ops"],
            n_sr_supercell, plugin.label,
        )

        # ---- labels -----------------------------------------------------
        label_elements: dict[int, str | None] = {0: plugin.element}
        label_counts: dict[int, int] = {}
        next_label = 1
        for spec in specs:
            label_elements[next_label] = spec.element
            label_counts[next_label] = int(plan.counts[spec.element])
            next_label += 1
        if plan.compensator:
            label_elements[next_label] = plan.compensator
            label_counts[next_label] = int(plan.compensator_count)
            next_label += 1
        vacancy_label = None
        if plan.vacancies > 0:
            vacancy_label = next_label
            label_elements[next_label] = None
            label_counts[next_label] = int(plan.vacancies)
            next_label += 1

        counts_all = {0: n_sr_supercell - sum(label_counts.values())}
        counts_all.update(label_counts)
        raw_total = multinomial_count(n_sr_supercell, counts_all)

        # Huge-space detection: if the first colour alone needs more subset
        # checks than the guard, growing the whole space is pointless.  With an
        # explicit/auto class-skeleton strategy we do not need to enumerate raw
        # combinations at all, so the plain combination limit is skipped.
        first_colors = sorted(
            [(int(lab), int(cnt)) for lab, cnt in label_counts.items() if cnt > 0],
            key=lambda x: (-x[1], x[0]),
        )
        first_combo = (
            math.comb(n_sr_supercell, first_colors[0][1]) if first_colors else 0
        )
        strategy = getattr(args, "truncation_strategy", "auto")
        use_skeleton = strategy == "class-skeleton" or (
            strategy == "auto" and first_combo > 5_000_000
        )

        n_fu_supercell = host.n_formula_units * na * nb * nc
        if raw_total > args.max_combinations and not use_skeleton:
            raise CliError(
                "COMBINATION_LIMIT",
                f"原始组合数 {raw_total:.4g} 超过上限 {args.max_combinations:.4g}"
                "（默认 1e7）。请减小超胞、降低掺杂浓度/个数，或显式调高 "
                "--max-combinations（可能非常慢）；若只需要按母体位点类分布的代表构型，"
                "可加 --truncation-strategy class-skeleton 并设置 --max-output。",
            )
        if raw_total > args.max_combinations and use_skeleton:
            LOGGER.warning(
                "原始组合数 %s 超过组合上限，但 %s 模式只按类占用向量生成代表构型，"
                "跳过组合数上限检查（仍会精确计算 Burnside 唯一构型数）。",
                f"{raw_total:.4g}", strategy,
            )

        # ---- enumerate --------------------------------------------------
        LOGGER.info("原始组合总数: %d；开始对称约化枚举...", raw_total)
        last_log = [time.time()]

        def progress(done, total):
            now = time.time()
            if now - last_log[0] > 5:
                last_log[0] = now
                LOGGER.info("  已枚举 %d / %d 个唯一构型", done, total)

        if use_skeleton:
            skeleton_cap = args.max_output if args.max_output else 5000
            variants = max(1, int(getattr(args, "skeleton_variants", 3)))
            LOGGER.warning(
                "组合空间过大（单步需检查 %s 个子集），改用「类分布骨架」输出："
                "对每个母体 Sr 位点类的占用向量生成最多 %d 套确定性代表构型"
                "（非随机抽样，非全量穷举）。",
                f"{first_combo:.3g}",
                variants,
            )
            enum = enumerate_class_skeleton(
                perms,
                n_sr_supercell,
                label_counts,
                class_of_site,
                max_output=skeleton_cap,
                variants_per_vector=variants,
            )
        else:
            enum = enumerate_configurations(
                perms,
                n_sr_supercell,
                label_counts,
                max_output=args.max_output,
                progress=progress,
            )
        LOGGER.info(
            "枚举完成: 原始 %d, 唯一(Burnside) %d, 输出 %d%s",
            enum.raw_total, enum.unique_total, enum.n_enumerated,
            "（截断）" if enum.truncated else "（全量）",
        )
        if enum.subset_guard_bypassed:
            warning = (
                "组合空间极大：未做全量轨道枚举，已启用「类分布骨架」"
                "（确定性代表集，非随机抽样，非全量穷举；详见报告）。"
                if enum.mode == "class-skeleton"
                else "组合空间极大：单步 k-子集检查数超过常规上限，已启用"
                "「截断惰性枚举」（只生成前 --max-output 套代表构型，非全量穷举）。"
            )
            LOGGER.warning(warning)
            crystal.warnings.append(warning)
        if enum.n_enumerated == 0:
            raise CliError("NO_CONFIGURATIONS", "没有生成任何构型，请检查掺杂输入。")
        if (
            not enum.truncated
            and enum.n_enumerated > OUTPUT_TOO_LARGE_DEFAULT
            and args.max_output == 0
        ):
            raise CliError(
                "OUTPUT_TOO_LARGE",
                f"全量输出会生成 {enum.n_enumerated} 套结构（> {OUTPUT_TOO_LARGE_DEFAULT}），"
                "为避免磁盘/时间爆炸已停止。请加 --max-output N 做截断输出，"
                "报告会醒目标注「非全量穷举」。",
            )

        # ---- per-configuration metrics + structure files ----------------
        jobs = args.jobs if args.jobs > 0 else min(8, os.cpu_count() or 4)

        common = dict(
            crystal=supercell_crystal,
            sr_sites=sr_sites,
            label_elements=label_elements,
            vacancy_label=vacancy_label,
            classes=classes,
            class_of_site=class_of_site,
            plan=plan,
            n_fu=n_fu_supercell,
            symprec=args.symprec,
            cn_cutoff=cutoff,
            geometry_only=args.geometry_only,
            sub_element=plugin.element,
        )

        def process_metrics(record):
            return record, compute_metrics(assignment=record.assignment, **common)

        LOGGER.info(
            "计算 %d 套构型的结构指纹（线程数 %d）...",
            enum.n_enumerated, jobs,
        )
        computed: list[tuple] = []
        if jobs > 1 and enum.n_enumerated > 1:
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                computed = list(pool.map(process_metrics, enum.records))
        else:
            computed = [process_metrics(record) for record in enum.records]
        LOGGER.info("指纹计算完成。")

        # ---- fingerprint de-duplication (spec: auto-merge identical ones) ----
        fp_groups: dict[tuple, list[int]] = {}
        by_id = {record.index: (record, metrics) for record, metrics in computed}
        for record, metrics in computed:
            fp_groups.setdefault(metrics.fingerprint, []).append(record.index)
        merged_groups = [ids for ids in fp_groups.values() if len(ids) > 1]
        if merged_groups and args.strict_fingerprints:
            example = merged_groups[0]
            validation_hint = ", ".join(str(i) for i in example[:6])
            raise CliError(
                "FINGERPRINT_COLLISION",
                f"有 {len(merged_groups)} 组对称不等价构型的指纹完全相同"
                f"（例如 cfg {validation_hint}）。按 --strict-fingerprints 要求报错退出；"
                "去掉该开关即可按规范自动合并。",
            )
        rep_of: dict[int, int] = {}
        merged_deg: dict[int, int] = {}
        for ids in fp_groups.values():
            rep = min(ids)
            rep_of.update({i: rep for i in ids})
            merged_deg[rep] = sum(by_id[i][0].degeneracy for i in ids)
        keep_pairs: list[tuple] = []
        for record, metrics in computed:
            if record.index != rep_of[record.index]:
                continue
            record.degeneracy = merged_deg[record.index]
            keep_pairs.append((record, metrics))
        n_merged_removed = len(computed) - len(keep_pairs)
        if merged_groups:
            LOGGER.warning(
                "指纹相同的构型已自动合并: %d 组，涉及 %d 套，合并后保留 %d 套",
                len(merged_groups), len(merged_groups) + n_merged_removed, len(keep_pairs),
            )

        # ---- write structure files only for the retained configurations ----
        structures_dir = out_dir / "structures"
        formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
        for fmt in formats:
            if fmt not in ("cif", "xsd", "poscar"):
                raise CliError("FORMAT", f"未知输出格式 {fmt!r}（可选 cif/xsd/poscar）")

        def emit(pair):
            record, metrics = pair
            struct, n_removed = make_output_structure(
                supercell_crystal,
                sr_sites,
                record.assignment,
                label_elements,
                vacancy_label,
            )
            present_counts = {
                (label_elements[lab] or "Va"): int(cnt)
                for lab, cnt in Counter(int(x) for x in record.assignment).items()
                if lab != 0
            }
            base = configuration_filename(
                record.index, present_counts, (na, nb, nc), record.signature_short
            )
            files = write_configuration_files(
                structures_dir, base, struct, supercell_crystal, formats
            )
            return record, metrics, files, n_removed

        LOGGER.info(
            "写出 %d 套结构文件（格式 %s）...", len(keep_pairs), ",".join(formats)
        )
        if jobs > 1 and len(keep_pairs) > 1:
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                processed = list(pool.map(emit, keep_pairs))
        else:
            processed = [emit(pair) for pair in keep_pairs]
        LOGGER.info("结构文件写出完成。")

        # ---- rows -------------------------------------------------------
        rows: list[dict] = []
        for record, metrics, files, n_removed in processed:
            values = metrics.values
            row: dict = {}
            row["config_id"] = record.index
            row["supercell"] = f"{na}x{nb}x{nc}"
            row["n_sub_sites"] = n_sr_supercell
            row["substitution_element"] = plugin.element
            for lab in sorted(label_counts):
                el = label_elements[lab] or "Va"
                row[f"n_{el}"] = int(label_counts[lab]) if lab in label_counts else 0
            row["formula_norm"] = values["formula_norm"]
            row["spacegroup_remaining"] = values["spacegroup_remaining"]
            row["spacegroup_remaining_number"] = values["spacegroup_remaining_number"]
            row["occupancy_by_class"] = values["occupancy_by_class"]
            row["defect_geometry"] = values["defect_geometry"]
            row["net_charge"] = values["net_charge"]
            row["n_atoms_total"] = values["n_atoms_total"]
            row["n_removed_atoms"] = int(n_removed)
            for key, value in sorted(values["pair_distances"].items()):
                row[f"dmin_{key.replace('-', '_')}"] = value
            for el, cn in sorted(values["cn"].items()):
                row[f"cn_{el}"] = cn
            for el, bond in sorted(values["mean_bond"].items()):
                row[f"mean_bond_{el}_O"] = bond
            for el in sorted(values["actual_atpct"]):
                row[f"{el}_atpct"] = round(values["actual_atpct"][el], 4)
                target = plan.targets_atpct.get(el)
                row[f"{el}_target_atpct"] = target
                delta = values["delta_atpct"].get(el)
                row[f"{el}_delta_atpct"] = None if delta is None else round(delta, 4)
            row["canonical_signature"] = record.signature
            row["signature_short"] = record.signature_short
            row["degeneracy"] = int(record.degeneracy)
            row["truncated_output"] = bool(enum.truncated)
            row["files"] = ";".join(files)
            rows.append(row)

        # ---- validations ------------------------------------------------
        validation: dict = {}
        sigs = [row["canonical_signature"] for row in rows]
        validation["signature_check"] = {
            "ok": len(set(sigs)) == len(sigs),
            "detail": f"{len(set(sigs))} unique / {len(sigs)} rows",
        }

        # fingerprint uniqueness after the (automatic) merge step
        fp_map: dict[tuple, int] = {}
        collisions = []
        for (record, metrics, *_rest) in processed:
            fp = metrics.fingerprint
            if fp in fp_map:
                collisions.append((fp_map[fp], record.index))
            else:
                fp_map[fp] = record.index
        if collisions:  # should be impossible after the merge above
            raise CliError(
                "FINGERPRINT_COLLISION",
                f"合并后仍存在指纹冲突（例如 cfg {collisions[0][0]} / cfg {collisions[0][1]}），"
                "请报告该输入参数。",
            )
        validation["fingerprint_check"] = {
            "ok": True,
            "detail": (
                f"输出 {len(rows)} 套指纹两两不同"
                + (
                    f"；同指纹构型已自动合并 {len(merged_groups)} 组"
                    f"（并入后共减少 {n_merged_removed} 套输出）"
                    if merged_groups
                    else ""
                )
            ),
        }

        non_neutral = [row["config_id"] for row in rows if int(row["net_charge"]) != 0]
        validation["charge_check"] = {
            "ok": not non_neutral or args.geometry_only,
            "detail": (
                "全部构型净电荷为 0"
                if not non_neutral
                else f"非中性构型 {non_neutral[:10]}（geometry-only 模式）"
            ),
        }

        if enum.complete:
            row_deg_sum = sum(int(row["degeneracy"]) for row in rows)
            validation["sum_check"] = {
                "ok": enum.sum_degeneracy == enum.raw_total
                and row_deg_sum == enum.sum_degeneracy,
                "detail": (
                    f"{enum.sum_degeneracy} == {enum.raw_total}"
                    + (f"；CSV degeneracy 合计 {row_deg_sum}" if row_deg_sum != enum.sum_degeneracy else "")
                ),
            }
            validation["burnside_check"] = {
                "ok": enum.n_enumerated == enum.unique_total,
                "detail": f"{enum.n_enumerated} == {enum.unique_total}",
            }
        else:
            validation["sum_check"] = {
                "ok": True,
                "skip": True,
                "detail": "截断输出：仅对写出子集计算，完整空间用 Burnside 计数校验",
            }
            validation["burnside_check"] = {
                "ok": True,
                "skip": True,
                "detail": (
                    f"Burnside 唯一构型数 {enum.unique_total}；输出 {enum.n_enumerated}（截断）"
                ),
            }

        # round-trip check on a deterministic sample of written files
        expected_atoms = supercell_crystal.n_atoms - plan.vacancies
        sample = rows if len(rows) <= 12 else [rows[0], rows[len(rows) // 2], rows[-1]]
        roundtrip_ok = True
        roundtrip_detail = []
        for row in sample:
            for rel in str(row["files"]).split(";"):
                if not rel:
                    continue
                full = out_dir / rel
                try:
                    if full.suffix == ".xsd":
                        data = read_xsd(full)
                        n_read = len(data.elements)
                    else:
                        from pymatgen.core import Structure

                        n_read = len(Structure.from_file(str(full)))
                except Exception as exc:
                    roundtrip_ok = False
                    roundtrip_detail.append(f"{rel}: {exc}")
                    continue
                if n_read != expected_atoms:
                    roundtrip_ok = False
                    roundtrip_detail.append(
                        f"{rel}: {n_read} atoms != {expected_atoms}"
                    )
        validation["roundtrip_check"] = {
            "ok": roundtrip_ok,
            "detail": "样例结构重新读回且原子数正确"
            if roundtrip_ok
            else "; ".join(roundtrip_detail[:5]),
        }

        # ---- report / csv / summary -------------------------------------
        plan_compensation = args.compensation or plugin.default_compensation
        angles = _lattice_angles(crystal.lattice)
        ctx = {
            "out_dir": str(out_dir),
            "command": " ".join(sys.argv),
            "structure_file": str(structure_file),
            "expanded": bool(crystal.expanded_from_asymmetric),
            "n_asym": crystal.n_asymmetric_atoms,
            "n_atoms": crystal.n_atoms,
            "declared_sg": crystal.spacegroup_name,
            "detected_sg": class_info["spglib_symbol"],
            "detected_sg_number": class_info["spglib_number"],
            "host": host,
            "plugin": plugin,
            "sub_element": plugin.element,
            "classes": classes,
            "n_geo_classes": class_info["n_geo_classes"],
            "literature_note": plugin.literature_note,
            "lattice": np.linalg.norm(crystal.lattice, axis=1),
            "angles": angles,
            "volume": crystal.volume(),
            "supercell": (na, nb, nc),
            "auto_cell": (auto_result.as_dict() if auto_result is not None else None),
            "supercell_atoms": supercell_crystal.n_atoms,
            "n_sr_supercell": n_sr_supercell,
            "n_fu_supercell": n_fu_supercell,
            "cn_cutoff": cutoff,
            "symprec": args.symprec,
            "compensation": plan_compensation,
            "plan": plan,
            "group_meta": group_meta,
            "enum": enum,
            "output_rows": len(rows),
            "merged_groups": len(merged_groups),
            "merged_removed": n_merged_removed,
            "warnings": list(crystal.warnings),
        }
        csv_path = out_dir / "configurations.csv"
        write_configurations_csv(csv_path, rows)
        report_path = out_dir / "report.md"
        write_report(report_path, ctx, rows, validation)
        LOGGER.info("已写出 configurations.csv (%d 行), report.md", len(rows))

        deg_hist = {
            str(deg): int(cnt) for deg, cnt in sorted(enum.degeneracy_hist.items())
        }
        summary.update(
            {
                "status": "ok",
                "error": None,
                "run_dir": str(out_dir),
                "plugin": plugin.as_dict(),
                "supercell_selection": (
                    auto_result.as_dict()
                    if auto_result is not None
                    else {"mode": "manual", "supercell": [na, nb, nc]}
                ),
                "input": {
                    "structure": str(structure_file),
                    "supercell": [na, nb, nc],
                    "supercell_mode": ("auto" if auto_result is not None else "manual"),
                    "host": host.host,
                    "formula": host.formula,
                    "spacegroup": class_info["spglib_symbol"],
                    "it_number": class_info["spglib_number"],
                    "declared_spacegroup": crystal.spacegroup_name,
                    "n_atoms": crystal.n_atoms,
                    "n_asymmetric_atoms": crystal.n_asymmetric_atoms,
                    "expanded_from_asymmetric": bool(crystal.expanded_from_asymmetric),
                    "substitution_element": plugin.element,
                    "n_sub_parent": n_sr_parent,
                    "n_sub_supercell": n_sr_supercell,
                    "supercell_atoms": supercell_crystal.n_atoms,
                    "lattice": [float(x) for x in np.linalg.norm(crystal.lattice, axis=1)],
                    "angles": [float(x) for x in angles],
                    **(
                        {"n_sr_parent": n_sr_parent, "n_sr_supercell": n_sr_supercell}
                        if plugin.element == "Sr"
                        else {}
                    ),
                },
                "doping": {
                    "compensation": plan_compensation,
                    "requested": [spec.raw for spec in specs],
                    "counts": {
                        spec.element: int(plan.counts[spec.element]) for spec in specs
                    },
                    "compensator": plan.compensator,
                    "compensator_count": int(plan.compensator_count),
                    "vacancies": int(plan.vacancies),
                    "net_charge": int(plan.net_charge),
                    "messages": list(plan.messages),
                },
                "stats": {
                    "raw_combinations": int(enum.raw_total),
                    "unique_configurations": int(enum.unique_total),
                    "enumerated": int(enum.n_enumerated),
                    "output_rows": int(len(rows)),
                    "merged_fingerprint_groups": int(len(merged_groups)),
                    "merged_removed": int(n_merged_removed),
                    "truncated": bool(enum.truncated),
                    "max_output": int(args.max_output),
                    "max_combinations": float(args.max_combinations),
                    "sum_degeneracy_enumerated": int(enum.sum_degeneracy),
                    "degeneracy_min": min(enum.degeneracy_hist)
                    if enum.degeneracy_hist
                    else None,
                    "degeneracy_max": max(enum.degeneracy_hist)
                    if enum.degeneracy_hist
                    else None,
                    "degeneracy_histogram": deg_hist,
                    "subset_guard_bypassed": bool(enum.subset_guard_bypassed),
                    "max_subset_combinations_seen": int(enum.max_subset_combinations_seen),
                    "mode": getattr(enum, "mode", "prefix"),
                    "skeleton_variants": int(getattr(enum, "skeleton_variants", 1)),
                },
                "classes": [
                    {
                        "id": cls.class_id + 1,
                        "wyckoff": cls.wyckoff,
                        "multiplicity": cls.multiplicity,
                        "cn": cls.cn,
                        "mean_bond": round(cls.mean_bond, 4),
                        "min_bond": round(cls.min_bond, 4),
                        "max_bond": round(cls.max_bond, 4),
                    }
                    for cls in classes
                ],
                "configs": [
                    {
                        "id": row["config_id"],
                        "signature_short": row["signature_short"],
                        "degeneracy": row["degeneracy"],
                        "formula": row["formula_norm"],
                        "spacegroup": row["spacegroup_remaining"],
                        "spacegroup_number": row["spacegroup_remaining_number"],
                        "net_charge": row["net_charge"],
                        "files": str(row["files"]).split(";") if row["files"] else [],
                        "occupancy_by_class": row["occupancy_by_class"],
                    }
                    for row in rows
                ],
                "warnings": list(crystal.warnings),
                "report": "report.md",
                "csv": "configurations.csv",
                "log": "run.log",
                "summary": str(summary_path),
                "elapsed_seconds": round(time.time() - t0, 2),
            }
        )
        write_summary_json(summary_path, summary)
        if summary_path != out_dir / "summary.json":
            write_summary_json(out_dir / "summary.json", summary)

        # ---- console summary -------------------------------------------
        LOGGER.info("=" * 70)
        LOGGER.info(
            "完成。基体 %s（插件 %s），超胞 %dx%dx%d，%s 位 %d",
            host.host, plugin.id, na, nb, nc, plugin.label, n_sr_supercell,
        )
        LOGGER.info("电荷补偿: %s，净电荷 %d", plan_compensation, plan.net_charge)
        LOGGER.info(
            "原始组合总数 %d；对称唯一构型 %d；本次写出 %d 套%s",
            enum.raw_total, enum.unique_total, len(rows),
            "（截断，非全量穷举）" if enum.truncated else "（全量枚举）",
        )
        if merged_groups:
            LOGGER.info(
                "注: %d 组指纹相同的构型已自动合并（共减少 %d 套输出）",
                len(merged_groups), n_merged_removed,
            )
        LOGGER.info("输出目录: %s", out_dir)
        LOGGER.info("总耗时 %.1f s", time.time() - t0)
        return 0

    except (HostError, DopingError, AutoCellError, EnumerationError, XsdError, SymmetryError, PluginError, CliError) as exc:
        code = getattr(exc, "code", None)
        if code is None:
            if isinstance(exc, XsdError):
                code = "XSD_PARSE"
            elif isinstance(exc, HostError):
                code = "HOST"
            elif isinstance(exc, DopingError):
                code = "DOPING"
            elif isinstance(exc, SymmetryError):
                code = "SYMMETRY"
            elif isinstance(exc, PluginError):
                code = exc.code
            elif isinstance(exc, AutoCellError):
                code = exc.code
            else:
                code = "ERROR"
        message = getattr(exc, "message", str(exc))
        exit_code = getattr(exc, "exit_code", 2)
        LOGGER.error("%s: %s", code, message)
        summary.update(
            {"status": "error", "error": {"code": code, "message": message}}
        )
        try:
            write_summary_json(summary_path, summary)
            if summary_path != out_dir / "summary.json":
                write_summary_json(out_dir / "summary.json", summary)
        except Exception:
            pass
        return exit_code
    except Exception as exc:  # unexpected
        LOGGER.error("未预期错误: %s", exc)
        LOGGER.error(traceback.format_exc())
        summary.update(
            {
                "status": "error",
                "error": {"code": "UNEXPECTED", "message": f"{type(exc).__name__}: {exc}"},
            }
        )
        try:
            write_summary_json(summary_path, summary)
        except Exception:
            pass
        return 1


def _list_plugins() -> int:
    try:
        plugins = discover_plugins()
    except PluginError as exc:
        print(f"[ERROR] {exc.code}: {exc.message}", file=sys.stderr)
        return 2
    for plugin_id in sorted(plugins):
        plugin = plugins[plugin_id]
        print(
            f"{plugin.id}\t{plugin.display_name}\tcell={plugin.cell_formula}\t"
            f"site={plugin.element}\tcompensation={','.join(plugin.compensations)}\t"
            f"path={plugin.path}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "晶胞插件化对称性穷举掺杂构型生成器：读取未掺杂 .xsd/.cif，"
            "自动匹配具体晶胞插件（Sr3SiO5 / YAG / 自定义），按完整对称群穷举"
            "可替代子晶格占据方式并合并等价构型。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例（Sr3SiO5，个数模式）:\n"
            "  python run_enum.py --structure examples/input_synthetic "
            "--supercell 1 1 1 --dopant Eu3+=2 --out runs/demo\n\n"
            "示例（YAG，同价 Ce3+ 取代 Y）:\n"
            "  python run_enum.py --structure plugins/yag/host.cif "
            "--supercell 1 1 1 --dopant Ce3+=1 --compensation none --out runs/yag_demo\n"
            "提示: 扩胞越大组合数增长越快；大超胞建议先用 --max-output 截断。\n"
        ),
    )
    parser.add_argument(
        "--structure", default=".",
        help="未掺杂结构文件 .xsd/.cif，或包含唯一 *.xsd 的目录（默认: 当前目录，自动发现）",
    )
    parser.add_argument(
        "--supercell", nargs=3, type=int, default=None, metavar=("NA", "NB", "NC"),
        help=(
            "手动超胞倍数（如 1 3 2）。省略时：个数模式默认 1 1 1；"
            "只给 at%% 浓度时自动按浓度扩胞（见 --auto-supercell）"
        ),
    )
    parser.add_argument(
        "--auto-supercell", action="store_true",
        help="按 at%% 浓度自动搜索合适超胞（与 --supercell 互斥；省略超胞给浓度时自动启用）",
    )
    parser.add_argument(
        "--concentration-tolerance", type=float, default=0.05,
        help="自动扩胞允许的浓度偏差（at%%，默认 0.05；0 表示必须精确实现）",
    )
    parser.add_argument(
        "--auto-max-cells", type=int, default=20,
        help="自动扩胞最多搜索多少个母体单胞（默认 20）",
    )
    parser.add_argument(
        "--auto-max-sites", type=int, default=600,
        help="自动扩胞允许的最大可替代位点数（默认 600）",
    )
    parser.add_argument(
        "--dopant", action="append", default=[], metavar="SPEC",
        help="掺杂剂，可重复: Eu3+=2（个数）或 Eu3+=6.25at%%（浓度）；价态必填",
    )
    parser.add_argument(
        "--plugin", default=None, metavar="ID",
        help="强制指定晶胞插件 id（默认按结构自动匹配；用 --list-plugins 查看）",
    )
    parser.add_argument(
        "--list-plugins", action="store_true",
        help="列出可用晶胞插件后退出",
    )
    parser.add_argument(
        "--compensation", default=None,
        help="电荷补偿方案（默认取插件默认值；常见: vacancy / Li / Na / K / none）",
    )
    parser.add_argument("--out", default=None, help="输出目录（默认 runs/run_<时间戳>）")
    parser.add_argument("--json-summary", default=None, help="summary.json 路径（可选）")
    parser.add_argument(
        "--max-combinations", type=float, default=1e7,
        help="原始组合数上限（默认 1e7）",
    )
    parser.add_argument(
        "--max-output", type=int, default=0,
        help="最多输出 N 套（0=全量；截断时报告会标注非全量穷举）",
    )
    parser.add_argument(
        "--skeleton-variants", type=int, default=3,
        help=(
            "class-skeleton 模式下每个类占用向量最多输出的结构数（默认 3；"
            "1=旧版每向量一套；只增加输出，不改变原始/唯一构型计数与电荷计算）"
        ),
    )
    parser.add_argument(
        "--symprec", type=float, default=1e-3,
        help="spglib 对称性容差 A（默认 1e-3；报告会写明）",
    )
    parser.add_argument(
        "--cn-cutoff", type=float, default=None,
        help="母体-氧配位距离截断 A（默认取插件值，Sr3SiO5=3.05, YAG=2.80）",
    )
    parser.add_argument(
        "--formats", default="cif,xsd,poscar",
        help="输出结构格式，逗号分隔: cif,xsd,poscar（默认全部）",
    )
    parser.add_argument(
        "--jobs", type=int, default=0,
        help="指纹/写文件线程数（0=自动）",
    )
    parser.add_argument("--geometry-only", action="store_true", help="允许非中性纯几何模型")
    parser.add_argument("--allow-sr2sio4", action="store_true", help="允许 Sr2SiO4 基体")
    parser.add_argument("--allow-extra", action="store_true", help="忽略输入中的额外元素")
    parser.add_argument(
        "--truncation-strategy", default="auto",
        choices=["auto", "prefix", "class-skeleton"],
        help=(
            "超大规模时的截断策略：auto=前缀枚举，组合过大时自动改类分布骨架；"
            "prefix=仅输出枚举树前缀；class-skeleton=每个母体可替代位点类占用向量最多 N 套代表（N 由 --skeleton-variants 控制）"
        ),
    )
    parser.add_argument(
        "--strict-fingerprints", action="store_true",
        help="指纹完全相同时报错退出（默认按规范自动合并）",
    )
    parser.add_argument("--overwrite", action="store_true", help="清空已存在的输出目录")
    parser.add_argument("--version", action="version", version=f"dopenum {__version__}")
    return parser


def main(argv=None) -> int:
    _reconfigure_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "list_plugins", False):
        return _list_plugins()
    return run(args)
