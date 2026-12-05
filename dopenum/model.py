"""Crystal data model, file readers and supercell construction."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from itertools import product

import numpy as np

from .xsd_io import XsdData, read_xsd


@dataclass
class Crystal:
    lattice: np.ndarray                 # (3, 3) rows = a, b, c
    elements: list[str]
    frac: np.ndarray                    # (N, 3)
    source: str = ""
    spacegroup_name: str | None = None
    it_number: int | None = None
    expanded_from_asymmetric: bool = False
    n_asymmetric_atoms: int = 0
    n_operators: int = 0
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.lattice = np.asarray(self.lattice, dtype=float)
        self.frac = np.asarray(self.frac, dtype=float)
        self.elements = [str(e) for e in self.elements]
        if self.frac.ndim != 2 or self.frac.shape[1] != 3:
            raise ValueError("frac must be an (N, 3) array")

    # -- basic chemistry ---------------------------------------------------
    @property
    def n_atoms(self) -> int:
        return len(self.elements)

    def counts(self) -> Counter:
        return Counter(self.elements)

    def symbols(self) -> list[str]:
        return sorted(self.counts())

    def indices_of(self, element: str) -> list[int]:
        return [i for i, e in enumerate(self.elements) if e == element]

    def frac_of(self, element: str) -> np.ndarray:
        idx = self.indices_of(element)
        return self.frac[idx]

    def volume(self) -> float:
        return float(abs(np.linalg.det(self.lattice)))

    def formula_dict(self) -> dict[str, int]:
        return dict(self.counts())


def read_structure(path) -> Crystal:
    """Read a crystal from ``.xsd`` or ``.cif``."""
    path = str(path)
    low = path.lower()
    if low.endswith(".xsd"):
        data: XsdData = read_xsd(path)
        return Crystal(
            lattice=data.lattice,
            elements=data.elements,
            frac=data.frac,
            source=path,
            spacegroup_name=data.spacegroup_name,
            it_number=data.it_number,
            expanded_from_asymmetric=data.expanded_from_asymmetric,
            n_asymmetric_atoms=data.n_asymmetric_atoms,
            n_operators=data.n_operators,
            warnings=list(data.warnings),
        )
    if low.endswith(".cif"):
        from pymatgen.core import Structure
        from pymatgen.io.cif import CifParser

        try:
            structures = CifParser(path).parse_structures(primitive=False)
        except Exception as exc:  # pymatgen raises several exception types
            raise ValueError(f"failed to parse CIF {path}: {exc}") from exc
        if not structures:
            raise ValueError(f"no structure found in CIF {path}")
        st = structures[0]
        return Crystal(
            lattice=np.array(st.lattice.matrix, dtype=float),
            elements=[site.specie.symbol for site in st],
            frac=np.array(st.frac_coords, dtype=float),
            source=path,
            spacegroup_name=st.get_space_group_info()[0] if st else None,
            it_number=int(st.get_space_group_info()[1]) if st else None,
        )
    raise ValueError(f"unsupported structure file type: {path} (expected .xsd or .cif)")


def build_supercell(
    crystal: Crystal, na: int, nb: int, nc: int
) -> tuple[Crystal, np.ndarray]:
    """Build a diagonal (na, nb, nc) supercell.

    Returns the supercell and, for every supercell atom, the index of the
    parent-cell atom it originates from.
    """
    if min(na, nb, nc) < 1:
        raise ValueError("supercell multipliers must be positive integers")
    na, nb, nc = int(na), int(nb), int(nc)
    lattice = np.diag([na, nb, nc]).astype(float) @ crystal.lattice
    scale = np.array([na, nb, nc], dtype=float)

    elements: list[str] = []
    fracs: list[np.ndarray] = []
    parent: list[int] = []
    for i, (el, f) in enumerate(zip(crystal.elements, crystal.frac)):
        for tx, ty, tz in product(range(na), range(nb), range(nc)):
            elements.append(el)
            fracs.append((f + np.array([tx, ty, tz], dtype=float)) / scale)
            parent.append(i)
    return (
        Crystal(
            lattice=lattice,
            elements=elements,
            frac=np.array(fracs, dtype=float),
            source=crystal.source,
            spacegroup_name=crystal.spacegroup_name,
            it_number=crystal.it_number,
        ),
        np.array(parent, dtype=int),
    )


def composition_gcd(counts: dict[str, int]) -> int:
    vals = [int(v) for v in counts.values() if v > 0]
    if not vals:
        return 1
    g = vals[0]
    for v in vals[1:]:
        g = math.gcd(g, v)
    return g


def reduced_ratio(counts: dict[str, int]) -> dict[str, int]:
    g = composition_gcd(counts)
    return {k: int(v // g) for k, v in counts.items() if v > 0}


def formula_string(counts: dict[str, int]) -> str:
    """Plain ASCII formula, elements sorted by electronegativity-ish order."""
    order = ["Sr", "Ba", "Eu", "Li", "Na", "K", "Si", "O"]
    keys = sorted(
        counts,
        key=lambda k: (order.index(k) if k in order else 50, k),
    )
    parts = []
    for k in keys:
        v = counts[k]
        if v == 0:
            continue
        parts.append(k if v == 1 else f"{k}{v}")
    return "".join(parts)
