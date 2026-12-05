"""Host validation and substitution-site (Wyckoff / local geometry) classification.

This module is material-agnostic: every host-specific rule comes from a
:class:`dopenum.plugins.CellPlugin`.  The legacy convenience wrappers
(``plugin=None``) load the ``sr3sio5`` plugin, so older callers keep working.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np

from .geometry import pbc_distances


class HostError(ValueError):
    """Raised for an input structure that cannot be used as the host."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class HostInfo:
    host: str
    counts: dict[str, int]
    ratio: dict[str, int]
    n_formula_units: int
    n_sr: int                       # legacy name: number of substitutable sites
    formula: str
    extra_elements: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    sub_element: str = "Sr"
    n_sub: int = 0

    def __post_init__(self) -> None:
        if not self.n_sub:
            self.n_sub = int(self.n_sr)


@dataclass
class SrClass:
    """One symmetry/geometry class of substitutable sites (legacy name kept)."""

    class_id: int
    wyckoff: str
    multiplicity: int
    indices: list[int]
    cn: int
    mean_bond: float
    min_bond: float
    max_bond: float


SiteClass = SrClass

# Legacy lists, only used to enrich the EXTRA_ELEMENTS hint.
BASE_ELEMENTS = {"Sr", "Si", "O"}
KNOWN_DOPANT_ELEMENTS = {
    "Eu", "Ba", "Li", "Na", "K", "Ca", "Mg", "Y", "La", "Ce", "Pr", "Nd",
    "Sm", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu", "Bi", "Sb", "Pb",
    "Al", "Ga", "In", "Zn", "Mn", "Fe", "Cu", "Ag", "Ti", "Zr", "Hf", "V",
    "Nb", "Ta", "Cr", "Mo", "W", "B", "N", "F", "Cl", "Br", "I",
}


def _gcd_ratio(counts: dict[str, int]) -> dict[str, int]:
    from .model import reduced_ratio

    return reduced_ratio(counts)


def analyze_host(
    crystal,
    allow_sr2sio4: bool = False,
    allow_extra: bool = False,
    plugin=None,
    allow_flags: dict[str, bool] | None = None,
) -> HostInfo:
    """Validate a host structure against a concrete-cell plugin.

    * composition ratio equal to the plugin host ratio -> accepted;
    * ratio listed in the plugin's ``[[host.reject]]`` -> plugin-specific error;
    * anything else -> ``STOICHIOMETRY`` with expected/actual ratios.
    """
    if plugin is None:
        from .plugins import default_plugin

        plugin = default_plugin()
    from .model import formula_string

    allow_flags = dict(allow_flags or {})
    allow_flags.setdefault("allow_sr2sio4", bool(allow_sr2sio4))

    counts = dict(crystal.counts())
    extra = sorted(set(counts) - plugin.host_elements)
    if extra:
        if allow_extra:
            note = "extra elements ignored by --allow-extra: " + ", ".join(extra)
            counts = {k: v for k, v in counts.items() if k in plugin.host_elements}
            notes = [note]
        else:
            hint = (
                "检测到额外元素: " + ", ".join(extra) + "。"
                "输入必须是【未掺杂】的母体结构；不要把上一次生成的输出结构再当输入。"
            )
            if any(e in KNOWN_DOPANT_ELEMENTS for e in extra):
                hint += " 若确实需要预处理，可加 --allow-extra 显式忽略这些元素（不推荐）。"
            raise HostError("EXTRA_ELEMENTS", hint)
    else:
        notes = []

    ratio = _gcd_ratio(counts)
    if ratio == plugin.ratio:
        n_sub = int(counts.get(plugin.element, 0))
        n_fu = n_sub // plugin.coefficient if plugin.coefficient else 0
        return HostInfo(
            host=plugin.name,
            counts=counts,
            ratio=ratio,
            n_formula_units=n_fu,
            n_sr=n_sub,
            formula=formula_string(counts),
            extra_elements=[],
            notes=notes,
            sub_element=plugin.element,
            n_sub=n_sub,
        )

    for reject in plugin.rejects:
        target = {str(k): int(v) for k, v in dict(reject.get("ratio") or {}).items()}
        if ratio == target:
            flag = reject.get("allow_flag")
            allowed = bool(allow_flags.get(str(flag))) if flag else False
            if allowed:
                n_sub = int(counts.get(plugin.element, 0))
                return HostInfo(
                    host=str(reject.get("allowed_name", plugin.name)),
                    counts=counts,
                    ratio=ratio,
                    n_formula_units=n_sub // max(1, int(target.get(plugin.element, 1))),
                    n_sr=n_sub,
                    formula=formula_string(counts),
                    extra_elements=[],
                    notes=notes + [f"{reject.get('code', 'HOST_DISABLED')} explicitly allowed by flag {flag}"],
                    sub_element=plugin.element,
                    n_sub=n_sub,
                )
            raise HostError(
                str(reject.get("code", "HOST_DISABLED")),
                str(reject.get("message", "该基体默认停用。")),
            )

    expected = " ".join(f"{el}{n}" for el, n in sorted(plugin.ratio.items()))
    actual = " ".join(f"{el}{n}" for el, n in sorted(ratio.items()))
    raise HostError(
        "STOICHIOMETRY",
        "基体计量比不符："
        f"约化后为 {actual}，但插件 {plugin.id} 期望 {expected}"
        f"（完整计数 {formula_string(counts)}）。请检查：1) 输入是否为未掺杂原始晶胞；"
        "2) ICSD .xsd 是否只存了不对称单元而未展开；3) 是否误用了别的结构文件。",
    )


def symprec_cell(crystal, symprec: float):
    """Return the spglib cell tuple for a :class:`~dopenum.model.Crystal`."""
    from pymatgen.core import Element

    numbers = [Element(el).Z for el in crystal.elements]
    return (
        np.asarray(crystal.lattice, dtype=float),
        np.asarray(crystal.frac, dtype=float),
        numbers,
    )


def spglib_dataset(crystal, symprec: float):
    import spglib

    return spglib.get_symmetry_dataset(symprec_cell(crystal, symprec), symprec=symprec)


def coordination_table(
    crystal,
    cutoff: float = 3.05,
    symprec: float = 1e-3,
    element: str = "Sr",
    label: str | None = None,
):
    """Host-O coordination numbers / bond statistics and symmetry site classes.

    Parameters are material-agnostic: ``element`` is the substitutable
    sublattice species supplied by the cell plugin.

    Returns
    -------
    classes : list[SrClass]
    site_class : ndarray, class index for each substitutable site (crystal order)
    info : dict with symmetry/geometry cross-check information
    """
    label = label or element
    sub_idx = crystal.indices_of(element)
    o_idx = crystal.indices_of("O")
    sub_frac = crystal.frac[sub_idx]
    o_frac = crystal.frac[o_idx]
    lattice = crystal.lattice

    dist = pbc_distances(sub_frac, o_frac, lattice) if len(o_idx) else np.zeros((len(sub_idx), 0))
    site_stats = []
    for row, i in enumerate(sub_idx):
        d = np.sort(dist[row][dist[row] <= cutoff]) if dist.shape[1] else np.array([])
        cn = int(len(d))
        site_stats.append(
            {
                "index": int(i),
                "cn": cn,
                "mean": float(d.mean()) if cn else float("nan"),
                "min": float(d.min()) if cn else float("nan"),
                "max": float(d.max()) if cn else float("nan"),
                "distances": [float(x) for x in d],
            }
        )

    dataset = spglib_dataset(crystal, symprec)
    eq = np.asarray(dataset.equivalent_atoms)
    groups: dict[int, list[int]] = defaultdict(list)
    for pos, atom_index in enumerate(sub_idx):
        groups[int(eq[atom_index])].append(pos)

    classes: list[SrClass] = []
    site_class = np.zeros(len(sub_idx), dtype=int)
    order = sorted(groups, key=lambda rep: (-len(groups[rep]), min(groups[rep])))
    for cid, rep in enumerate(order):
        members = sorted(groups[rep])
        stats = [site_stats[p] for p in members]
        cns = [s["cn"] for s in stats]
        cn_mode = Counter(cns).most_common(1)[0][0]
        means = [s["mean"] for s in stats if not np.isnan(s["mean"])]
        mins = [s["min"] for s in stats if not np.isnan(s["min"])]
        maxs = [s["max"] for s in stats if not np.isnan(s["max"])]
        wyckoff = str(dataset.wyckoffs[sub_idx[members[0]]])
        classes.append(
            SrClass(
                class_id=cid,
                wyckoff=wyckoff,
                multiplicity=len(members),
                indices=[int(sub_idx[p]) for p in members],
                cn=int(cn_mode),
                mean_bond=float(np.mean(means)) if means else float("nan"),
                min_bond=float(np.min(mins)) if mins else float("nan"),
                max_bond=float(np.max(maxs)) if maxs else float("nan"),
            )
        )
        for p in members:
            site_class[p] = cid

    geo_keys = {}
    for cid, cls in enumerate(classes):
        geo_keys[cid] = (cls.cn, round(cls.mean_bond, 2), round(cls.min_bond, 2))
    n_geo_classes = len(set(geo_keys.values()))

    info = {
        "spglib_number": int(dataset.number),
        "spglib_symbol": str(dataset.international),
        "wyckoffs": [c.wyckoff for c in classes],
        "n_geo_classes": n_geo_classes,
        "site_class": site_class,
        "sub_indices": [int(i) for i in sub_idx],
        "sr_indices": [int(i) for i in sub_idx],  # legacy alias
        "site_stats": site_stats,
        "cell_formula": dict(crystal.counts()),
        "element": element,
        "label": label,
    }
    return classes, site_class, info
