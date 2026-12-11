# CellDopeEnum

**Cell-plugin based, symmetry-enumerated doping configuration generator for crystalline materials.**

[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-65%20passed-brightgreen)](tests/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Offline](https://img.shields.io/badge/network-not%20required-success)](#scientific-scope--limitations)

CellDopeEnum reads an undoped crystal structure (`.cif` or Materials Studio `.xsd`), matches it to a
**concrete-cell plugin**, classifies the substitutable sublattice, builds a supercell, and enumerates
all symmetry-inequivalent doping configurations for a given composition and charge-compensation
scheme. It supports two different workflows: **manual supercell + dopant counts**, or **dopant
concentrations only — let the program choose a scientifically sensible supercell**.

The kernel is material-agnostic. All material-specific rules (host structure, substitutable
sublattice, site-classification thresholds, formal valences, compensation schemes, report text) live
in plugin directories under `plugins/<id>/`.

> This is a structure-generation tool. It does **not** predict or guarantee that configurations
> differ in band gap, luminescence, or formation energy. Property differences must be validated by
> DFT or experiment.

## Highlights

- **Concrete-cell plugins** — one cell = one plugin (`plugin.toml` + `host.cif`); built-ins for
  **Sr₃SiO₅** (P4/ncc) and **YAG:Y₃Al₅O₁₂** (Ia-3d).
- **Two supercell workflows** — fully explicit manual mode, or concentration-driven auto mode.
- **Exact orbit enumeration** — canonical signatures and Burnside counting over
  `host space group × supercell translations`; deterministic fingerprint merging.
- **Charge-aware** — Kröger–Vink effective-charge model, host-site vacancies, Li/Na/K compensation,
  or explicit geometry-only neutral/non-neutral models.
- **Deterministic representative sets** — class-occupancy skeletons when the full space is enormous;
  each vector can emit up to 3 structures (`--skeleton-variants`), and reports clearly mark
  non-exhaustive runs.
- **Materials Studio labels** — XSD structures carry ElementSymbol annotations for every atom, so
  dopants show Ce/Eu/Ba symbols directly when opened in Materials Studio.
- **Desktop + CLI** — native Tkinter GUI and a scriptable CLI producing identical results.
- **Offline and self-contained** — no network, no AI service, no Materials Studio COM dependency.

## Two supercell workflows

### A. Manual: choose the supercell and dopant counts

```powershell
python run_enum.py --structure examples/ICSD-18151-Sr3SiO5.cif ^
  --supercell 1 3 2 --dopant Eu3+=1 --dopant Ba2+=8 --out runs/manual
```

### B. Automatic: give only concentrations, let the program expand

```powershell
# Sr3SiO5: 6.25 at% Eu3+ with host-site vacancy compensation
# -> chooses 2x2x2 (96 Sr sites, 6 Eu + 3 V_Sr, actual 6.25 at%, error 0)
python run_enum.py --structure examples/input_synthetic --dopant Eu3+=6.25at% --out runs/auto_sr

# YAG: 5 at% Ce3+ (isovalent on Y3+, no compensation)
# -> chooses 1x1x5 (120 Y sites, 6 Ce, actual 5.0 at%, error 0)
python run_enum.py --structure plugins/yag/host.cif --dopant Ce3+=5at% ^
  --compensation none --out runs/auto_yag
```

Auto mode searches integer diagonal supercells, converts each target at% to integer counts, checks
the charge-compensation plan, and selects the **smallest supercell whose actual concentration is
within `--concentration-tolerance`** (default `0.05 at%`; set `0` to require exactness). It never
silently emits a composition outside tolerance: if no candidate qualifies, it fails with
`AUTOCELL_TOLERANCE` and reports the best achievable concentration.

## Built-in plugins

| Plugin | Host | Space group | Substituted site | Typical use |
|---|---|---|---|---|
| [`sr3sio5`](plugins/sr3sio5/) | Sr₃SiO₅ | P4/ncc (#130) | Sr (8f / 4c) | Eu³⁺/Ba²⁺ on Sr; vacancy or Li/Na/K compensation |
| [`yag`](plugins/yag/) | Y₃Al₅O₁₂ | Ia-3d (#230) | Y (24c) | Ce³⁺/Eu³⁺ on Y (isovalent, no compensation) |

```powershell
python run_enum.py --list-plugins
python run_enum.py --structure plugins/yag/host.cif --plugin yag --dopant Ce3+=2 ...
```

See **[docs/plugins.md](docs/plugins.md)** for the full `plugin.toml` schema and how to add a new
concrete cell.

## Installation

Requires **Python 3.11+** and no network at run time.

```powershell
git clone https://github.com/jiu-foreign/Unit-cell-doping-calculation-software.git
cd CellDopeEnum
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python run_enum.py --list-plugins
```

Dependencies: `numpy`, `pymatgen`, `spglib`.

### Desktop application

```powershell
python run_desktop.py           # or double-click start_desktop.bat on Windows
```

The GUI needs Tkinter (bundled with the official Windows/macOS Python; on Debian/Ubuntu install
`python3-tk`). Prebuilt Windows portable executables are distributed via GitHub **Releases**; binaries
are intentionally not committed to the repository.

## CLI cheatsheet

| Task | Command |
|---|---|
| List plugins | `python run_enum.py --list-plugins` |
| Manual supercell + counts | `--supercell 1 3 2 --dopant Eu3+=1 --dopant Ba2+=8` |
| Concentration auto-supercell | `--dopant Eu3+=6.25at%` (omit `--supercell`) |
| Force auto mode | `--auto-supercell` |
| Concentration tolerance | `--concentration-tolerance 0.0` (exact) |
| Search bounds | `--auto-max-cells 20 --auto-max-sites 600` |
| Charge compensation | `--compensation vacancy` / `Li` / `Na` / `K` / `none` |
| Force a plugin | `--plugin yag` |
| Allow non-neutral geometry | `--geometry-only` |
| Truncation strategy | `--truncation-strategy auto` / `prefix` / `class-skeleton` |
| Skeleton structures per class vector | `--skeleton-variants 3` (1 = old one-per-vector behaviour) |

Run `python run_enum.py --help` for all options. Full manual: **[docs/cli_usage.md](docs/cli_usage.md)**.

## Outputs

Each run creates a self-documenting directory:

```
runs/<run>/
  report.md               # Chinese report: host, site classes, supercell choice, charge, enumeration
  configurations.csv      # one row per configuration: formula, space group, occupancy, distances, ...
  structures/             # CIF / XSD / POSCAR; XSD atoms carry ElementSymbol labels
  summary.json            # machine-readable summary incl. supercell_selection for auto mode
  run.log
```

For auto-supercell runs, `summary.json → supercell_selection` and `report.md → "超胞自动选择"`
contain the target vs. actual concentrations, error, chosen supercell, candidate table, and the
deterministic selection rule.

## Project layout

```
CellDopeEnum/
  dopenum/            # material-agnostic kernel: model, symmetry, enumeration, charge, output
    autocell.py       # concentration-driven supercell search
    plugins.py        # plugin loader / matcher
  desktop/            # Tkinter desktop GUI (validation, runner, summary)
  webapp/             # optional legacy local web UI
  plugins/
    sr3sio5/          # plugin.toml + host.cif
    yag/
  examples/           # undoped test structures
  tests/              # pytest: kernel, plugins, auto-supercell, desktop (real engine)
  docs/               # algorithm, CLI, desktop, plugins, auto-supercell, validation
  packaging/          # PyInstaller build scripts for Windows portable releases
  run_enum.py         # CLI entry point
  run_desktop.py      # desktop entry point
  run_selfcheck.py    # black-box self-check
```

## Testing

```powershell
pip install -r requirements-dev.txt
python -m pytest tests -q
```

The suite covers host validation, plugin contracts, site classification, symmetry/orbit enumeration,
charge compensation, fingerprint merging, automatic supercell selection, CLI integration, and GUI
end-to-end runs with the real engine. See **[docs/validation.md](docs/validation.md)** for the
current test/self-check snapshot.

## Documentation

| Document | Contents |
|---|---|
| [docs/plugins.md](docs/plugins.md) | Plugin format, matching rules, adding a new cell |
| [docs/algorithm.md](docs/algorithm.md) | Symmetry groups, canonical signatures, Burnside counting, truncation |
| [docs/cli_usage.md](docs/cli_usage.md) | Full CLI reference, error codes, CSV columns |
| [docs/desktop_usage.md](docs/desktop_usage.md) | Desktop UI, portable builds, troubleshooting |
| [docs/auto_supercell.md](docs/auto_supercell.md) | Concentration-driven supercell selection |
| [docs/validation.md](docs/validation.md) | Test scenarios and validation results |
| [docs/publishing.md](docs/publishing.md) | How to publish this repository and release binaries |

## Scientific scope & limitations

- Configurations are **unrelaxed substitutional structures**; no DFT relaxation is performed.
- Formal oxidation states are a modelling assumption and are **not written into structure files**.
- In auto mode, concentration is defined relative to the **substitutable sublattice** (Sr in
  Sr₃SiO₅, Y in YAG), not all atoms. The actual achieved concentration and deviation are always
  reported; choose `--concentration-tolerance 0` for exact compositions.
- Symmetry inequivalence is a necessary proxy for structural difference, **not** a guarantee of
  property difference.
- For very large configuration spaces the engine uses deterministic class-occupancy skeletons;
  these are representative sets, not full enumeration and not uniform random sampling.
- `.xsd` output follows the Materials Studio XML container format but has not been validated in every
  Materials Studio release; use `.cif` if import fails.
- Host structures derived from experimental databases (e.g. ICSD) remain subject to the original
  database's terms of use. Verify redistribution rights before publishing derived structures.

## Citation

If you use CellDopeEnum in academic work, cite the repository (see [CITATION.cff](CITATION.cff)):

```bibtex
@software{celldopeenum2026,
  title  = {CellDopeEnum: cell-plugin based symmetry-enumerated doping configuration generator},
  author = {CellDopeEnum contributors},
  year   = {2026},
  version = {1.3.0},
  url    = {https://github.com/jiu-foreign/Unit-cell-doping-calculation-software}
}
```

## License

[MIT](LICENSE) © 2026 CellDopeEnum contributors.

Third-party dependencies retain their own licenses; see [THIRD_PARTY.md](THIRD_PARTY.md).
