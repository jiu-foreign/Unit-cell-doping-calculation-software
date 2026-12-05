"""Automatic supercell selection for concentration-driven doping runs.

Two different workflows are supported by the engine:

1. **manual**: the user fixes the supercell ``NA NB NC`` (and usually the
   number of dopant atoms).  This is the original, fully explicit workflow.
2. **concentration-driven / auto**: the user only gives dopant element(s) and
   target concentration(s) in at% (relative to the substitutable sublattice).
   The kernel searches integer diagonal supercells, converts each target
   concentration to integer atom counts, checks the charge-compensation plan,
   and picks the *smallest* supercell whose achievable concentration is within
   the requested tolerance (default 0.05 at%).  The actual error is always
   reported; if no candidate satisfies the tolerance the run fails instead of
   silently delivering a wrong composition.

This module is material-agnostic: the substitutable sublattice and valences
come from the cell plugin.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .charge import DopingError, plan_occupancies


class AutoCellError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class CellCandidate:
    """One evaluated supercell candidate."""

    na: int
    nb: int
    nc: int
    n_sub_sites: int
    counts: dict[str, int]
    vacancies: int
    compensator: str | None
    compensator_count: int
    net_charge: int
    target_atpct: dict[str, float]
    actual_atpct: dict[str, float]
    max_error_atpct: float
    messages: list[str] = field(default_factory=list)

    @property
    def cells(self) -> int:
        return self.na * self.nb * self.nc

    @property
    def anisotropy(self) -> float:
        return max(self.na, self.nb, self.nc) / max(1, min(self.na, self.nb, self.nc))

    def as_dict(self) -> dict:
        return {
            "supercell": [self.na, self.nb, self.nc],
            "unit_cells": self.cells,
            "n_sub_sites": self.n_sub_sites,
            "counts": dict(self.counts),
            "vacancies": self.vacancies,
            "compensator": self.compensator,
            "compensator_count": self.compensator_count,
            "net_charge": self.net_charge,
            "target_atpct": {k: round(v, 6) for k, v in self.target_atpct.items()},
            "actual_atpct": {k: round(v, 6) for k, v in self.actual_atpct.items()},
            "max_error_atpct": round(self.max_error_atpct, 6),
        }


@dataclass
class AutoCellResult:
    chosen: CellCandidate
    candidates: list[CellCandidate]
    target_atpct: dict[str, float]
    tolerance_atpct: float
    max_unit_cells: int
    max_sub_sites: int
    max_multiplier: int
    rejected: int

    def as_dict(self) -> dict:
        return {
            "mode": "auto",
            "target_atpct": {k: round(v, 6) for k, v in self.target_atpct.items()},
            "tolerance_atpct": self.tolerance_atpct,
            "search": {
                "max_unit_cells": self.max_unit_cells,
                "max_sub_sites": self.max_sub_sites,
                "max_multiplier": self.max_multiplier,
            },
            "chosen": self.chosen.as_dict(),
            "candidates": [c.as_dict() for c in self.candidates],
            "rejected_infeasible": self.rejected,
            "selection_rule": (
                "在满足 |实际浓度 − 目标浓度| ≤ tolerance 的候选中，取单胞数最少者；"
                "再按浓度误差、各向异性、字典序排序。浓度容差内不追求更大超胞。"
            ),
        }


def _factor_triples(max_cells: int, max_multiplier: int) -> list[tuple[int, int, int]]:
    """All ordered (na, nb, nc) with product <= max_cells and factors <= max_multiplier."""
    triples: set[tuple[int, int, int]] = set()
    for cells in range(1, max_cells + 1):
        for na in range(1, min(cells, max_multiplier) + 1):
            if cells % na:
                continue
            rest = cells // na
            for nb in range(1, min(rest, max_multiplier) + 1):
                if rest % nb:
                    continue
                nc = rest // nb
                if 1 <= nc <= max_multiplier:
                    triples.add((na, nb, nc))
    return sorted(triples, key=lambda t: (t[0] * t[1] * t[2], max(t) / min(t), t))


def _round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def choose_supercell(
    *,
    plugin,
    n_sub_parent: int,
    specs,
    compensation: str | None,
    geometry_only: bool,
    tolerance_atpct: float = 0.05,
    max_unit_cells: int = 20,
    max_sub_sites: int = 600,
    max_multiplier: int = 6,
) -> AutoCellResult:
    """Search integer diagonal supercells for the requested concentrations.

    Only concentration-mode dopants (``at%``) define targets; count-mode
    dopants are kept fixed.  Charge compensation is re-planned for every
    candidate, so the reported ``actual_atpct`` already includes any
    neutralization adjustment (e.g. promotion to an even Eu count for
    ``2 Eu3+ : 1 V``).
    """
    concentration = [s for s in specs if s.mode == "concentration"]
    if not concentration:
        raise AutoCellError(
            "AUTOCELL_NO_CONCENTRATION",
            "自动扩胞模式需要至少一个 at% 浓度输入（例如 Eu3+=6.25at%）。"
            "若要用固定个数，请同时给出 --supercell NA NB NC。",
        )
    if tolerance_atpct < 0:
        raise AutoCellError("AUTOCELL_TOLERANCE", "浓度容差不能为负。")
    if max_unit_cells < 1 or max_sub_sites < 1:
        raise AutoCellError("AUTOCELL_BOUNDS", "自动扩胞的搜索范围必须为正整数。")

    target = {s.element: float(s.value) for s in concentration}
    evaluated: list[CellCandidate] = []
    rejected = 0
    for na, nb, nc in _factor_triples(max_unit_cells, max_multiplier):
        n_sub = n_sub_parent * na * nb * nc
        if n_sub > max_sub_sites:
            continue
        try:
            plan = plan_occupancies(
                specs,
                n_sub,
                compensation=compensation,
                geometry_only=geometry_only,
                plugin=plugin,
            )
        except DopingError:
            rejected += 1
            continue
        actual = {el: plan.counts.get(el, 0) / n_sub * 100.0 for el in target}
        error = max(abs(actual[el] - target[el]) for el in target)
        candidate = CellCandidate(
            na=na,
            nb=nb,
            nc=nc,
            n_sub_sites=n_sub,
            counts=dict(plan.counts),
            vacancies=plan.vacancies,
            compensator=plan.compensator,
            compensator_count=plan.compensator_count,
            net_charge=plan.net_charge,
            target_atpct=dict(target),
            actual_atpct=actual,
            max_error_atpct=error,
            messages=list(plan.messages),
        )
        evaluated.append(candidate)

    if not evaluated:
        raise AutoCellError(
            "AUTOCELL_NO_CANDIDATE",
            f"在 {max_unit_cells} 个单胞 / {max_sub_sites} 个可替代位点范围内，"
            "没有任何超胞能同时满足该浓度与电荷补偿方案。请放宽搜索范围、"
            "降低浓度、更换补偿方案，或显式指定 --supercell。",
        )

    feasible = [c for c in evaluated if c.max_error_atpct <= tolerance_atpct + 1e-12]
    if not feasible:
        best = min(evaluated, key=lambda c: (c.max_error_atpct, c.cells, c.anisotropy, c.na, c.nb, c.nc))
        detail = "，".join(
            f"{el}: 目标 {target[el]:g} at% / 最佳可达 {best.actual_atpct[el]:.4f} at%"
            for el in target
        )
        raise AutoCellError(
            "AUTOCELL_TOLERANCE",
            f"没有超胞能在容差 {tolerance_atpct:g} at% 内实现目标浓度（{detail}；"
            f"最佳为 {best.cells} 个单胞 {best.na}x{best.nb}x{best.nc}，"
            f"误差 {best.max_error_atpct:.4f} at%）。可增大 --concentration-tolerance、"
            "增大 --auto-max-cells/--auto-max-sites，或显式指定 --supercell。",
        )

    chosen = min(
        feasible,
        key=lambda c: (c.cells, round(c.max_error_atpct, 10), c.anisotropy, c.na, c.nb, c.nc),
    )
    # Keep a compact, informative table: chosen first, then the closest
    # alternatives by (error, cells) so the report can justify the choice.
    alternatives = sorted(
        (c for c in feasible if c is not chosen),
        key=lambda c: (c.max_error_atpct, c.cells, c.anisotropy, c.na, c.nb, c.nc),
    )[:12]
    return AutoCellResult(
        chosen=chosen,
        candidates=[chosen, *alternatives],
        target_atpct=target,
        tolerance_atpct=tolerance_atpct,
        max_unit_cells=max_unit_cells,
        max_sub_sites=max_sub_sites,
        max_multiplier=max_multiplier,
        rejected=rejected,
    )
