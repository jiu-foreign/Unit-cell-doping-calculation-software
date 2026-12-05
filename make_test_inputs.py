#!/usr/bin/env python
"""Generate the self-contained test fixtures used by ``run_selfcheck.py``.

Everything written by this script comes from the crystallographic constants
embedded below.  No data is copied from this machine, no Materials Studio
file is required and no network access happens.

Crystallographic source of the constants
----------------------------------------
* Host: Sr3SiO5, tetragonal P4/ncc (#130), a = b = 7.127 A, c = 10.838 A.
  The published cell (6.934 / 10.72 A) is scaled by ~1.0278; the fractional
  coordinates below are used unchanged with the 7.127 / 10.838 A lattice.
* Asymmetric unit (published values):
      Sr1 (0.181, 0.181, 0.25)
      Sr2 (0.000, 0.500, 0.000)
      Si1 (0.000, 0.000, 0.000)
      O1  (0.169,-0.092, 0.088)
      O2  (0.000, 0.500, 0.250)
* 16 affine operators of P4/ncc (#130), 3x4 row-major
  ``[r11 r12 r13 t1  r21 r22 r23 t2  r31 r32 r33 t3]``.
  The asymmetric unit above is written in the same (standard,
  International-Tables) origin/setting as these operators: expanding it
  gives the expected multiplicities Sr 8+4, Si 4, O 16+4 = 36 atoms in the
  cell (Sr12Si4O20).

Fixtures produced
-----------------
examples/input_synthetic/Sr3SiO5_synthetic.xsd  full P1 cell, 36 atoms
examples/input_asym/Sr3SiO5_asym.xsd            asymmetric unit (5 atoms) +
                                                declared P4/NCC #130 + 16 ops
examples/input_bad_extra/Sr3SiO5_bad_extra.xsd  36 atoms, one Sr -> Eu
examples/input_bad_ratio/Sr2SiO4_bad_ratio.xsd  Sr8Si4O16, 28 atoms
                                                (4 Sr + 4 O deleted from the
                                                Sr3SiO5 cell -> 2:1:4 ratio)
examples/input_bad_stoich/Sr3SiO5_bad_stoich.xsd Sr7Si4O20, 31 atoms

All files are ASCII, LF-only, with explicit lattice vectors (and an explicit
P1 "Operators" entry for the P1 fixtures).

Run with::

    python make_test_inputs.py

Exit code 0 means all fixtures were written *and* re-read/validated.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import numpy as np

# ---------------------------------------------------------------------------
# embedded crystallographic constants
# ---------------------------------------------------------------------------
LATTICE_A = 7.127
LATTICE_C = 10.838
LATTICE = np.array(
    [[LATTICE_A, 0.0, 0.0], [0.0, LATTICE_A, 0.0], [0.0, 0.0, LATTICE_C]],
    dtype=float,
)

# General positions of P4/ncc (#130), 3x4 row-major affine matrices.
OPS: list[tuple[tuple[int, ...], tuple[float, float, float]]] = [
    ((1, 0, 0, 0, 1, 0, 0, 0, -1), (0.5, 0.5, 0.0)),
    ((0, -1, 0, 1, 0, 0, 0, 0, -1), (0.0, 0.0, 0.0)),
    ((-1, 0, 0, 0, 1, 0, 0, 0, 1), (0.0, 0.0, -0.5)),
    ((0, 1, 0, -1, 0, 0, 0, 0, 1), (0.5, 0.5, 0.0)),
    ((1, 0, 0, 0, -1, 0, 0, 0, -1), (0.5, 0.5, 0.5)),
    ((0, -1, 0, 1, 0, 0, 0, 0, 1), (0.5, 0.5, 0.0)),
    ((-1, 0, 0, 0, -1, 0, 0, 0, 1), (0.0, 0.0, 0.0)),
    ((1, 0, 0, 0, 1, 0, 0, 0, 1), (0.0, 0.0, 0.0)),
    ((0, 1, 0, 1, 0, 0, 0, 0, -1), (0.0, 0.0, 0.5)),
    ((-1, 0, 0, 0, 1, 0, 0, 0, -1), (0.5, 0.5, 0.5)),
    ((0, -1, 0, -1, 0, 0, 0, 0, -1), (0.0, 0.0, 0.5)),
    ((-1, 0, 0, 0, -1, 0, 0, 0, -1), (0.5, 0.5, 0.0)),
    ((0, 1, 0, -1, 0, 0, 0, 0, -1), (0.0, 0.0, 0.0)),
    ((0, -1, 0, -1, 0, 0, 0, 0, 1), (0.5, 0.5, -0.5)),
    ((1, 0, 0, 0, -1, 0, 0, 0, 1), (0.0, 0.0, -0.5)),
    ((0, 1, 0, 1, 0, 0, 0, 0, 1), (0.5, 0.5, -0.5)),
]

# Asymmetric unit: (element, fractional coordinates)
ASYM_UNIT: list[tuple[str, tuple[float, float, float]]] = [
    ("Sr", (0.181, 0.181, 0.25)),
    ("Sr", (0.0, 0.5, 0.0)),
    ("Si", (0.0, 0.0, 0.0)),
    ("O", (0.169, -0.092, 0.088)),
    ("O", (0.0, 0.5, 0.25)),
]

# Expected expansion multiplicities (Wyckoff positions) and cell content.
EXPECTED_ORBIT_SIZES = [8, 4, 4, 16, 4]
EXPECTED_SYNTHETIC_COUNTS = {"Sr": 12, "Si": 4, "O": 20}
EXPECTED_SYNTHETIC_ATOMS = 36

# Formula element ordering used only for human-readable validation output.
_FORMULA_ORDER = ["Sr", "Ba", "Eu", "Li", "Na", "K", "Si", "O"]


# ---------------------------------------------------------------------------
# expansion helpers
# ---------------------------------------------------------------------------
def _min_image_distance(frac_a: np.ndarray, frac_b: np.ndarray) -> float:
    d = np.asarray(frac_a) - np.asarray(frac_b)
    d = d - np.round(d)
    return float(np.linalg.norm(d @ LATTICE))


def _as_rot(flat: tuple[int, ...]) -> np.ndarray:
    return np.array(flat, dtype=float).reshape(3, 3)


def expand_asymmetric_unit() -> tuple[list[str], np.ndarray]:
    """Expand the embedded asymmetric unit with the embedded 16 operators.

    Duplicate positions (minimum image distance < 1e-4 A) are removed.  The
    returned atom order follows the asymmetric-unit order and, within one
    asymmetric atom, the operator order.
    """
    elements: list[str] = []
    fracs: list[np.ndarray] = []
    for element, xyz in ASYM_UNIT:
        site = np.asarray(xyz, dtype=float)
        orbit: list[np.ndarray] = []
        for flat, trans in OPS:
            image = (_as_rot(flat) @ site + np.asarray(trans, dtype=float)) % 1.0
            if all(_min_image_distance(image, other) > 1e-4 for other in orbit):
                orbit.append(image)
        elements.extend([element] * len(orbit))
        fracs.extend(orbit)
    return elements, np.asarray(fracs, dtype=float)


def formula_of(counts: Counter | dict[str, int]) -> str:
    parts: list[str] = []
    for element in _FORMULA_ORDER:
        n = int(counts.get(element, 0))
        if n <= 0:
            continue
        parts.append(element if n == 1 else f"{element}{n}")
    return "".join(parts)


# ---------------------------------------------------------------------------
# fixture writers
# ---------------------------------------------------------------------------
def _write_p1(path: Path, elements: list[str], frac: np.ndarray, name: str) -> None:
    from dopenum.xsd_io import write_xsd_p1

    path.parent.mkdir(parents=True, exist_ok=True)
    write_xsd_p1(path, LATTICE, elements, frac, name=name)


def _write_asym(path: Path) -> None:
    from dopenum.xsd_io import write_xsd_asymmetric

    ops = [(_as_rot(flat), np.asarray(trans, dtype=float)) for flat, trans in OPS]
    path.parent.mkdir(parents=True, exist_ok=True)
    write_xsd_asymmetric(
        path,
        LATTICE,
        [el for el, _ in ASYM_UNIT],
        np.asarray([xyz for _, xyz in ASYM_UNIT], dtype=float),
        spacegroup_name="P4/NCC",
        it_number=130,
        operators=ops,
        name="Sr3SiO5_asym",
    )


def _drop_atoms(
    elements: list[str], frac: np.ndarray, n_remove_by_element: dict[str, int]
):
    """Delete the first N atoms of each given element (keeps the rest)."""
    remaining = dict(n_remove_by_element)
    drop: set[int] = set()
    for i, element in enumerate(elements):
        if remaining.get(element, 0) > 0:
            drop.add(i)
            remaining[element] -= 1
    leftover = {el: n for el, n in remaining.items() if n > 0}
    if leftover:
        raise RuntimeError(f"not enough atoms to delete: {leftover}")
    return (
        [el for i, el in enumerate(elements) if i not in drop],
        np.array([f for i, f in enumerate(frac) if i not in drop], dtype=float),
    )


def build_all_fixtures() -> dict[str, dict]:
    """Write every fixture and return the expected metadata per fixture."""
    examples = Path(__file__).resolve().parent / "examples"
    elements, frac = expand_asymmetric_unit()
    counts = Counter(elements)

    # 0) sanity check the embedded expansion before writing anything
    if len(elements) != EXPECTED_SYNTHETIC_ATOMS or dict(counts) != EXPECTED_SYNTHETIC_COUNTS:
        raise RuntimeError(
            "embedded asymmetric unit / operator expansion is inconsistent: "
            f"got {len(elements)} atoms {dict(counts)}"
        )

    fixtures: dict[str, dict] = {}

    synthetic = examples / "input_synthetic" / "Sr3SiO5_synthetic.xsd"
    _write_p1(synthetic, elements, frac, "Sr3SiO5_synthetic")
    fixtures["synthetic"] = {
        "path": synthetic,
        "n_atoms": 36,
        "counts": {"Sr": 12, "Si": 4, "O": 20},
        "formula": "Sr12Si4O20",
        "expect_expanded": False,
        "n_asymmetric_in_file": 36,
        "n_ops_in_file": 1,
    }

    asym = examples / "input_asym" / "Sr3SiO5_asym.xsd"
    _write_asym(asym)
    fixtures["asym"] = {
        "path": asym,
        "n_atoms": 36,                       # after in-reader expansion
        "counts": {"Sr": 12, "Si": 4, "O": 20},
        "formula": "Sr12Si4O20",
        "expect_expanded": True,
        "n_asymmetric_in_file": 5,
        "n_ops_in_file": 16,
    }

    bad_extra_elements = list(elements)
    bad_extra_frac = np.array(frac, dtype=float)
    first_sr = bad_extra_elements.index("Sr")
    bad_extra_elements[first_sr] = "Eu"
    bad_extra = examples / "input_bad_extra" / "Sr3SiO5_bad_extra.xsd"
    _write_p1(bad_extra, bad_extra_elements, bad_extra_frac, "Sr3SiO5_bad_extra")
    fixtures["bad_extra"] = {
        "path": bad_extra,
        "n_atoms": 36,
        "counts": {"Sr": 11, "Eu": 1, "Si": 4, "O": 20},
        "formula": "Sr11EuSi4O20",
        "expect_expanded": False,
        "n_asymmetric_in_file": 36,
        "n_ops_in_file": 1,
    }

    # Sr2SiO4 (2:1:4) is obtained by deleting 4 Sr *and* 4 O from Sr12Si4O20:
    # 12-4=8 Sr, 4 Si, 20-4=16 O -> gcd-reduced 2:1:4 (28 atoms).
    ratio_elements, ratio_frac = _drop_atoms(elements, frac, {"Sr": 4, "O": 4})
    bad_ratio = examples / "input_bad_ratio" / "Sr2SiO4_bad_ratio.xsd"
    _write_p1(bad_ratio, ratio_elements, ratio_frac, "Sr2SiO4_bad_ratio")
    fixtures["bad_ratio"] = {
        "path": bad_ratio,
        "n_atoms": 28,
        "counts": {"Sr": 8, "Si": 4, "O": 16},
        "formula": "Sr8Si4O16",
        "expect_expanded": False,
        "n_asymmetric_in_file": 28,
        "n_ops_in_file": 1,
    }

    stoich_elements, stoich_frac = _drop_atoms(elements, frac, {"Sr": 5})
    bad_stoich = examples / "input_bad_stoich" / "Sr3SiO5_bad_stoich.xsd"
    _write_p1(bad_stoich, stoich_elements, stoich_frac, "Sr3SiO5_bad_stoich")
    fixtures["bad_stoich"] = {
        "path": bad_stoich,
        "n_atoms": 31,
        "counts": {"Sr": 7, "Si": 4, "O": 20},
        "formula": "Sr7Si4O20",
        "expect_expanded": False,
        "n_asymmetric_in_file": 31,
        "n_ops_in_file": 1,
    }
    return fixtures


# ---------------------------------------------------------------------------
# validation (independent re-read of everything that was just written)
# ---------------------------------------------------------------------------
def validate_fixtures(fixtures: dict[str, dict]) -> tuple[bool, list[str]]:
    from dopenum.xsd_io import read_xsd

    messages: list[str] = []
    ok = True

    # 1) orbit sizes of the embedded asymmetric unit (Wyckoff multiplicities)
    elements, frac = expand_asymmetric_unit()
    orbit_sizes: list[int] = []
    for element, xyz in ASYM_UNIT:
        site = np.asarray(xyz, dtype=float)
        orbit: list[np.ndarray] = []
        for flat, trans in OPS:
            image = (_as_rot(flat) @ site + np.asarray(trans, dtype=float)) % 1.0
            if all(_min_image_distance(image, other) > 1e-4 for other in orbit):
                orbit.append(image)
        orbit_sizes.append(len(orbit))
    if sum(orbit_sizes) != len(elements):
        ok = False
        messages.append(
            f"FAIL orbit multiplicities {orbit_sizes} sum to {sum(orbit_sizes)} "
            f"but the expanded cell has {len(elements)} atoms"
        )
    if orbit_sizes != EXPECTED_ORBIT_SIZES:
        ok = False
        messages.append(
            f"FAIL orbit sizes: got {orbit_sizes}, expected {EXPECTED_ORBIT_SIZES}"
        )
    else:
        messages.append(
            f"PASS orbit multiplicities {orbit_sizes} -> "
            f"{formula_of(Counter(elements))} ({len(elements)} atoms)"
        )

    for key, spec in fixtures.items():
        path: Path = spec["path"]
        label = f"{key}: {path.relative_to(path.parents[2])}"
        raw = path.read_bytes()
        if any(byte > 0x7F for byte in raw):
            ok = False
            messages.append(f"FAIL {label}: file is not pure ASCII")
        if b"\r" in raw:
            ok = False
            messages.append(f"FAIL {label}: file contains CR (not LF-only)")
        try:
            ET.parse(path)
        except ET.ParseError as exc:
            ok = False
            messages.append(f"FAIL {label}: XML parse error: {exc}")
            continue

        n_atom3d_raw = len(list(ET.parse(path).getroot().iter("Atom3d")))
        if n_atom3d_raw != spec["n_asymmetric_in_file"]:
            ok = False
            messages.append(
                f"FAIL {label}: {n_atom3d_raw} Atom3d records, expected "
                f"{spec['n_asymmetric_in_file']}"
            )

        try:
            data = read_xsd(path)
        except Exception as exc:  # noqa: BLE001 - validation must report anything
            ok = False
            messages.append(f"FAIL {label}: cannot re-read: {type(exc).__name__}: {exc}")
            continue

        got_counts = dict(Counter(data.elements))
        checks = [
            (len(data.elements) == spec["n_atoms"],
             f"{len(data.elements)} atoms != {spec['n_atoms']}"),
            (got_counts == spec["counts"],
             f"counts {got_counts} != {spec['counts']}"),
            (bool(data.expanded_from_asymmetric) == spec["expect_expanded"],
             f"expanded={data.expanded_from_asymmetric} != {spec['expect_expanded']}"),
            (data.n_asymmetric_atoms == spec["n_asymmetric_in_file"],
             f"n_asymmetric={data.n_asymmetric_atoms} != "
             f"{spec['n_asymmetric_in_file']}"),
            (data.n_operators == spec["n_ops_in_file"],
             f"n_operators={data.n_operators} != {spec['n_ops_in_file']}"),
            (int(data.it_number or 0) == (130 if key == "asym" else 1),
             f"it_number={data.it_number} unexpected"),
        ]
        bad = [text for ok_part, text in checks if not ok_part]
        if bad:
            ok = False
            messages.append(f"FAIL {label}: " + "; ".join(bad))
        else:
            messages.append(
                f"PASS {label}: {formula_of(got_counts)} ({len(data.elements)} atoms, "
                f"expanded={data.expanded_from_asymmetric}, "
                f"ops={data.n_operators})"
            )

        # geometry sanity: Si-O nearest neighbour distance must be physical
        si_idx = [i for i, el in enumerate(data.elements) if el == "Si"]
        o_idx = [i for i, el in enumerate(data.elements) if el == "O"]
        if si_idx and o_idx:
            from dopenum.geometry import pbc_distances

            dist = pbc_distances(data.frac[si_idx], data.frac[o_idx], data.lattice)
            nearest = float(dist.min())
            if not (1.2 < nearest < 2.2):
                ok = False
                messages.append(
                    f"FAIL {label}: unphysical Si-O distance {nearest:.3f} A"
                )
            else:
                messages.append(
                    f"PASS {label}: nearest Si-O = {nearest:.3f} A (physical)"
                )
    return ok, messages


# ---------------------------------------------------------------------------
def main() -> int:
    try:
        fixtures = build_all_fixtures()
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED to generate fixtures: {type(exc).__name__}: {exc}")
        return 1
    ok, messages = validate_fixtures(fixtures)
    for message in messages:
        print(message)
    print()
    if ok:
        print(f"OK: wrote and validated {len(fixtures)} fixture files under examples/")
        return 0
    print("FAILED: fixture validation errors (see above)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
