#!/usr/bin/env python
"""Black-box self-check for the CellDopeEnum doping-configuration enumerator.

The harness only uses the public CLI of ``run_enum.py`` plus the files it
writes (``summary.json``, ``configurations.csv``, ``report.md``,
``structures/*``).  It never imports engine internals for checking: the only
engine import is the read-only ``dopenum.xsd_io`` reader used to verify
``.xsd`` structure files, as required by the task contract.

Independent verification that *does* happen here:

* expected atom counts / formulas of every structure are computed from the
  fixture generator's own embedded crystallographic constants
  (``make_test_inputs``);
* the number of symmetry-inequivalent configurations is recomputed
  independently from the P4/ncc (#130) general positions + supercell
  translations (Burnside's lemma) and compared with the engine's
  ``stats.unique_configurations``;
* every written CIF / xsd / POSCAR is re-read and its atom count checked.

Run with::

    python make_test_inputs.py      # once, or let this script do it
    python run_selfcheck.py

Exit code 0 = all checks passed, 1 = at least one check failed.
Results are written to ``05_selfcheck_report.md`` and ``runs/05_selfcheck_results.json``.
"""

from __future__ import annotations

import csv
import itertools
import json
import math
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
RUNS_DIR = ROOT / "runs"
ENGINE = ROOT / "run_enum.py"
FIXTURES = {
    "synthetic": ROOT / "examples" / "input_synthetic" / "Sr3SiO5_synthetic.xsd",
    "asym": ROOT / "examples" / "input_asym" / "Sr3SiO5_asym.xsd",
    "bad_extra": ROOT / "examples" / "input_bad_extra" / "Sr3SiO5_bad_extra.xsd",
    "bad_ratio": ROOT / "examples" / "input_bad_ratio" / "Sr2SiO4_bad_ratio.xsd",
    "bad_stoich": ROOT / "examples" / "input_bad_stoich" / "Sr3SiO5_bad_stoich.xsd",
}
SELFCHECK_MD = ROOT / "05_selfcheck_report.md"
RESULTS_JSON = RUNS_DIR / "05_selfcheck_results.json"
PER_RUN_TIMEOUT = 300  # seconds; every scenario here finishes in a few seconds


# ===========================================================================
# generic helpers
# ===========================================================================
def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace") if raw else ""


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _summary_of(out_dir: Path) -> dict | None:
    path = out_dir / "summary.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _clean_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def _ensure_fixtures() -> tuple[bool, str]:
    missing = [str(p) for p in FIXTURES.values() if not p.is_file()]
    if not missing:
        return True, "all fixtures present"
    generator = ROOT / "make_test_inputs.py"
    if not generator.is_file():
        return False, f"fixtures missing and {generator.name} not found: {missing}"
    proc = subprocess.run(
        [sys.executable, str(generator)],
        cwd=str(ROOT),
        capture_output=True,
        env=_subprocess_env(),
    )
    if proc.returncode != 0:
        return False, (
            "make_test_inputs.py failed:\n"
            + _decode(proc.stdout)
            + _decode(proc.stderr)
        )
    return True, "fixtures were missing; regenerated with make_test_inputs.py"


def _subprocess_env() -> dict:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run_engine(args: list[str], out_name: str) -> dict:
    """Run ``python run_enum.py ... --out runs/<out_name>`` and collect results."""
    out_dir = RUNS_DIR / out_name
    _clean_dir(out_dir)
    cmd = [
        sys.executable,
        str(ENGINE),
        *args,
        "--out",
        str(out_dir),
        "--json-summary",
        str(out_dir / "summary.json"),
    ]
    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            timeout=PER_RUN_TIMEOUT,
            env=_subprocess_env(),
        )
        exit_code = int(proc.returncode)
        stdout = _decode(proc.stdout)
        stderr = _decode(proc.stderr)
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        exit_code = -999
        stdout = _decode(exc.stdout or b"")
        stderr = _decode(exc.stderr or b"") + f"\n[TIMEOUT after {PER_RUN_TIMEOUT}s]"
        timed_out = True
    elapsed = time.time() - t0
    return {
        "cmd": cmd,
        "cmd_display": "python run_enum.py " + " ".join(_display_args(args)),
        "out_dir": out_dir,
        "exit_code": exit_code,
        "stdout": stdout,
        "stderr": stderr,
        "timed_out": timed_out,
        "elapsed_seconds": round(elapsed, 2),
        "summary": _summary_of(out_dir),
    }


def _display_args(args: list[str]) -> list[str]:
    shown: list[str] = []
    for item in args:
        text = str(item)
        shown.append(f'"{text}"' if " " in text else text)
    return shown


def _read_csv_rows(out_dir: Path) -> list[dict]:
    path = out_dir / "configurations.csv"
    if not path.is_file():
        return []
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _structure_atom_count(path: Path) -> int:
    suffix = path.suffix.lower()
    if suffix == ".xsd":
        from dopenum.xsd_io import read_xsd

        return len(read_xsd(path).elements)
    from pymatgen.core import Structure

    return len(Structure.from_file(str(path)))


def _check_structures_readable(
    run: dict, expected_atoms: int, max_files: int = 400
) -> tuple[bool, str]:
    """Re-read every written structure file of every config (bounded)."""
    out_dir: Path = run["out_dir"]
    summary = run["summary"] or {}
    configs = summary.get("configs") or []
    problems: list[str] = []
    checked = 0
    suffixes: set[str] = set()
    for cfg in configs:
        files = cfg.get("files") or []
        if isinstance(files, str):
            files = [part for part in files.split(";") if part]
        for rel in files:
            full = out_dir / str(rel).replace("\\", "/")
            if not full.is_file():
                problems.append(f"missing file {rel}")
                continue
            if checked >= max_files:
                continue
            checked += 1
            suffixes.add(full.suffix.lower())
            try:
                n_read = _structure_atom_count(full)
            except Exception as exc:  # noqa: BLE001 - report any parser failure
                problems.append(f"{rel}: {type(exc).__name__}: {exc}")
                continue
            if n_read != expected_atoms:
                problems.append(f"{rel}: {n_read} atoms != {expected_atoms}")
    ok = not problems and checked > 0
    detail = (
        f"{checked} structure files re-read, all {expected_atoms} atoms "
        f"(formats {','.join(sorted(suffixes))})"
        if ok
        else "; ".join(problems[:6]) + (" ..." if len(problems) > 6 else "")
    )
    return ok, detail


class Scenario:
    """One scenario with its own list of PASS/FAIL checks."""

    def __init__(self, sid: str, name: str, expected: str):
        self.sid = sid
        self.name = name
        self.expected = expected
        self.checks: list[dict] = []
        self.command = ""
        self.actual = ""
        self.elapsed_seconds = 0.0

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        ok = bool(ok)
        self.checks.append({"name": name, "ok": ok, "detail": str(detail)})
        return ok

    def finish(self, run: dict, actual: str) -> "Scenario":
        self.command = run.get("cmd_display", "")
        self.actual = actual
        self.elapsed_seconds = float(run.get("elapsed_seconds") or 0.0)
        return self

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c["ok"] for c in self.checks)

    def to_dict(self) -> dict:
        return {
            "id": self.sid,
            "name": self.name,
            "command": self.command,
            "expected": self.expected,
            "actual": self.actual,
            "status": "PASS" if self.passed else "FAIL",
            "elapsed_seconds": self.elapsed_seconds,
            "checks": self.checks,
        }


def _stats(summary: dict | None) -> dict:
    return (summary or {}).get("stats") or {}


def _status_checks(sc: Scenario, run: dict, expect_exit: int = 0) -> bool:
    ok = sc.check(
        "exit_code",
        run["exit_code"] == expect_exit,
        f"exit={run['exit_code']} (expected {expect_exit})",
    )
    summary = run["summary"]
    ok &= sc.check("summary.json written", summary is not None, "summary.json parseable")
    if summary is None:
        return False
    if expect_exit == 0:
        ok &= sc.check(
            "summary.status",
            summary.get("status") == "ok",
            f"status={summary.get('status')!r}",
        )
    else:
        ok &= sc.check(
            "summary.status",
            summary.get("status") == "error",
            f"status={summary.get('status')!r}",
        )
    return ok


# ===========================================================================
# independent symmetry / Burnside computation (no engine imports)
# ===========================================================================
_GROUP_CACHE: dict[tuple[int, int, int], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}


def _p4ncc_operators() -> list[tuple[np.ndarray, np.ndarray]]:
    from pymatgen.symmetry.groups import SpaceGroup

    return [
        (
            np.array(op.rotation_matrix, dtype=float),
            np.array(op.translation_vector, dtype=float),
        )
        for op in SpaceGroup("P4/ncc").symmetry_ops
    ]


def _supercell_site_group(
    na: int, nb: int, nc: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fractional Sr sites of the (na,nb,nc) supercell + permutation group.

    Builds the host P4/ncc operations combined with the supercell lattice
    translations, keeps only operations that map the Sr sublattice exactly,
    and returns unique site permutations.
    """
    key = (na, nb, nc)
    if key in _GROUP_CACHE:
        return _GROUP_CACHE[key]

    from make_test_inputs import LATTICE, expand_asymmetric_unit

    elements, frac = expand_asymmetric_unit()
    sr = [f for e, f in zip(elements, frac) if e == "Sr"]
    n_vec = np.array([na, nb, nc], dtype=float)
    sites = np.array(
        [
            (f + np.array([tx, ty, tz], dtype=float)) / n_vec
            for f in sr
            for tx in range(na)
            for ty in range(nb)
            for tz in range(nc)
        ]
    )
    lattice = np.diag(n_vec) @ np.asarray(LATTICE, dtype=float)

    n_atoms = len(sites)
    perms: set[tuple[int, ...]] = set()
    for rot, trans in _p4ncc_operators():
        for shift in itertools.product(range(na), range(nb), range(nc)):
            tau = (trans + np.array(shift, dtype=float)) / n_vec
            images = (sites @ rot.T + tau) % 1.0
            delta = images[:, None, :] - sites[None, :, :]
            delta = delta - np.round(delta)
            dist = np.linalg.norm(delta @ lattice, axis=-1)
            nearest = dist.argmin(axis=1)
            if float(dist[np.arange(n_atoms), nearest].max()) > 1e-3:
                continue
            if len(set(int(x) for x in nearest)) != n_atoms:
                continue
            perms.add(tuple(int(x) for x in nearest))
    group = np.array(sorted(perms), dtype=np.int64)
    _GROUP_CACHE[key] = (sites, group, lattice)
    return sites, group, lattice


def _cycle_lengths(perm: np.ndarray) -> list[int]:
    n = len(perm)
    seen = [False] * n
    lengths: list[int] = []
    for start in range(n):
        if seen[start]:
            continue
        length = 0
        j = start
        while not seen[j]:
            seen[j] = True
            j = int(perm[j])
            length += 1
        lengths.append(length)
    return lengths


def _burnside(perms: np.ndarray, labels: dict[str, int]) -> int:
    """Orbit count of colorings with fixed label multiplicities (host implicit)."""
    names = sorted(labels)
    limits = tuple(int(labels[name]) for name in names)
    total_fixed = 0
    for perm in perms:
        dp: dict[tuple[int, ...], int] = {tuple([0] * len(names)): 1}
        for length in _cycle_lengths(perm):
            nxt: dict[tuple[int, ...], int] = {}
            for state, ways in dp.items():
                nxt[state] = nxt.get(state, 0) + ways  # host atoms on this cycle
                for j in range(len(names)):
                    if state[j] + length <= limits[j]:
                        new_state = list(state)
                        new_state[j] += length
                        key = tuple(new_state)
                        nxt[key] = nxt.get(key, 0) + ways
            dp = nxt
        total_fixed += dp.get(limits, 0)
    order = len(perms)
    if order == 0 or total_fixed % order != 0:
        raise RuntimeError(
            f"independent Burnside count {total_fixed} not divisible by group order {order}"
        )
    return total_fixed // order


def _multinomial(n_sites: int, labels: dict[str, int]) -> int:
    values = list(labels.values())
    if sum(values) > n_sites:
        return 0
    total = 1
    remaining = n_sites
    for count in values:
        total *= math.comb(remaining, int(count))
        remaining -= int(count)
    return total


def _independent_counts(
    na: int, nb: int, nc: int, labels: dict[str, int]
) -> tuple[int, int, int]:
    """Return (raw_combinations, burnside_unique, group_order) for a supercell."""
    sites, group, _ = _supercell_site_group(na, nb, nc)
    raw = _multinomial(len(sites), labels)
    unique = _burnside(group, labels)
    return raw, unique, len(group)


# ===========================================================================
# scenarios
# ===========================================================================
def scenario_a() -> Scenario:
    sc = Scenario(
        "A",
        "complete run: synthetic host, 1x1x1, Eu3+=2 (vacancy compensation)",
        "exit 0; sum(degeneracy)==raw; all net_charge=0; unique signatures; "
        "fingerprints vary; structures re-readable with 35 atoms",
    )
    run = _run_engine(
        ["--structure", "examples/input_synthetic", "--supercell", "1", "1", "1",
         "--dopant", "Eu3+=2", "--formats", "cif,xsd,poscar"],
        "selfcheck_A",
    )
    if not _status_checks(sc, run, expect_exit=0):
        return sc.finish(run, f"exit={run['exit_code']} summary missing/not ok")
    summary = run["summary"]
    stats = _stats(summary)
    out_dir: Path = run["out_dir"]

    sc.check("not truncated", stats.get("truncated") is False,
             f"truncated={stats.get('truncated')}")
    sc.check(
        "sum_degeneracy_enumerated == raw_combinations",
        stats.get("sum_degeneracy_enumerated") == stats.get("raw_combinations"),
        f"{stats.get('sum_degeneracy_enumerated')} == {stats.get('raw_combinations')}",
    )
    sc.check(
        "enumerated == unique_configurations (full enumeration)",
        stats.get("enumerated") == stats.get("unique_configurations"),
        f"{stats.get('enumerated')} == {stats.get('unique_configurations')}",
    )
    raw_expected, unique_expected, group_order = _independent_counts(
        1, 1, 1, {"Eu": 2, "Va": 1}
    )
    sc.check(
        "independent Burnside count matches stats.unique_configurations",
        stats.get("unique_configurations") == unique_expected,
        f"engine={stats.get('unique_configurations')} independent={unique_expected} "
        f"(|G|={group_order})",
    )
    sc.check(
        "independent raw count matches stats.raw_combinations",
        stats.get("raw_combinations") == raw_expected,
        f"engine={stats.get('raw_combinations')} independent={raw_expected}",
    )

    configs = summary.get("configs") or []
    bad_charge = [c["id"] for c in configs if int(c.get("net_charge", 0)) != 0]
    sc.check("all configs net_charge == 0", not bad_charge,
             f"{len(configs)} configs; non-neutral ids {bad_charge[:8]}")
    sigs = [c.get("signature_short") for c in configs]
    sc.check("signature_short unique across configs", len(set(sigs)) == len(sigs),
             f"{len(set(sigs))} unique / {len(sigs)} configs")
    sc.check(
        "stats.output_rows == len(configs)",
        int(stats.get("output_rows", -1)) == len(configs),
        f"output_rows={stats.get('output_rows')} len(configs)={len(configs)}",
    )
    sc.check(
        "output_rows == enumerated - merged_removed",
        int(stats.get("output_rows", -1))
        == int(stats.get("enumerated", -1)) - int(stats.get("merged_removed", 0)),
        f"{stats.get('output_rows')} == {stats.get('enumerated')} - "
        f"{stats.get('merged_removed')}",
    )

    rows = _read_csv_rows(out_dir)
    sc.check("configurations.csv non-empty", len(rows) == len(configs),
             f"{len(rows)} CSV rows / {len(configs)} configs")
    fingerprint_ok, fingerprint_detail = _fingerprint_columns_vary(rows)
    sc.check("fingerprint columns not all identical", fingerprint_ok, fingerprint_detail)

    expected_atoms = int(summary["input"]["supercell_atoms"]) - int(
        summary["doping"]["vacancies"]
    )
    readable_ok, readable_detail = _check_structures_readable(run, expected_atoms)
    sc.check(
        f"structures re-readable, {expected_atoms} atoms each",
        readable_ok,
        readable_detail,
    )
    for name in ("report.md", "run.log", "configurations.csv"):
        sc.check(f"{name} exists", (out_dir / name).is_file(), str(out_dir / name))

    return sc.finish(
        run,
        f"exit=0; raw={stats.get('raw_combinations')} "
        f"unique={stats.get('unique_configurations')} "
        f"enumerated={stats.get('enumerated')} rows={stats.get('output_rows')} "
        f"sum_deg={stats.get('sum_degeneracy_enumerated')} "
        f"atoms={expected_atoms}",
    )


def _fingerprint_columns_vary(rows: list[dict]) -> tuple[bool, str]:
    if not rows:
        return False, "no CSV rows"
    header = list(rows[0].keys())
    candidates = [
        key
        for key in header
        if key.startswith(("dmin_", "cn_", "mean_bond_"))
        or key.endswith("_atpct")
        or key == "defect_geometry"
    ]
    candidates = [key for key in candidates if not key.endswith(("_target_atpct", "_delta_atpct"))]
    if not candidates:
        return False, f"no fingerprint-like columns found in CSV header {header}"
    varying = [
        key for key in candidates if len({str(row.get(key, "")) for row in rows}) > 1
    ]
    detail = (
        f"{len(varying)}/{len(candidates)} fingerprint columns vary, e.g. "
        f"{', '.join(varying[:6])}" if varying else
        f"all fingerprint columns constant: {candidates}"
    )
    return bool(varying), detail


def scenario_b() -> Scenario:
    sc = Scenario(
        "B",
        "truncated large run: synthetic host, 2x2x2, Eu3+=2 + Ba2+=2, max-output 30",
        "exit 0; truncated=true; unique_configurations == independent Burnside "
        "count (>1000); enumerated=30; output_rows<=30 and >0; net charge 0; "
        "unique signatures; report warns truncation",
    )
    run = _run_engine(
        ["--structure", "examples/input_synthetic", "--supercell", "2", "2", "2",
         "--dopant", "Eu3+=2", "--dopant", "Ba2+=2",
         "--max-combinations", "2000000000", "--max-output", "30",
         "--formats", "cif,xsd,poscar"],
        "selfcheck_B",
    )
    if not _status_checks(sc, run, expect_exit=0):
        return sc.finish(run, f"exit={run['exit_code']} summary missing/not ok")
    summary = run["summary"]
    stats = _stats(summary)
    out_dir: Path = run["out_dir"]

    sc.check("truncated == true", stats.get("truncated") is True,
             f"truncated={stats.get('truncated')}")
    sc.check(
        "max_output == 30",
        int(stats.get("max_output", -1)) == 30,
        f"max_output={stats.get('max_output')}",
    )
    sc.check(
        "enumerated == 30 (hit max-output)",
        int(stats.get("enumerated", -1)) == 30,
        f"enumerated={stats.get('enumerated')}",
    )
    output_rows = int(stats.get("output_rows", -1))
    sc.check("0 < output_rows <= 30", 0 < output_rows <= 30,
             f"output_rows={output_rows} merged_removed="
             f"{stats.get('merged_removed')}")

    raw_expected, unique_expected, group_order = _independent_counts(
        2, 2, 2, {"Eu": 2, "Ba": 2, "Va": 1}
    )
    sc.check(
        "unique_configurations > 1000",
        int(stats.get("unique_configurations", 0)) > 1000,
        f"unique={stats.get('unique_configurations')}",
    )
    sc.check(
        "unique_configurations == independent Burnside count",
        int(stats.get("unique_configurations", -1)) == unique_expected,
        f"engine={stats.get('unique_configurations')} independent={unique_expected} "
        f"(|G|={group_order})",
    )
    sc.check(
        "raw_combinations == independent multinomial count",
        int(stats.get("raw_combinations", -1)) == raw_expected,
        f"engine={stats.get('raw_combinations')} independent={raw_expected}",
    )

    configs = summary.get("configs") or []
    bad_charge = [c["id"] for c in configs if int(c.get("net_charge", 0)) != 0]
    sc.check("all written configs net_charge == 0", not bad_charge,
             f"{len(configs)} configs; non-neutral ids {bad_charge[:8]}")
    sigs = [c.get("signature_short") for c in configs]
    sc.check("signature_short unique across written configs", len(set(sigs)) == len(sigs),
             f"{len(set(sigs))} unique / {len(sigs)}")
    degeneracy_sum = sum(int(c.get("degeneracy", 0)) for c in configs)
    sc.check(
        "sum(config degeneracy) == stats.sum_degeneracy_enumerated",
        degeneracy_sum == int(stats.get("sum_degeneracy_enumerated", -1)),
        f"{degeneracy_sum} == {stats.get('sum_degeneracy_enumerated')}",
    )
    report = _read_text(out_dir / "report.md")
    truncation_warned = ("截断" in report) and ("非全量" in report or "警告" in report)
    sc.check("report.md contains truncation warning", truncation_warned,
             f"report length {len(report)} chars")

    expected_atoms = int(summary["input"]["supercell_atoms"]) - int(
        summary["doping"]["vacancies"]
    )
    readable_ok, readable_detail = _check_structures_readable(run, expected_atoms)
    sc.check(f"structures re-readable, {expected_atoms} atoms each",
             readable_ok, readable_detail)

    return sc.finish(
        run,
        f"exit=0; raw={stats.get('raw_combinations')} "
        f"unique={stats.get('unique_configurations')} "
        f"enumerated={stats.get('enumerated')} rows={output_rows} "
        f"truncated={stats.get('truncated')}",
    )


def _error_scenario(
    sid: str,
    name: str,
    args: list[str],
    expected_codes: set[str],
    expected_desc: str,
) -> Scenario:
    sc = Scenario(sid, name, expected_desc)
    run = _run_engine(args, f"selfcheck_{sid}")
    if not _status_checks(sc, run, expect_exit=2):
        return sc.finish(run, f"exit={run['exit_code']} summary missing/not error")
    summary = run["summary"]
    error = summary.get("error") or {}
    code = error.get("code")
    sc.check(
        "error.code in expected set",
        code in expected_codes,
        f"code={code!r} expected one of {sorted(expected_codes)}",
    )
    sc.check(
        "error.message non-empty",
        bool(str(error.get("message") or "").strip()),
        f"message={str(error.get('message'))[:120]!r}",
    )
    return sc.finish(run, f"exit=2; error.code={code}")


def scenario_c() -> list[Scenario]:
    return [
        _error_scenario(
            "C1",
            "error path: extra element (Eu in host)",
            ["--structure", "examples/input_bad_extra", "--supercell", "1", "1", "1",
             "--dopant", "Eu3+=2"],
            {"EXTRA_ELEMENTS"},
            "exit 2; status=error; error.code=EXTRA_ELEMENTS",
        ),
        _error_scenario(
            "C2",
            "error path: Sr2SiO4 host detected but disabled (2:1:4)",
            ["--structure", "examples/input_bad_ratio", "--supercell", "1", "1", "1",
             "--dopant", "Eu3+=2"],
            {"HOST_DISABLED", "STOICHIOMETRY"},
            "exit 2; status=error; error.code=HOST_DISABLED",
        ),
        _error_scenario(
            "C3",
            "error path: wrong stoichiometry (Sr7Si4O20)",
            ["--structure", "examples/input_bad_stoich", "--supercell", "1", "1", "1",
             "--dopant", "Eu3+=2"],
            {"STOICHIOMETRY"},
            "exit 2; status=error; error.code=STOICHIOMETRY",
        ),
        _error_scenario(
            "C4",
            "error path: combination limit exceeded (2x2x2, --max-combinations 1000)",
            ["--structure", "examples/input_synthetic", "--supercell", "2", "2", "2",
             "--dopant", "Eu3+=2", "--max-combinations", "1000"],
            {"COMBINATION_LIMIT"},
            "exit 2; status=error; error.code=COMBINATION_LIMIT",
        ),
        _error_scenario(
            "C5",
            "error path: charge non-neutral (--compensation none, no --geometry-only)",
            ["--structure", "examples/input_synthetic", "--supercell", "1", "1", "1",
             "--dopant", "Eu3+=2", "--compensation", "none"],
            {"CHARGE_NONNEUTRAL"},
            "exit 2; status=error; error.code=CHARGE_NONNEUTRAL",
        ),
    ]


def scenario_d() -> Scenario:
    sc = Scenario(
        "D",
        "asymmetric-unit input: P4/NCC 5-atom xsd expanded in-program",
        "exit 0; input.expanded_from_asymmetric=true; n_asymmetric_atoms=5; "
        "n_atoms=36; host=Sr3SiO5; same raw/unique counts as scenario A",
    )
    run = _run_engine(
        ["--structure", "examples/input_asym", "--supercell", "1", "1", "1",
         "--dopant", "Eu3+=2", "--formats", "cif"],
        "selfcheck_D",
    )
    if not _status_checks(sc, run, expect_exit=0):
        return sc.finish(run, f"exit={run['exit_code']} summary missing/not ok")
    summary = run["summary"]
    info = summary.get("input") or {}
    stats = _stats(summary)

    sc.check("input.n_atoms == 36 (expanded)", int(info.get("n_atoms", -1)) == 36,
             f"n_atoms={info.get('n_atoms')}")
    sc.check(
        "input.n_asymmetric_atoms == 5",
        int(info.get("n_asymmetric_atoms", -1)) == 5,
        f"n_asymmetric_atoms={info.get('n_asymmetric_atoms')}",
    )
    sc.check(
        "input.expanded_from_asymmetric == true",
        info.get("expanded_from_asymmetric") is True,
        f"expanded_from_asymmetric={info.get('expanded_from_asymmetric')}",
    )
    sc.check("input.host == Sr3SiO5", info.get("host") == "Sr3SiO5",
             f"host={info.get('host')!r}")
    sc.check("input.it_number == 130", int(info.get("it_number", -1)) == 130,
             f"it_number={info.get('it_number')} sg={info.get('spacegroup')}")
    sc.check("input.n_sr_parent == 12", int(info.get("n_sr_parent", -1)) == 12,
             f"n_sr_parent={info.get('n_sr_parent')}")
    raw_expected, unique_expected, _ = _independent_counts(1, 1, 1, {"Eu": 2, "Va": 1})
    sc.check(
        "stats.raw_combinations == scenario-A value",
        int(stats.get("raw_combinations", -1)) == raw_expected,
        f"raw={stats.get('raw_combinations')} expected={raw_expected}",
    )
    sc.check(
        "stats.unique_configurations == scenario-A value",
        int(stats.get("unique_configurations", -1)) == unique_expected,
        f"unique={stats.get('unique_configurations')} expected={unique_expected}",
    )
    return sc.finish(
        run,
        f"exit=0; n_atoms={info.get('n_atoms')} "
        f"n_asym={info.get('n_asymmetric_atoms')} "
        f"expanded={info.get('expanded_from_asymmetric')} "
        f"raw={stats.get('raw_combinations')} unique={stats.get('unique_configurations')}",
    )


def scenario_e() -> Scenario:
    sc = Scenario(
        "E",
        "extra completeness run: 1x1x1, Eu3+=2 + Ba2+=2 (23760 raw / 1512 orbits)",
        "exit 0; full enumeration; sum(degeneracy)==raw; burnside == independent "
        "count; all net_charge=0; structures re-readable",
    )
    run = _run_engine(
        ["--structure", "examples/input_synthetic", "--supercell", "1", "1", "1",
         "--dopant", "Eu3+=2", "--dopant", "Ba2+=2", "--formats", "cif"],
        "selfcheck_E",
    )
    if not _status_checks(sc, run, expect_exit=0):
        return sc.finish(run, f"exit={run['exit_code']} summary missing/not ok")
    summary = run["summary"]
    stats = _stats(summary)

    sc.check("not truncated", stats.get("truncated") is False,
             f"truncated={stats.get('truncated')}")
    raw_expected, unique_expected, group_order = _independent_counts(
        1, 1, 1, {"Eu": 2, "Ba": 2, "Va": 1}
    )
    sc.check(
        "raw_combinations == independent multinomial count",
        int(stats.get("raw_combinations", -1)) == raw_expected,
        f"engine={stats.get('raw_combinations')} independent={raw_expected}",
    )
    sc.check(
        "unique_configurations == independent Burnside count",
        int(stats.get("unique_configurations", -1)) == unique_expected,
        f"engine={stats.get('unique_configurations')} independent={unique_expected} "
        f"(|G|={group_order})",
    )
    sc.check(
        "enumerated == unique_configurations",
        stats.get("enumerated") == stats.get("unique_configurations"),
        f"{stats.get('enumerated')} == {stats.get('unique_configurations')}",
    )
    sc.check(
        "sum_degeneracy_enumerated == raw_combinations",
        stats.get("sum_degeneracy_enumerated") == stats.get("raw_combinations"),
        f"{stats.get('sum_degeneracy_enumerated')} == {stats.get('raw_combinations')}",
    )
    configs = summary.get("configs") or []
    bad_charge = [c["id"] for c in configs if int(c.get("net_charge", 0)) != 0]
    sc.check("all written configs net_charge == 0", not bad_charge,
             f"{len(configs)} configs; non-neutral ids {bad_charge[:8]}")
    expected_atoms = int(summary["input"]["supercell_atoms"]) - int(
        summary["doping"]["vacancies"]
    )
    readable_ok, readable_detail = _check_structures_readable(
        run, expected_atoms, max_files=60
    )
    sc.check(f"structures re-readable, {expected_atoms} atoms each",
             readable_ok, readable_detail)
    return sc.finish(
        run,
        f"exit=0; raw={stats.get('raw_combinations')} "
        f"unique={stats.get('unique_configurations')} "
        f"enumerated={stats.get('enumerated')} rows={stats.get('output_rows')}",
    )


# ===========================================================================
# report writing
# ===========================================================================
def _md_escape(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def write_reports(scenarios: list[Scenario], meta: dict) -> None:
    all_pass = all(sc.passed for sc in scenarios)
    results = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "overall": "PASS" if all_pass else "FAIL",
        "engine": str(ENGINE),
        "engine_exists": ENGINE.is_file(),
        "environment": meta,
        "scenarios": [sc.to_dict() for sc in scenarios],
        "counts": {
            "scenarios": len(scenarios),
            "passed": sum(1 for sc in scenarios if sc.passed),
            "failed": sum(1 for sc in scenarios if not sc.passed),
            "checks": sum(len(sc.checks) for sc in scenarios),
            "checks_passed": sum(1 for sc in scenarios for c in sc.checks if c["ok"]),
        },
    }
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_JSON.write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    lines: list[str] = []
    add = lines.append
    add("# SELFCHECK - 晶胞掺杂构型枚举器自检报告")
    add("")
    add("本文件由 `python run_selfcheck.py` 自动生成（黑盒：只通过 `run_enum.py` "
        "命令行与 `summary.json` / 结构文件检查，不 import 引擎内部实现）。")
    add("")
    add(f"- 生成时间: {results['generated_at']}")
    add(f"- 引擎: `{ENGINE}`（存在: {ENGINE.is_file()}）")
    add(f"- Python: {meta.get('python')}")
    add(f"- pymatgen: {meta.get('pymatgen')}; spglib: {meta.get('spglib')}; "
        f"numpy: {meta.get('numpy')}")
    add(f"- 测试输入: 由 `make_test_inputs.py` 用内嵌晶体学常数生成 "
        f"（P4/ncc #130，a=b=7.127 A，c=10.838 A）")
    add(f"- 总体结果: **{'PASS' if all_pass else 'FAIL'}** "
        f"({results['counts']['passed']}/{results['counts']['scenarios']} 场景, "
        f"{results['counts']['checks_passed']}/{results['counts']['checks']} 检查项)")
    add("")
    add("## 场景总表")
    add("")
    add("| 场景 | 命令 | 期望 | 实际 | 结果 |")
    add("|---|---|---|---|---|")
    for sc in scenarios:
        add(
            f"| {_md_escape(sc.sid)} | `{_md_escape(sc.command)}` | "
            f"{_md_escape(sc.expected)} | {_md_escape(sc.actual)} | "
            f"**{sc.to_dict()['status']}** |"
        )
    add("")
    add("## 逐项检查")
    add("")
    for sc in scenarios:
        add(f"### {sc.sid} - {sc.name}")
        add("")
        for check in sc.checks:
            mark = "PASS" if check["ok"] else "FAIL"
            add(f"- [{mark}] `{check['name']}`: {check['detail']}")
        add("")
    add("## 独立校验说明")
    add("")
    add("- Burnside 唯一构型数由本脚本独立重算：P4/ncc #130 的 16 个一般位置"
        "操作 x 超胞平移群作用在 Sr 位上，按 Burnside 引理对固定多重度的"
        "着色轨道计数，再与 `summary.json` 的 `stats.unique_configurations` 比较。")
    add("- 原始组合数由独立的多项式系数计算，与 `stats.raw_combinations` 比较。")
    add("- 结构文件回读：`.cif`/POSCAR 用 pymatgen，`.xsd` 用 `dopenum.xsd_io.read_xsd`；"
        "逐套核对原子数 = 超胞原子数 - 空位数。")
    add("- 指纹列取自 `configurations.csv`（`dmin_*` / `cn_*` / `mean_bond_*` / "
        "`*_atpct` / `defect_geometry`），要求至少一列随构型变化。")
    add("")
    add("## 复现")
    add("")
    add("```")
    add("python make_test_inputs.py")
    add("python run_selfcheck.py")
    add("```")
    add("")
    add("机器可读结果: `runs/05_selfcheck_results.json`。")
    add("")
    SELFCHECK_MD.write_text("\n".join(lines), encoding="utf-8")


def _environment_meta() -> dict:
    meta = {"python": sys.version.split()[0], "executable": sys.executable}
    try:
        import pymatgen.core

        meta["pymatgen"] = getattr(pymatgen.core, "__version__", "?")
    except Exception:  # noqa: BLE001
        meta["pymatgen"] = "unavailable"
    try:
        import spglib

        meta["spglib"] = getattr(spglib, "__version__", "?")
    except Exception:  # noqa: BLE001
        meta["spglib"] = "unavailable"
    meta["numpy"] = np.__version__
    return meta


# ===========================================================================
def main() -> int:
    print("SELFCHECK: CellDopeEnum doping enumerator")
    print(f"  python : {sys.executable}")
    print(f"  engine : {ENGINE}")
    if not ENGINE.is_file():
        print(f"FAIL: engine not found: {ENGINE}")
        return 1
    ok, detail = _ensure_fixtures()
    print(f"  fixtures: {detail}")
    if not ok:
        print("FAIL: cannot prepare test fixtures")
        return 1

    scenarios: list[Scenario] = []
    builders = [scenario_a, scenario_b, scenario_d, scenario_e]
    for builder in builders:
        print(f"  running scenario {builder.__name__[-1].upper()} ...", flush=True)
        sc = builder()
        scenarios.append(sc)
        print(f"    {'PASS' if sc.passed else 'FAIL'} ({sc.elapsed_seconds:.2f}s)")
    for sc in scenario_c():
        scenarios.append(sc)
        print(f"  scenario {sc.sid}: {'PASS' if sc.passed else 'FAIL'}")

    write_reports(scenarios, _environment_meta())

    print()
    print(f"{'scene':<6}{'status':<8}checks")
    for sc in scenarios:
        n_ok = sum(1 for c in sc.checks if c["ok"])
        print(f"{sc.sid:<6}{sc.to_dict()['status']:<8}{n_ok}/{len(sc.checks)}")
    all_pass = all(sc.passed for sc in scenarios)
    print()
    print(f"OVERALL: {'PASS' if all_pass else 'FAIL'}")
    print(f"report: {SELFCHECK_MD}")
    print(f"json  : {RESULTS_JSON}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
