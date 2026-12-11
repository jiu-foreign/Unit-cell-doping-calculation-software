"""Stub enumeration engine used only by the desktop test-suite.

This mimics the real ``run_enum.py`` CLI contract without any scientific work,
so the GUI can be tested quickly and deterministically.  It is *never* used by
the shipping application.

Behaviour switches (from the structure file content or environment variables):

* ``STUB_FAIL``    -> summary.json with status "error" (code DOPANT_RATIO), exit 2
* ``STUB_CRASH``   -> no summary.json at all, traceback-ish stderr, exit 1
* ``STUB_TRUNCATE``-> successful summary with ``stats.truncated = true``
* ``STUB_ENGINE_DELAY`` (env) -> seconds to sleep after writing outputs
* otherwise        -> complete valid summary + dummy files, exit 0

The stub writes ``summary.json``, ``run.log``, ``configurations.csv``,
``report.md`` and ``structures/conf_XXXX.{cif,xsd,poscar}``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


def _write_summary(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Stub desktop engine (tests only)")
    parser.add_argument("--structure", required=True)
    parser.add_argument("--supercell", nargs=3, type=int, required=True)
    parser.add_argument("--dopant", action="append", default=[])
    parser.add_argument("--compensation", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--json-summary", required=True)
    parser.add_argument("--max-output", type=int, default=None)
    parser.add_argument("--skeleton-variants", type=int, default=None)
    parser.add_argument("--max-combinations", type=float, default=None)
    parser.add_argument("--symprec", type=float, default=None)
    parser.add_argument("--cn-cutoff", type=float, default=None)
    parser.add_argument("--formats", default="cif,xsd,poscar")
    parser.add_argument("--jobs", type=int, default=None)
    parser.add_argument("--geometry-only", action="store_true")
    parser.add_argument("--allow-sr2sio4", action="store_true")
    parser.add_argument("--allow-extra", action="store_true")
    parser.add_argument("--strict-fingerprints", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    return parser


def _error_summary(code: str, message: str, out: Path) -> dict:
    return {
        "status": "error",
        "error": {"code": code, "message": message},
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
        "elapsed_seconds": 0.05,
    }


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    struct = Path(args.structure)
    out = Path(args.out)
    summary_path = Path(args.json_summary)
    out.mkdir(parents=True, exist_ok=True)

    text = ""
    if struct.is_file():
        try:
            text = struct.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
    mode = os.environ.get("STUB_MODE", "")

    if not struct.exists():
        message = f"structure not found: {struct}"
        (out / "run.log").write_text(message + "\n", encoding="utf-8")
        print(message, file=sys.stderr, flush=True)
        _write_summary(summary_path, _error_summary("INPUT_NOT_FOUND", message, out))
        return 2

    if "STUB_FAIL" in text or mode == "fail":
        message = "stub engine: simulated input error (STUB_FAIL)"
        (out / "run.log").write_text(message + "\n", encoding="utf-8")
        print(message, file=sys.stderr, flush=True)
        _write_summary(summary_path, _error_summary("DOPANT_RATIO", message, out))
        return 2

    if "STUB_CRASH" in text or mode == "crash":
        print("stub engine: simulated crash before writing summary", file=sys.stderr, flush=True)
        print("Traceback (simulated): boom", file=sys.stderr, flush=True)
        return 1

    truncated = "STUB_TRUNCATE" in text or mode == "truncate"

    lines = [
        "stub engine start",
        f"structure={struct}",
        f"supercell={args.supercell}",
        f"dopants={args.dopant}",
        f"compensation={args.compensation}",
        f"max_output={args.max_output} max_combinations={args.max_combinations}",
        f"formats={args.formats} symprec={args.symprec} cn_cutoff={args.cn_cutoff}",
        f"jobs={args.jobs} geometry_only={args.geometry_only}",
        f"allow_sr2sio4={args.allow_sr2sio4} allow_extra={args.allow_extra}",
        f"overwrite={args.overwrite}",
        "classified 2 Sr site classes",
        "enumerated 2 configurations",
        "stub engine done",
    ]
    (out / "run.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for line in lines:
        print(line, flush=True)

    formats = [item.strip() for item in str(args.formats or "cif").split(",") if item.strip()]
    structures_dir = out / "structures"
    structures_dir.mkdir(exist_ok=True)
    configs = []
    for index, formula in enumerate(("Sr3SiO5", "Sr3SiO5"), start=1):
        stem = f"conf_{index:04d}"
        file_list = []
        for token in formats:
            suffix = ".poscar" if token == "poscar" else f".{token}"
            target = structures_dir / f"{stem}{suffix}"
            target.write_text(
                "data_stub\n_cell_length_a 5.0\n" if token == "cif" else "<stub/>\n",
                encoding="utf-8",
            )
            file_list.append(f"structures/{stem}{suffix}")
        configs.append(
            {
                "id": index,
                "signature_short": f"sig{index:04d}",
                "degeneracy": index,
                "formula": formula,
                "spacegroup": "P1",
                "spacegroup_number": 1,
                "net_charge": 0,
                "files": file_list,
                "occupancy_by_class": {"C1": {"Eu": 1}, "C2": {"Ba": 1}},
            }
        )

    (out / "configurations.csv").write_text(
        "id,signature,degeneracy,formula\n1,sig0001,1,Sr3SiO5\n2,sig0002,2,Sr3SiO5\n",
        encoding="utf-8",
    )
    (out / "report.md").write_text(
        "# Stub report\n\nThis dummy report is written by the desktop test stub.\n",
        encoding="utf-8",
    )

    requested = list(args.dopant)
    summary = {
        "status": "ok",
        "error": None,
        "run_dir": str(out),
        "command": " ".join(sys.argv),
        "input": {
            "structure": str(struct),
            "supercell": list(args.supercell),
            "host": "Sr3SiO5",
            "formula": "Sr3SiO5",
            "spacegroup": "P n m a",
            "it_number": 62,
            "n_atoms": 36,
            "n_asymmetric_atoms": 12,
            "expanded_from_asymmetric": False,
            "n_sr_parent": 12,
            "n_sr_supercell": 12
            * int(args.supercell[0])
            * int(args.supercell[1])
            * int(args.supercell[2]),
            "supercell_atoms": 36,
            "lattice": [7.127, 7.127, 10.838],
            "angles": [90.0, 90.0, 90.0],
        },
        "doping": {
            "compensation": args.compensation,
            "requested": requested,
            "counts": {"Eu": 2},
            "compensator": None,
            "compensator_count": 0,
            "vacancies": 1,
            "net_charge": 0,
            "messages": ["stub message"],
        },
        "stats": {
            "raw_combinations": 66,
            "unique_configurations": 3,
            "enumerated": 2 if truncated else 3,
            "output_rows": 2,
            "merged_fingerprint_groups": 0,
            "merged_removed": 0,
            "truncated": truncated,
            "max_output": args.max_output or 0,
            "max_combinations": args.max_combinations or 1e7,
            "sum_degeneracy_enumerated": 3,
            "degeneracy_min": 1,
            "degeneracy_max": 2,
            "degeneracy_histogram": {"1": 1, "2": 2},
        },
        "classes": [
            {
                "id": 1,
                "wyckoff": "4c",
                "multiplicity": 4,
                "cn": 9,
                "mean_bond": 2.7123,
                "min_bond": 2.55,
                "max_bond": 2.95,
            },
            {
                "id": 2,
                "wyckoff": "8d",
                "multiplicity": 8,
                "cn": 8,
                "mean_bond": 2.6611,
                "min_bond": 2.52,
                "max_bond": 2.88,
            },
        ],
        "configs": configs,
        "warnings": ["stub warning: only used by tests"],
        "report": "report.md",
        "csv": "configurations.csv",
        "log": "run.log",
        "elapsed_seconds": 0.42,
    }
    _write_summary(summary_path, summary)
    if summary_path != out / "summary.json":
        _write_summary(out / "summary.json", summary)

    try:
        delay = float(os.environ.get("STUB_ENGINE_DELAY", "0"))
    except ValueError:
        delay = 0.0
    if delay > 0:
        time.sleep(delay)
    return 0


if __name__ == "__main__":
    sys.exit(main())
