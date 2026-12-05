#!/usr/bin/env python
"""Fast tests for the self-contained fixtures written by ``make_test_inputs.py``.

These tests check only the fixture generator and the generated ``.xsd`` files
(no engine invocation), so they run in a couple of seconds::

    python -m pytest tests -q
    # or, without pytest:
    python tests/test_fixtures.py

The fixtures are deterministic; they are regenerated automatically when any
file is missing.
"""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from make_test_inputs import (  # noqa: E402
    ASYM_UNIT,
    EXPECTED_ORBIT_SIZES,
    EXPECTED_SYNTHETIC_ATOMS,
    EXPECTED_SYNTHETIC_COUNTS,
    OPS,
    _min_image_distance,
    expand_asymmetric_unit,
    formula_of,
)
from dopenum.xsd_io import read_xsd  # noqa: E402

EXAMPLES = ROOT / "examples"
FIXTURES = {
    "synthetic": (
        EXAMPLES / "input_synthetic" / "Sr3SiO5_synthetic.xsd",
        {"Sr": 12, "Si": 4, "O": 20},
        36,
    ),
    "asym": (
        EXAMPLES / "input_asym" / "Sr3SiO5_asym.xsd",
        {"Sr": 12, "Si": 4, "O": 20},
        36,
    ),
    "bad_extra": (
        EXAMPLES / "input_bad_extra" / "Sr3SiO5_bad_extra.xsd",
        {"Sr": 11, "Eu": 1, "Si": 4, "O": 20},
        36,
    ),
    "bad_ratio": (
        EXAMPLES / "input_bad_ratio" / "Sr2SiO4_bad_ratio.xsd",
        {"Sr": 8, "Si": 4, "O": 16},
        28,
    ),
    "bad_stoich": (
        EXAMPLES / "input_bad_stoich" / "Sr3SiO5_bad_stoich.xsd",
        {"Sr": 7, "Si": 4, "O": 20},
        31,
    ),
}


def _ensure_fixtures() -> None:
    if all(path.is_file() for path, _, _ in FIXTURES.values()):
        return
    proc = subprocess.run(
        [sys.executable, str(ROOT / "make_test_inputs.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"make_test_inputs.py failed:\n{proc.stdout}\n{proc.stderr}"


def test_asymmetric_expansion_multiplicities() -> None:
    """Embedded asymmetric unit x 16 P4/ncc operators -> 36 atoms Sr12Si4O20."""
    elements, frac = expand_asymmetric_unit()
    assert len(elements) == EXPECTED_SYNTHETIC_ATOMS
    assert dict(Counter(elements)) == EXPECTED_SYNTHETIC_COUNTS
    assert len(OPS) == 16

    orbit_sizes = []
    for _element, xyz in ASYM_UNIT:
        site = np.asarray(xyz, dtype=float)
        orbit: list[np.ndarray] = []
        for flat, trans in OPS:
            rot = np.array(flat, dtype=float).reshape(3, 3)
            image = (rot @ site + np.asarray(trans, dtype=float)) % 1.0
            if all(_min_image_distance(image, other) > 1e-4 for other in orbit):
                orbit.append(image)
        orbit_sizes.append(len(orbit))
    assert orbit_sizes == EXPECTED_ORBIT_SIZES, orbit_sizes


def test_fixtures_exist_and_parse() -> None:
    _ensure_fixtures()
    for name, (path, _counts, _n) in FIXTURES.items():
        assert path.is_file(), f"{name}: missing {path}"
        ET.parse(path)  # raises on malformed XML


def test_fixture_atom_counts_and_formulas() -> None:
    _ensure_fixtures()
    for name, (path, counts, n_atoms) in FIXTURES.items():
        data = read_xsd(path)
        assert len(data.elements) == n_atoms, name
        assert dict(Counter(data.elements)) == counts, name
        assert formula_of(Counter(data.elements)) == formula_of(counts), name


def test_synthetic_is_full_p1_cell() -> None:
    _ensure_fixtures()
    path, counts, _n = FIXTURES["synthetic"]
    data = read_xsd(path)
    assert data.expanded_from_asymmetric is False
    assert data.n_operators == 1
    assert data.n_asymmetric_atoms == len(data.elements)
    assert np.allclose(np.diag(data.lattice), [7.127, 7.127, 10.838], atol=1e-6)
    assert dict(Counter(data.elements)) == counts
    # XML stores every atom explicitly (no ImageOf / asymmetric-only trick)
    root = ET.parse(path).getroot()
    atom3d = list(root.iter("Atom3d"))
    assert len(atom3d) == len(data.elements)


def test_asymmetric_fixture_only_stores_five_atoms() -> None:
    _ensure_fixtures()
    path = FIXTURES["asym"][0]
    root = ET.parse(path).getroot()
    assert len(list(root.iter("Atom3d"))) == 5
    data = read_xsd(path)
    assert data.expanded_from_asymmetric is True
    assert data.n_asymmetric_atoms == 5
    assert data.n_operators == 16
    assert data.it_number == 130
    assert len(data.elements) == 36


def test_asymmetric_fixture_keeps_declared_spacegroup() -> None:
    _ensure_fixtures()
    path = FIXTURES["asym"][0]
    root = ET.parse(path).getroot()
    spacegroups = [el for el in root.iter() if el.tag == "SpaceGroup"]
    assert len(spacegroups) == 1
    assert spacegroups[0].get("ITNumber") == "130"
    assert spacegroups[0].get("GroupName", "").replace(" ", "").upper() == "P4/NCC"


def test_bad_ratio_fixture_is_2_1_4() -> None:
    _ensure_fixtures()
    path, counts, _n = FIXTURES["bad_ratio"]
    data = read_xsd(path)
    n_sr, n_si, n_o = counts["Sr"], counts["Si"], counts["O"]
    from math import gcd

    g = gcd(gcd(n_sr, n_si), n_o)
    assert (n_sr // g, n_si // g, n_o // g) == (2, 1, 4)
    assert dict(Counter(data.elements)) == counts


def test_fixture_files_are_ascii_and_lf() -> None:
    _ensure_fixtures()
    for name, (path, _counts, _n) in FIXTURES.items():
        raw = path.read_bytes()
        assert all(byte < 0x80 for byte in raw), f"{name}: not ASCII"
        assert b"\r" not in raw, f"{name}: contains CR"


def test_all_fixtures_have_physical_si_o_bonds() -> None:
    _ensure_fixtures()
    from dopenum.geometry import pbc_distances

    for name, (path, _counts, _n) in FIXTURES.items():
        data = read_xsd(path)
        si = [i for i, el in enumerate(data.elements) if el == "Si"]
        o = [i for i, el in enumerate(data.elements) if el == "O"]
        if not si or not o:
            continue
        nearest = float(pbc_distances(data.frac[si], data.frac[o], data.lattice).min())
        assert 1.2 < nearest < 2.2, f"{name}: unphysical Si-O {nearest:.3f} A"


def main() -> int:
    tests = [
        test_asymmetric_expansion_multiplicities,
        test_fixtures_exist_and_parse,
        test_fixture_atom_counts_and_formulas,
        test_synthetic_is_full_p1_cell,
        test_asymmetric_fixture_only_stores_five_atoms,
        test_asymmetric_fixture_keeps_declared_spacegroup,
        test_bad_ratio_fixture_is_2_1_4,
        test_fixture_files_are_ascii_and_lf,
        test_all_fixtures_have_physical_si_o_bonds,
    ]
    failures = 0
    for test in tests:
        try:
            test()
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {test.__name__}: {exc}")
        else:
            print(f"PASS {test.__name__}")
    print(f"\n{len(tests) - failures}/{len(tests)} fixture tests passed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
