# Third-party software

CellDopeEnum depends on the following open-source packages. They are installed from PyPI and are not
vendored in this repository.

| Package | Purpose | License |
|---|---|---|
| [numpy](https://numpy.org/) | numerical arrays and linear algebra | BSD-3-Clause |
| [pymatgen](https://pymatgen.org/) | crystal structures, CIF/VASP I/O, symmetry utilities | MIT |
| [spglib](https://spglib.github.io/spglib/) | space-group and symmetry detection | BSD-3-Clause |
| [pytest](https://pytest.org/) (dev) | test runner | MIT |
| [PyInstaller](https://pyinstaller.org/) (optional, packaging) | Windows executable builds | GPL-2.0-or-later with bootloader exception |

Python and Tkinter are distributed under the Python Software Foundation License.

Material structures derived from experimental databases remain subject to the terms of the original
database; verify redistribution rights before publishing derived `.cif` files.
