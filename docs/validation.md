# Validation snapshot

This page summarizes the automated checks shipped with the repository. Exact counts may change as
tests are added; run the suite locally for the current result.

```powershell
pip install -r requirements-dev.txt
python -m pytest tests -q
```

## Current snapshot (v1.3.0)

- **65 tests passed** (`pytest tests`).
- **9/9 self-check scenarios passed** (`python run_selfcheck.py`, black-box CLI checks).
- Validation covered:
  - host identification and stoichiometry errors (`EXTRA_ELEMENTS`, `STOICHIOMETRY`,
    `HOST_DISABLED` for Sr₂SiO₄, `HOST_CLASSES`);
  - plugin discovery, matching and manifest/host consistency (Sr₃SiO₅, YAG);
  - site classification (Sr 8f/4c; YAG Y 24c, CN 8);
  - charge compensation: vacancy, Li/Na/K, none, non-neutral rejection;
  - symmetry enumeration / canonical signatures / fingerprint merging;
  - automatic supercell selection: exact and tolerance-failure cases;
  - desktop validation, argv construction, real-engine runs (Sr₃SiO₅ user task, YAG:Ce, YAG auto);
  - frozen-executable path handling.

## Representative results

| Scenario | Result |
|---|---|
| Sr₃SiO₅ + 1 Eu³⁺ + 8 Ba²⁺, 1×3×2 | 18 exact geometry-only configurations; 36 Li-neutral configurations |
| YAG + 1 Ce³⁺ | 24 raw combinations → 1 symmetry-unique configuration |
| YAG + 2 Ce³⁺ | 276 raw combinations → 8 symmetry-unique configurations |
| Sr₃SiO₅ + 6.25 at% Eu³⁺ (auto) | 2×2×2, 96 Sr sites, Eu 6 + V 3, actual 6.2500 at% |
| YAG + 5 at% Ce³⁺ (auto) | 1×1×5, 120 Y sites, Ce 6, actual 5.0000 at% |

## Notes

- Desktop end-to-end tests require Tkinter and a working display. On headless Linux use
  `xvfb-run -a python -m pytest tests -q` after installing `python3-tk`.
- The self-check is a black-box test: it invokes `run_enum.py` and inspects `summary.json` and
  generated structures rather than importing engine internals.
- Generated run directories are not committed; reproduce them with the commands above.
