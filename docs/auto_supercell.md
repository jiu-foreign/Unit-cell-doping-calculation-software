# Automatic supercell selection (concentration-driven mode)

CellDopeEnum supports two distinct workflows:

1. **Manual** — you fix the supercell `NA NB NC` and the number of dopant atoms. The engine only
   enumerates configurations within that cell.
2. **Automatic** — you provide only dopant element(s) and target concentration(s) in at% (relative to
   the substitutable sublattice). The engine searches integer diagonal supercells and chooses a
   scientifically sensible one.

```powershell
# Manual
python run_enum.py --structure examples/ICSD-18151-Sr3SiO5.cif ^
  --supercell 1 3 2 --dopant Eu3+=1 --dopant Ba2+=8 --out runs/manual

# Automatic
python run_enum.py --structure examples/input_synthetic --dopant Eu3+=6.25at% --out runs/auto_sr
python run_enum.py --structure plugins/yag/host.cif --dopant Ce3+=5at% ^
  --compensation none --out runs/auto_yag
```

## Selection rule

1. Candidate supercells are integer diagonal expansions `NA × NB × NC` within:
   - `--auto-max-cells` (default 20 unit cells),
   - `--auto-max-sites` (default 600 substitutable sites),
   - per-axis multiplier ≤ 6.
2. For each candidate, target at% is converted to integer counts, then the plugin's valence /
   compensation model is applied (`plan_occupancies`). The reported actual concentration therefore
   already includes neutralization adjustments such as promoting to an even Eu count for
   `2 Eu³⁺ : 1 V_Sr`.
3. The maximum absolute deviation from the target is computed. Among candidates satisfying
   `|actual − target| ≤ --concentration-tolerance` (default `0.05 at%`), the engine selects:
   - fewest unit cells first,
   - then smallest concentration error,
   - then lowest anisotropy (`max(NA,NB,NC)/min(...)`),
   - then lexicographic order.
4. If no candidate satisfies the tolerance, the run fails with `AUTOCELL_TOLERANCE` and reports the
   best achievable concentration. A composition outside tolerance is never emitted silently.
5. Auto mode only chooses the supercell. Enumeration and truncation are unchanged; very large spaces
   still fall back to the deterministic class-occupancy skeleton and are labelled as non-exhaustive.

## Parameters

| Option | Default | Meaning |
|---|---|---|
| `--supercell NA NB NC` | — | Manual supercell; mutually exclusive with auto mode |
| `--auto-supercell` | off | Force auto mode; also enabled implicitly when at% is given and no supercell is specified |
| `--concentration-tolerance` | `0.05` | Allowed absolute deviation in at%; `0` requires exact composition |
| `--auto-max-cells` | `20` | Maximum number of host unit cells searched |
| `--auto-max-sites` | `600` | Maximum number of substitutable sites searched |

## Reported results

Auto runs write a dedicated section in `report.md` and a `supercell_selection` object in
`summary.json`:

```json
{
  "mode": "auto",
  "target_atpct": {"Eu": 6.25},
  "tolerance_atpct": 0.05,
  "chosen": {
    "supercell": [2, 2, 2],
    "unit_cells": 8,
    "n_sub_sites": 96,
    "counts": {"Eu": 6},
    "vacancies": 3,
    "actual_atpct": {"Eu": 6.25},
    "max_error_atpct": 0.0
  },
  "candidates": ["..."]
}
```

## Worked examples

| Host / dopant | Target | Chosen supercell | Sites | Counts | Actual | Error |
|---|---|---|---|---|---|---|
| Sr₃SiO₅ + Eu³⁺ (vacancy) | 6.25 at% | 2×2×2 | 96 | Eu 6 + V 3 | 6.2500 at% | 0 |
| Sr₃SiO₅ + Eu³⁺ (Li) | 6.25 at% | 1×2×2 | 48 | Eu 3 + Li 3 | 6.2500 at% | 0 |
| YAG + Ce³⁺ (none) | 5 at% | 1×1×5 | 120 | Ce 6 | 5.0000 at% | 0 |

The engine also fails correctly for impossible requests (e.g. YAG 0.1 at% Ce³⁺ with tolerance
0.01 at%: `AUTOCELL_TOLERANCE`).

## Scientific notes

- Concentration is defined relative to the substitutable sublattice, not all atoms.
- Auto mode guarantees integer counts, charge neutrality (under the chosen compensation scheme), and
  a reported concentration deviation; it does not add DFT relaxation.
- The tolerance is a modelling choice. For publication-quality comparisons, use exact compositions
  (`--concentration-tolerance 0`) or report the achieved concentration and deviation explicitly.
