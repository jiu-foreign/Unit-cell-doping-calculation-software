# Changelog

All notable changes to CellDopeEnum are documented here. The project follows semantic versioning.

## [1.3.0] — 2026-12-11

### Added

- `class-skeleton` emits up to `--skeleton-variants N` structures per class-occupancy vector
  (default 3; 1 = old one-per-vector behaviour). Raw/Burnside totals, charge and fingerprints
  are unchanged.
- XSD output embeds `AnnotationProperty Values="ElementSymbol"` for every atom, matching the
  Materials Studio Label → ElementSymbol display.
- GUI advanced option “类骨架每向量结构数” and per-atom XSD label test.

## [1.2.0] — 2026-12-04

### Added

- **Concentration-driven automatic supercell selection** (`--auto-supercell`): provide only dopant
  elements and at% concentrations, and the engine selects the smallest integer diagonal supercell
  that achieves the target within a configurable tolerance.
- `--concentration-tolerance`, `--auto-max-cells`, `--auto-max-sites`.
- `supercell_selection` in `summary.json` and a “超胞自动选择” section in `report.md` with target vs.
  actual concentrations, deviation, candidate table and selection rule.
- Desktop checkbox **“按输入浓度自动扩胞”**, which disables the manual a/b/c entries.
- New error codes: `AUTOCELL_NO_CONCENTRATION`, `AUTOCELL_CONFLICT`, `AUTOCELL_TOLERANCE`,
  `AUTOCELL_NO_CANDIDATE`.
- Tests for automatic supercell selection and desktop auto-mode end-to-end runs.
- GitHub-ready repository layout, documentation, CI workflow and templates.

## [1.1.0] — 2026-12-04

### Added

- Cell-plugin architecture: one concrete crystal cell per plugin directory (`plugin.toml` +
  `host.cif`).
- Built-in `sr3sio5` and `yag` plugins, plugin discovery/matching, `--plugin` and `--list-plugins`.
- Generic host validation, site classification, charge model and output/report generation driven by
  plugin metadata.
- Plugin contract and CLI tests; desktop support for YAG structures.
- Portable packaging now includes the `plugins/` directory.

### Changed

- Product renamed from the Sr3SiO5-specific tool to **CellDopeEnum** (cell-plugin based doping
  configuration generator).

## [1.0.0] — 2026-12-03

### Added

- Initial Windows desktop application and CLI for Sr₃SiO₅ doping-configuration enumeration.
- Symmetry enumeration with canonical signatures and Burnside counting.
- Vacancy / Li / Na / K charge-compensation schemes; deterministic class-occupancy skeleton for
  huge configuration spaces.
- CIF / XSD / POSCAR output, CSV fingerprints, Chinese report, summary JSON.
- Three-round delivery testing and black-box self-check.
