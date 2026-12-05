"""Dopant parsing, concentration conversion and charge compensation.

Material-agnostic: the host sublattice element, its formal valence and the
allowed compensation schemes come from a :class:`dopenum.plugins.CellPlugin`.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

_DOPANT_RE = re.compile(
    r"^\s*([A-Z][a-z]?)\s*([0-9]+)?\s*\+?\s*[=:]\s*([0-9]*\.?[0-9]+)\s*(at%|%)?\s*$"
)


class DopingError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class DopantSpec:
    element: str
    valence: int
    mode: str                 # "count" or "concentration"
    value: float
    raw: str

    def effective_charge(self, host_valence: int) -> int:
        """Kroeger-Vink effective charge of the substituent on the host site."""
        return int(self.valence - host_valence)

    @property
    def charge_residual(self) -> int:
        """Legacy property assuming a 2+ host site."""
        return int(self.valence - 2)


@dataclass
class OccupancyPlan:
    dopants: list[DopantSpec]
    counts: dict[str, int]           # dopant element -> count (after adjustments)
    vacancies: int
    compensator: str | None
    compensator_count: int
    net_charge: int
    n_sr: int                        # number of substitutable sites
    messages: list[str] = field(default_factory=list)
    targets_atpct: dict[str, float | None] = field(default_factory=dict)
    host_element: str = "Sr"
    host_valence: int = 2
    compensator_valence: int | None = None


def parse_dopant(
    text: str,
    host_elements: set[str] | None = None,
    host_element: str = "Sr",
) -> DopantSpec:
    """Parse ``Eu3+=2`` (count) or ``Eu3+=6.25at%`` (concentration)."""
    host_elements = set(host_elements or {"Sr", "Si", "O"})
    raw = str(text)
    cleaned = raw.replace(" ", "").replace("＋", "+")
    m = _DOPANT_RE.match(cleaned.replace(" ", ""))
    if not m:
        raise DopingError(
            "DOPANT_SYNTAX",
            f"无法解析掺杂输入 {raw!r}。正确写法示例：Eu3+=2 或 Eu3+=6.25at%"
            f"（元素+价态=个数/浓度；只替 {host_element} 位）。",
        )
    element = m.group(1)
    valence_txt = m.group(2)
    value_txt = m.group(3)
    unit = m.group(4)
    if valence_txt is None:
        raise DopingError(
            "DOPANT_VALENCE",
            f"掺杂输入 {raw!r} 缺少价态，请显式写成例如 Eu3+=2 / Ba2+=2 / Li+=2。",
        )
    valence = int(valence_txt)
    try:
        value = float(value_txt)
    except ValueError as exc:  # pragma: no cover - regex already guarantees a number
        raise DopingError("DOPANT_SYNTAX", f"非法数值 {value_txt!r}") from exc
    mode = "concentration" if unit else "count"
    if mode == "count" and abs(value - round(value)) > 1e-9:
        raise DopingError(
            "DOPANT_SYNTAX",
            f"个数必须是整数；{raw!r} 不是整数。若要给浓度请写成 {element}{valence}+={value_txt}at%。",
        )
    if mode == "count":
        value = int(round(value))
    if value < 0:
        raise DopingError("DOPANT_SYNTAX", "掺杂个数/浓度不能为负")
    if mode == "concentration" and value > 100:
        raise DopingError("DOPANT_SYNTAX", "浓度不能超过 100 at%")

    from pymatgen.core import Element

    try:
        el_obj = Element(element)
    except Exception as exc:
        raise DopingError("DOPANT_ELEMENT", f"未知元素符号: {element}") from exc
    if el_obj.symbol in host_elements:
        raise DopingError(
            "DOPANT_ELEMENT",
            f"{element} 是母体元素，不能作为替位掺杂剂（本插件只做 {host_element} 位取代）。",
        )
    return DopantSpec(
        element=el_obj.symbol,
        valence=valence,
        mode=mode,
        value=value,  # type: ignore[arg-type]
        raw=raw,
    )


def _round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def _resolve_counts(
    specs: list[DopantSpec], n_sites: int, host_label: str, messages: list[str]
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for spec in specs:
        if spec.element in counts:
            raise DopingError(
                "DOPANT_DUPLICATE",
                f"元素 {spec.element} 被指定了多次；每种掺杂元素只写一次。",
            )
        if spec.mode == "count":
            n = int(spec.value)
        else:
            exact = float(spec.value) / 100.0 * n_sites
            n = _round_half_up(exact)
            messages.append(
                f"{spec.element}: 浓度 {spec.value:g} at% x {n_sites} 个 {host_label} 位 -> "
                f"{exact:.3f} -> 取整 {n} 个（实际 {n / n_sites * 100:.4f} at%）"
            )
        if n < 0:
            raise DopingError("DOPANT_COUNT", "掺杂个数不能为负")
        counts[spec.element] = n
    total = sum(counts.values())
    if total > n_sites:
        raise DopingError(
            "TOO_MANY_DOPANTS",
            f"掺杂原子总数 {total} 超过超胞可替代位点总数 {n_sites}。请减小浓度/个数或扩大超胞。",
        )
    return counts


def _normalize_scheme(compensation: str | None, plugin) -> str:
    raw = (compensation if compensation is not None else plugin.default_compensation).strip()
    key = raw.lower()
    aliases = {
        "vacancy": "vacancy", "vac": "vacancy", "v": "vacancy", "v_sr": "vacancy",
        "li": "Li", "na": "Na", "k": "K", "none": "none", "no": "none",
    }
    scheme = aliases.get(key)
    if scheme is None:
        raise DopingError(
            "COMPENSATION",
            f"未知电荷补偿方案 {raw!r}；插件 {plugin.id} 支持 "
            + " / ".join(plugin.compensations),
        )
    allowed = {c.lower() for c in plugin.compensations}
    if scheme.lower() not in allowed:
        raise DopingError(
            "COMPENSATION",
            f"插件 {plugin.id} 不支持补偿方案 {scheme!r}；可选 "
            + " / ".join(plugin.compensations),
        )
    return scheme


def plan_occupancies(
    specs: list[DopantSpec],
    n_sr: int,
    compensation: str = "vacancy",
    geometry_only: bool = False,
    plugin=None,
) -> OccupancyPlan:
    """Resolve integer occupancies and enforce charge neutrality.

    Generic Kroeger-Vink model: a dopant on the host sublattice has effective
    charge ``z_dopant - z_host``.  ``vacancy`` compensation removes host-site
    vacancies (effective charge ``-z_host``); alkali compensation substitutes
    a monovalent ion (effective charge ``z_M - z_host``).  The plugin supplies
    ``z_host`` and the allowed compensation schemes.
    """
    if plugin is None:
        from .plugins import default_plugin

        plugin = default_plugin()
    z_host = int(plugin.host_valence)
    host_label = plugin.label

    if not specs:
        raise DopingError(
            "NO_DOPANT",
            "未指定任何掺杂剂。至少给一个 --dopant，例如 Eu3+=2。",
        )
    if n_sr <= 0:
        raise DopingError("NO_SR", f"结构中没有任何 {host_label} 位，无法进行 {host_label} 位掺杂。")

    scheme = _normalize_scheme(compensation, plugin)
    messages: list[str] = []
    counts = _resolve_counts(specs, n_sr, host_label, messages)

    total_q = sum(spec.effective_charge(z_host) * counts[spec.element] for spec in specs)
    vacancy = 0
    compensator: str | None = None
    m_count = 0

    if scheme == "vacancy":
        if total_q < 0:
            raise DopingError(
                "CHARGE_COMPENSATION",
                f"空位补偿方案只能补偿正有效电荷（掺杂剂价态高于母体 {host_label}{z_host}+）；"
                f"当前总有效电荷 {total_q} < 0，请改用其他补偿或 none/--geometry-only。",
            )
        guard = 0
        while total_q > 0 and total_q % z_host != 0:
            guard += 1
            if guard > 4 * max(1, len(specs)) + 8:
                raise DopingError("CHARGE_COMPENSATION", "无法通过价态调整实现整数空位补偿。")
            candidates = [s for s in specs if s.effective_charge(z_host) > 0]
            if not candidates:
                raise DopingError(
                    "CHARGE_COMPENSATION", f"无法用 {host_label} 空位补偿该组合（无正电荷掺杂剂）。"
                )
            donor = max(candidates, key=lambda s: s.effective_charge(z_host))
            old = counts[donor.element]
            counts[donor.element] += 1
            total_q += donor.effective_charge(z_host)
            if counts[donor.element] > n_sr:
                raise DopingError("TOO_MANY_DOPANTS", "空位补偿调整后掺杂数超过可替代位点数。")
            if old != counts[donor.element]:
                messages.append(
                    f"电荷中性要求 {z_host} 个 +1 有效电荷 : 1 个 V_{host_label}，"
                    f"{donor.element} 个数调整 {old} -> {counts[donor.element]}"
                    "（实际浓度略增），以便空位个数为整数。"
                )
        vacancy = total_q // z_host if z_host else 0
    elif scheme == "none":
        vacancy = 0
        compensator = None
        if total_q != 0:
            msg = (
                f"未做电荷补偿：净有效电荷 = {total_q:+d} != 0。"
                "结构仅为几何模型（NOT NEUTRAL / geometry-only）。"
            )
            messages.append(msg)
            if not geometry_only:
                raise DopingError(
                    "CHARGE_NONNEUTRAL",
                    msg + " 如确需输出该非中性模型，请加 --geometry-only，"
                    "或在 CSV/report 中将其视为纯几何构型。",
                )
    else:  # Li / Na / K or any plugin-defined monovalent compensator
        compensator = scheme
        if scheme in counts:
            raise DopingError(
                "DOPANT_DUPLICATE",
                f"补偿元素 {scheme} 不能同时作为独立掺杂剂输入；"
                f"请用 --compensation {scheme} 自动生成。",
            )
        if scheme not in plugin.valences:
            raise DopingError("COMPENSATION", f"插件 {plugin.id} 缺少补偿元素 {scheme} 的价态")
        q_comp = int(plugin.valences[scheme]) - z_host  # expected negative
        if q_comp >= 0:
            raise DopingError(
                "COMPENSATION",
                f"补偿元素 {scheme} 在 {host_label}{z_host}+ 位上的有效电荷为 {q_comp}，无法补偿正电荷。",
            )
        if total_q < 0:
            raise DopingError(
                "CHARGE_COMPENSATION",
                f"{scheme} 共掺只能补偿正有效电荷；当前总有效电荷 {total_q} < 0。",
            )
        if total_q % (-q_comp) != 0:
            raise DopingError(
                "CHARGE_COMPENSATION",
                f"总有效电荷 {total_q} 不能被 {scheme} 的有效电荷 {q_comp} 整除，"
                "无法用整数个补偿原子实现中性。",
            )
        m_count = total_q // (-q_comp)
        vacancy = 0
        messages.append(
            f"采用 {scheme} 电荷补偿：{scheme}_{host_label} 有效电荷 {q_comp:+d}，"
            f"{scheme} 个数 = {m_count}。"
        )

    net = total_q - z_host * vacancy - m_count * (z_host - int(plugin.valences.get(compensator, z_host)))
    if compensator is None:
        net = total_q - z_host * vacancy
    if net != 0 and not geometry_only:
        raise DopingError(
            "CHARGE_NONNEUTRAL",
            f"内部电荷校验失败：净有效电荷 = {net}（应为 0）。"
            "这是程序错误或补偿方案不自洽，请报告输入参数。",
        )

    targets = {
        s.element: (float(s.value) if s.mode == "concentration" else None) for s in specs
    }
    return OccupancyPlan(
        dopants=list(specs),
        counts=counts,
        vacancies=vacancy,
        compensator=compensator,
        compensator_count=m_count,
        net_charge=net,
        n_sr=n_sr,
        messages=messages,
        targets_atpct=targets,
        host_element=plugin.element,
        host_valence=z_host,
        compensator_valence=(int(plugin.valences.get(compensator)) if compensator else None),
    )
