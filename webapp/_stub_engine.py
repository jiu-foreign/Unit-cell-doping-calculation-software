"""Stub engine used only by the Web UI test-suite.

It mimics the CLI contract of ``run_enum.py`` without doing any real work so
that the Flask UI can be tested independently of the scientific engine.

Special markers placed in the *structure file content* switch behaviour:

* ``STUB_FAIL``   -> summary.json with status "error", exit code 2
* ``STUB_CRASH``  -> no summary.json at all, stderr text, exit code 1
* otherwise       -> a complete valid summary.json plus dummy outputs, exit 0
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _write_summary(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Stub enumeration engine (tests only)")
    ap.add_argument("--structure", required=True)
    ap.add_argument("--supercell", nargs=3, type=int, required=True)
    ap.add_argument("--dopant", action="append", default=[])
    ap.add_argument("--compensation", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--json-summary", required=True)
    ap.add_argument("--max-output", type=int, default=None)
    ap.add_argument("--max-combinations", type=float, default=None)
    ap.add_argument("--symprec", type=float, default=None)
    ap.add_argument("--formats", default="cif,xsd")
    ap.add_argument("--cn-cutoff", type=float, default=None)
    ap.add_argument("--geometry-only", action="store_true")
    ap.add_argument("--allow-sr2sio4", action="store_true")
    ap.add_argument("--allow-extra", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    struct = Path(args.structure)
    out = Path(args.out)
    summary_path = Path(args.json_summary)
    out.mkdir(parents=True, exist_ok=True)

    if not struct.exists():
        msg = f"structure not found: {struct}"
        (out / "run.log").write_text(msg + "\n", encoding="utf-8")
        print(msg, file=sys.stderr)
        _write_summary(
            summary_path,
            {
                "status": "error",
                "error": {"code": "INPUT_NOT_FOUND", "message": msg},
                "run_dir": str(out),
                "input": {},
                "doping": {},
                "stats": {},
                "classes": [],
                "configs": [],
                "warnings": [],
                "report": None,
                "csv": None,
                "log": "run.log",
            },
        )
        return 2

    text = ""
    try:
        if struct.is_file():
            text = struct.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""

    if "STUB_FAIL" in text:
        msg = "stub engine: simulated input error (STUB_FAIL)"
        (out / "run.log").write_text(msg + "\n", encoding="utf-8")
        print(msg, file=sys.stderr, flush=True)
        _write_summary(
            summary_path,
            {
                "status": "error",
                "error": {"code": "DOPANT_RATIO", "message": msg},
                "run_dir": str(out),
                "input": {},
                "doping": {},
                "stats": {},
                "classes": [],
                "configs": [],
                "warnings": [],
                "report": None,
                "csv": None,
                "log": "run.log",
            },
        )
        return 2

    if "STUB_CRASH" in text:
        print("stub engine: simulated crash before writing summary", file=sys.stderr, flush=True)
        print("Traceback (simulated): boom", file=sys.stderr, flush=True)
        return 1

    # ---- normal success path ------------------------------------------------
    log = out / "run.log"
    lines = [
        "stub engine start",
        f"structure={struct}",
        f"supercell={args.supercell}",
        f"dopants={args.dopant}",
        f"compensation={args.compensation}",
        f"max_output={args.max_output} max_combinations={args.max_combinations}",
        f"formats={args.formats} symprec={args.symprec} cn_cutoff={args.cn_cutoff}",
        f"geometry_only={args.geometry_only} allow_sr2sio4={args.allow_sr2sio4} allow_extra={args.allow_extra}",
        "classified 2 Sr site classes",
        "enumerated 2 configurations",
        "stub engine done",
    ]
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for line in lines:
        print(line, flush=True)

    struct_dir = out / "structures"
    struct_dir.mkdir(exist_ok=True)
    configs = []
    for i, formula in enumerate(("Sr3SiO5", "Sr3SiO5"), start=1):
        name = f"conf_{i:04d}"
        (struct_dir / f"{name}.cif").write_text(
            "data_stub\n_cell_length_a 5.0\n", encoding="utf-8"
        )
        (struct_dir / f"{name}.xsd").write_text(
            "<?xml version=\"1.0\"?><stub/>\n", encoding="utf-8"
        )
        (struct_dir / f"{name}.poscar").write_text(
            "stub poscar\n1.0\n", encoding="utf-8"
        )
        configs.append(
            {
                "id": i,
                "signature_short": f"sig{i:04d}",
                "degeneracy": i,
                "formula": formula,
                "spacegroup": "P1",
                "spacegroup_number": 1,
                "net_charge": 0.0,
                "files": {
                    "cif": f"structures/{name}.cif",
                    "xsd": f"structures/{name}.xsd",
                    "poscar": f"structures/{name}.poscar",
                },
                "occupancy_by_class": {"C1": {"Eu": 1}, "C2": {"Ba": 1}},
            }
        )

    csv_path = out / "configurations.csv"
    csv_path.write_text(
        "id,signature,degeneracy,formula\n1,sig0001,1,Sr3SiO5\n2,sig0002,2,Sr3SiO5\n",
        encoding="utf-8",
    )
    report_path = out / "report.md"
    report_path.write_text(
        "# Stub report\n\nThis is a dummy report written by the Web UI test stub.\n",
        encoding="utf-8",
    )

    summary = {
        "status": "ok",
        "error": None,
        "run_dir": str(out),
        "input": {
            "structure": str(struct),
            "supercell": list(args.supercell),
            "host": "Sr3SiO5",
            "spacegroup": "P n m a",
            "it_number": 62,
            "n_sr_parent": 12,
        },
        "doping": {
            "compensation": args.compensation,
            "requested": args.dopant,
            "counts": {"Eu": 2},
            "vacancies": 1,
            "net_charge": 0.0,
            "messages": ["stub message"],
        },
        "stats": {
            "raw_combinations": 12,
            "unique_configurations": 2,
            "enumerated": 2,
            "truncated": False,
            "max_output": args.max_output,
            "degeneracy_min": 1,
            "degeneracy_max": 2,
            "sum_degeneracy_enumerated": 3,
        },
        "classes": [
            {
                "id": "C1",
                "wyckoff": "4c",
                "multiplicity": 4,
                "cn": 9,
                "mean_bond": 2.71,
                "min_bond": 2.55,
                "max_bond": 2.95,
            },
            {
                "id": "C2",
                "wyckoff": "8d",
                "multiplicity": 8,
                "cn": 8,
                "mean_bond": 2.66,
                "min_bond": 2.52,
                "max_bond": 2.88,
            },
        ],
        "configs": configs,
        "warnings": ["stub warning: 仅用于测试"],
        "report": "report.md",
        "csv": "configurations.csv",
        "log": "run.log",
    }
    _write_summary(summary_path, summary)
    # Optional artificial delay so tests can observe the running state.
    import os
    import time

    try:
        delay = float(os.environ.get("STUB_ENGINE_DELAY", "0"))
    except ValueError:
        delay = 0.0
    if delay > 0:
        time.sleep(delay)
    return 0


if __name__ == "__main__":
    sys.exit(main())
