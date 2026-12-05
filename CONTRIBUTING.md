# Contributing to CellDopeEnum

Thanks for your interest. This project is a scientific structure-generation tool; correctness,
reproducibility and clear documentation matter more than feature count.

## Development setup

```powershell
git clone https://github.com/jiu-foreign/Unit-cell-doping-calculation-software.git
cd CellDopeEnum
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest tests -q
```

On Linux, install Tkinter for the desktop tests: `sudo apt-get install python3-tk` and run GUI tests
under `xvfb-run -a python -m pytest tests -q`.

## What to work on

- Bug reports with a minimal input structure (or a synthetic reproduction) and exact command line.
- New concrete-cell plugins (see `docs/plugins.md`). A plugin PR should include:
  - `plugins/<id>/plugin.toml` and `host.cif`;
  - site-class expectations (`wyckoff`, multiplicity, CN) verified with spglib;
  - a test that the host matches the manifest and that a small doping run succeeds;
  - documentation of the sublattice, valences and allowed compensation schemes.
- Documentation improvements, especially limitations and scientific caveats.

## Code style

- Python 3.11+, standard library where practical; no new heavy dependencies without discussion.
- Keep the kernel material-agnostic: element names and material-specific thresholds belong in
  `plugins/<id>/plugin.toml`, not in `dopenum/`.
- Deterministic behaviour only: no random sampling in enumeration or representative selection.
- Run `python -m pytest tests -q` before opening a pull request. Add tests for new behaviour.

## Data and licensing

- Do not commit large generated outputs, `runs/`, build artifacts or portable executables. Attach
  binaries to GitHub Releases instead.
- Experimental structures (e.g. ICSD-derived CIFs) must be redistributable. If unsure, replace them
  with synthetic structures or document the source and terms.

## Pull requests

- Keep changes focused; describe the scientific motivation and the exact commands used for
  validation.
- Update `CHANGELOG.md` for user-visible changes.
- By contributing, you agree that your contributions are licensed under the MIT License.
