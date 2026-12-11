"""Output writers: structures (CIF / xsd / POSCAR), configurations.csv, report.md."""

from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

from .fingerprint import normalized_formula
from .xsd_io import write_xsd_p1

DEFAULT_BOUNDARY_STATEMENTS = [
    "结构文件只写元素符号；氧化态是建模假设，不写入原子对象；做 CASTEP/DMol3/VASP 前须自行设置形式电荷与赝势。",
    "电荷补偿是结构模型假设，不代表缺陷热力学；不同方案应比较形成能后再定。",
    "对称约化按所选 symprec 与空间群判定，容差不同会改变唯一构型数；报告里写明 symprec。",
    "结构对称不等价且局域几何不同 ≠ 带隙/发光/形成能一定不同；最终物性差异需后续 DFT 或实验验证，程序不得谎称「保证物性不同」。",
    "扩胞越大组合数爆炸越快，上量子计算前先评估算力与构型数量。",
]


def make_output_structure(
    crystal,
    sr_sites: list[int],
    assignment: np.ndarray,
    label_elements: dict[int, str | None],
    vacancy_label: int | None,
):
    """Build a pymatgen Structure for one configuration (vacancies removed)."""
    from pymatgen.core import Lattice, Structure

    sr_lookup = {int(site): pos for pos, site in enumerate(sr_sites)}
    species: list[str] = []
    fracs: list[np.ndarray] = []
    for atom_i, (el, f) in enumerate(zip(crystal.elements, crystal.frac)):
        pos = sr_lookup.get(atom_i)
        if pos is None:
            species.append(el)
            fracs.append(f)
            continue
        lab = int(assignment[pos])
        if vacancy_label is not None and lab == vacancy_label:
            continue
        species.append(label_elements.get(lab, "Sr"))
        fracs.append(f)
    struct = Structure(
        Lattice(np.asarray(crystal.lattice, dtype=float)),
        species,
        np.array(fracs, dtype=float),
        coords_are_cartesian=False,
    )
    return struct, len(crystal.elements) - len(species)


def configuration_filename(
    cfg_id: int, counts: dict[str, int], supercell, signature_short: str
) -> str:
    bits = [f"cfg_{cfg_id:04d}"]
    for el in sorted(counts):
        if counts[el]:
            bits.append(f"{el}{counts[el]}")
    bits.append("x".join(str(int(x)) for x in supercell))
    bits.append(signature_short)
    return "_".join(bits)


def _relative_posix(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix()


def write_configuration_files(
    structures_dir: Path,
    base_name: str,
    struct,
    crystal,
    formats: list[str],
) -> list[str]:
    """Write one configuration in the requested formats; return relative paths."""
    structures_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    if "cif" in formats:
        from pymatgen.io.cif import CifWriter

        path = structures_dir / f"{base_name}.cif"
        CifWriter(struct, symprec=None).write_file(str(path))
        written.append(_relative_posix(path, structures_dir.parent))
    if "poscar" in formats:
        from pymatgen.io.vasp import Poscar

        path = structures_dir / f"{base_name}.vasp"
        Poscar(struct).write_file(str(path))
        written.append(_relative_posix(path, structures_dir.parent))
    if "xsd" in formats:
        path = structures_dir / f"{base_name}.xsd"
        write_xsd_p1(
            path,
            lattice=crystal.lattice,
            elements=[site.specie.symbol for site in struct],
            frac=np.array(struct.frac_coords, dtype=float),
            name=base_name,
        )
        written.append(_relative_posix(path, structures_dir.parent))
    return written


def _fmt(value, nd=3):
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.{nd}f}"
    return value


def write_configurations_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        raise ValueError("no configuration rows to write")
    fieldnames: list[str] = []
    for key in rows[0]:
        if key not in fieldnames:
            fieldnames.append(key)
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _fmt(row.get(k)) for k in fieldnames})


def write_summary_json(path: Path, summary: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)


def _class_table(classes, sub_element: str = "Sr") -> list[str]:
    lines = [
        f"| 类编号 | Wyckoff | 位数 | {sub_element}-O CN | 平均键长 (A) | 最短 (A) | 最长 (A) |",
        "|---|---|---|---|---|---|---|",
    ]
    for cls in classes:
        lines.append(
            f"| {cls.class_id + 1} | {cls.wyckoff} | {cls.multiplicity} | {cls.cn} | "
            f"{cls.mean_bond:.3f} | {cls.min_bond:.3f} | {cls.max_bond:.3f} |"
        )
    return lines


def write_report(path: Path, ctx: dict, rows: list[dict], validation: dict) -> None:
    """Human-readable Chinese report with all assumptions and boundary notes."""
    c = ctx
    plan = c["plan"]
    host = c["host"]
    plugin = c.get("plugin")
    sub = c.get("sub_element") or getattr(host, "sub_element", "Sr")
    z_host = int(getattr(plan, "host_valence", 2))
    enum = c["enum"]
    group = c["group_meta"]
    lines: list[str] = []
    add = lines.append

    title = plugin.display_name if plugin is not None else host.host
    add(f"# {title} 对称性穷举掺杂构型生成报告")
    add("")
    add(f"- 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    add(f"- 运行目录: `{c['out_dir']}`")
    add(f"- 命令: `{c['command']}`")
    add("")
    add("## 1. 输入与基体判别")
    add("")
    add(f"- 结构文件: `{c['structure_file']}`")
    add(f"- 读取方式: {'不对称单元 + 空间群操作展开' if c['expanded'] else '完整晶胞（P1 或已展开）'}"
        f"；不对称单元原子数 {c['n_asym']}，展开后原子数 {c['n_atoms']}")
    add(f"- 文件声明空间群: {c.get('declared_sg') or '未声明'}；spglib 识别: "
        f"{c['detected_sg']} (#{c['detected_sg_number']})")
    add(f"- 基体: **{host.host}**，化学式 {host.formula}，"
        f"每个晶胞 {host.n_formula_units} 个化学式单位（Z = {host.n_formula_units}）")
    add(f"- 晶格常数: a = {c['lattice'][0]:.4f} A, b = {c['lattice'][1]:.4f} A, "
        f"c = {c['lattice'][2]:.4f} A, alpha = {c['angles'][0]:.3f}°, "
        f"beta = {c['angles'][1]:.3f}°, gamma = {c['angles'][2]:.3f}°，"
        f"V = {c['volume']:.3f} A^3")
    add(f"- 超胞: ({c['supercell'][0]}, {c['supercell'][1]}, {c['supercell'][2]})，"
        f"超胞原子数 {c['supercell_atoms']}，其中 {sub} 位 {c['n_sr_supercell']} 个，"
        f"化学式单位 {c['n_fu_supercell']} 个")
    add("")
    if c.get("auto_cell"):
        auto = c["auto_cell"]
        chosen = auto["chosen"]
        add("### 1.1 超胞自动选择（浓度模式）")
        add("")
        add(f"- 目标浓度: " + ", ".join(
            f"{el} {val:g} at%" for el, val in auto["target_atpct"].items()
        ) + f"；允许偏差 ≤ {auto['tolerance_atpct']:g} at%")
        add(f"- 搜索范围: 单胞数 ≤ {auto['search']['max_unit_cells']}，"
            f"可替代位点 ≤ {auto['search']['max_sub_sites']}，"
            f"单方向倍数 ≤ {auto['search']['max_multiplier']}")
        add(f"- **选定超胞: {chosen['supercell'][0]} × {chosen['supercell'][1]} × "
            f"{chosen['supercell'][2]}（{chosen['unit_cells']} 个母体单胞，"
            f"{chosen['n_sub_sites']} 个 {sub} 位）**")
        actual_txt = ", ".join(
            f"{el} 实际 {val:.4f} at%" for el, val in chosen["actual_atpct"].items()
        )
        add(f"- 实际浓度: {actual_txt}；最大偏差 {chosen['max_error_atpct']:.4f} at%")
        counts_txt = ", ".join(f"{el}{n}" for el, n in chosen["counts"].items())
        add(f"- 计数: {counts_txt}；{sub} 空位 {chosen['vacancies']}；"
            f"补偿 {chosen['compensator'] or '无'}；净电荷 {chosen['net_charge']}")
        add("")
        add("| 超胞 | 单胞数 | 位点数 | 计数 | 空位 | 实际 at% | 最大偏差 at% |")
        add("|---|---|---|---|---|---|---|")
        for cand in auto["candidates"]:
            actual = ", ".join(
                f"{el}={val:.3f}" for el, val in cand["actual_atpct"].items()
            )
            counts = ", ".join(f"{el}{n}" for el, n in cand["counts"].items())
            mark = " **(选定)**" if cand is auto["candidates"][0] else ""
            add(f"| {cand['supercell'][0]}x{cand['supercell'][1]}x{cand['supercell'][2]}{mark} | "
                f"{cand['unit_cells']} | {cand['n_sub_sites']} | {counts} | "
                f"{cand['vacancies']} | {actual} | {cand['max_error_atpct']:.4f} |")
        add("")
        add(f"> 选择规则：{auto['selection_rule']} 表中列出的是容差内按浓度误差排序的候选；"
            "未满足容差的超胞不会输出。")
        add("")
    add(f"## 2. 母体 {sub} 位点分型")
    add("")
    add(f"{sub}-O 配位判据：距离 <= {c['cn_cutoff']:.3f} A 计入配位（周期最小像）。"
        f"位点分类同时由 spglib 等价原子（Wyckoff）与 CN/键长几何指纹交叉核对"
        f"（几何类数 {c['n_geo_classes']}，对称类数 {len(c['classes'])}）。")
    add("")
    lines.extend(_class_table(c["classes"], sub))
    add("")
    add(c["literature_note"])
    add("")
    add("## 3. 掺杂与电荷补偿")
    add("")
    add(f"- 补偿方案: **{c['compensation']}**")
    for spec in plan.dopants:
        add(f"- {spec.element}{spec.valence}+: 输入 {spec.raw} -> 实际 {plan.counts[spec.element]} 个")
    if plan.compensator:
        add(f"- 碱金属补偿: {plan.compensator} 个数 = {plan.compensator_count}")
    add(f"- {sub} 空位 V_{sub}: {plan.vacancies} 个")
    add(f"- 净有效电荷: {plan.net_charge}（定义：Σ(掺杂价态−{sub}{z_host}+)·n − {z_host}·n(V_{sub}) − 补偿项）")
    for msg in plan.messages:
        add(f"- {msg}")
    add("")
    valences_txt = " / ".join(
        f"{el}{v:+d}" for el, v in sorted((plugin.valences if plugin else {}).items())
    )
    add(f"价态假设（插件 {plugin.id if plugin else '-'}）：{valences_txt}。有效电荷 = 掺杂价态 − {sub}{z_host}+。")
    add("")
    add("## 4. 对称群与组合穷举")
    add("")
    add(f"- 完整对称群 G = 母体空间群 × 超胞平移群；作用在 {c['n_sr_supercell']} 个 {sub} 位上的"
        f"独立置换数 |G| = {group['n_unique_site_perms']}"
        f"（spglib 原始操作数 {group['n_spacegroup_ops']}）")
    add(f"- 组合数公式: N! / ∏(k_i!) = **{enum.raw_total}**")
    add(f"- Burnside 引理精确唯一构型数: **{enum.unique_total}**")
    add(f"- 实际枚举输出构型数: **{enum.n_enumerated}**"
        + ("（已截断，非全量穷举）" if enum.truncated else "（全量）"))
    if c.get("output_rows") is not None and c.get("output_rows") != enum.n_enumerated:
        add(f"- 指纹相同构型自动合并后最终写出: **{c['output_rows']}** 套"
            f"（合并 {c['merged_groups']} 组，减少 {c['merged_removed']} 套；"
            "CSV 中 degeneracy 为该合并组内各对称轨道简并度之和）")
        add("")
        add("> 合并说明：这些构型在对称群 G 下不属于同一轨道（canonical_signature 不同），"
            "但剩余空间群、母体位点类占用、缺陷簇内距离与相对晶轴取向、配位数/键长、"
            "归一化化学式与净电荷全部相同，即局域几何在刚体等距意义下相同。"
            "按验收规则 3.4 自动合并为一套代表；如需强制报错检查，请加 "
            "`--strict-fingerprints`。")
    add(f"- 简并度统计: 最小 {min(enum.degeneracy_hist) if enum.degeneracy_hist else '-'}，"
        f"最大 {max(enum.degeneracy_hist) if enum.degeneracy_hist else '-'}，"
        f"输出子集简并度之和 {enum.sum_degeneracy}"
        + ("（截断时仅为子集）" if enum.truncated else ""))
    if enum.truncated:
        add("")
        add("> **警告：本次输出为截断输出（非全量穷举）。** "
            f"仅写出前 {enum.n_enumerated} 套代表构型；原始组合总数与 Burnside 唯一构型数"
            "仍基于完整组合空间计算，但逐套指纹/简并度只覆盖写出的子集。")
    if getattr(enum, "mode", "prefix") == "class-skeleton":
        add("")
        variants = int(getattr(enum, "skeleton_variants", 1))
        add("> **输出模式：类分布骨架（class-skeleton）。** 完整组合空间远大于可写出的规模，"
            f"本模式对**每个母体 {sub} 位点类的掺杂占用向量**（例如按类分布计数、"
            "几个落在 4c）生成确定性代表构型；同一类向量内部的位点排列未被穷举。"
            + (
                f"本次每个类占用向量最多输出 **{variants}** 套结构：首套为按位点顺序的"
                "基准代表，其余为同向量内确定性的旋转/反向填充变体（canonical signature "
                "互不相同，属于不同轨道；不是随机抽样，也不是全量穷举）。"
                if variants > 1 else
                "每个类占用向量只输出一套代表构型（旧版行为）。"
            )
            + "这是确定性的粗粒化代表集，**不是**随机抽样，也**不是**全量对称不等价构型。")
    if getattr(enum, "subset_guard_bypassed", False):
        add("")
        add("> **规模警告：组合空间极大。** 单步 k-子集检查数超过常规保护阈值，"
            "程序启用了截断惰性枚举，只保证按枚举顺序生成前 N 套对称不等价代表构型；"
            "这些构型**不是**对整个空间的均匀/随机代表集，请勿据此统计构型分布。")
    add("")
    add("简并度分布：")
    add("")
    add("| 简并度 | 构型数 |")
    add("|---|---|")
    for deg in sorted(enum.degeneracy_hist):
        add(f"| {deg} | {enum.degeneracy_hist[deg]} |")
    add("")
    add("## 5. 完备性与去重校验")
    add("")
    for key, label in (
        ("sum_check", "∑degeneracy == 原始组合总数（全量时）"),
        ("burnside_check", "枚举数 == Burnside 唯一构型数（全量时）"),
        ("signature_check", "输出集合内任意两套 canonical_signature 不同"),
        ("fingerprint_check", "输出集合内指纹向量两两不同"),
        ("charge_check", "每套构型净有效电荷 == 0"),
        ("roundtrip_check", "输出结构文件可被 CIF/xsd/POSCAR 解析器重新读回，原子数正确"),
    ):
        item = validation.get(key, {})
        status = "PASS" if item.get("ok") else ("SKIP" if item.get("skip") else "FAIL")
        add(f"- {label}: **{status}** - {item.get('detail', '')}")
    add("")
    add("## 6. 构型指纹摘要（前 15 套）")
    add("")
    if rows:
        header = (
            "| ID | 化学式(每化学式单位) | 剩余空间群 | 净电荷 | 简并度 | signature |"
        )
        add(header)
        add("|---|---|---|---|---|---|")
        for row in rows[:15]:
            add(
                f"| {row.get('config_id')} | {row.get('formula_norm')} | "
                f"{row.get('spacegroup_remaining')} | {row.get('net_charge')} | "
                f"{row.get('degeneracy')} | `{row.get('signature_short')}` |"
            )
        add("")
        add(f"完整指纹见 `configurations.csv`（共 {len(rows)} 行）。")
    add("")
    add("## 7. 输出文件")
    add("")
    add("- `configurations.csv`: 全部指纹列。")
    add("- `structures/`: 每套构型的结构文件（.cif / .xsd / .vasp）。")
    add("- `run.log`: 运行日志。")
    add("- `summary.json`: 供程序/界面读取的运行摘要。")
    add("")
    add("## 8. 假设、默认值与边界声明")
    add("")
    add(f"- symprec = {c['symprec']:g} A；改变该容差会改变唯一构型数。")
    add(f"- {sub}-O 配位截断 = {c['cn_cutoff']:.3f} A。")
    add("- 未掺杂母体晶胞直接按输入结构使用，不进行 DFT 弛豫；掺杂后结构未弛豫。")
    add("- 从 CIF/xsd 读入时不做磁性、占据率无序、部分占据处理（遇到则应在输入前清理）。")
    add("- 本程序不调用 Materials Studio GUI/COM；`.xsd` 按 MS 23.1 XML 容器格式生成，"
        "已用程序自身解析器与 XML 解析器回读校验，但未在 MS 真机中逐套打开验证"
        "（无 MS 真机验证声明）。若 MS 导入 `.xsd` 失败，请改用 `.cif`（通用格式，MS 也可直接打开）。")
    add("")
    add("必须原样保留的边界声明：")
    add("")
    boundary = (
        list(plugin.boundary_statements)
        if plugin is not None and plugin.boundary_statements
        else list(DEFAULT_BOUNDARY_STATEMENTS)
    )
    for index, statement in enumerate(boundary, 1):
        add(f"{index}. {statement}")
    add("")
    if c.get("warnings"):
        add("## 9. 警告")
        add("")
        for warning in c["warnings"]:
            add(f"- {warning}")
        add("")

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
