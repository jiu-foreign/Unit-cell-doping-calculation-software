"""Native Tkinter desktop front-end for the CellDopeEnum doping enumerator.

The desktop package is intentionally self-contained: it only uses the Python
standard library (``tkinter``) at import time and never imports the scientific
engine packages (``numpy`` / ``pymatgen`` / ``spglib`` / ``dopenum``).  The
engine runs in a separate subprocess so a failure, missing dependency or crash
inside the engine can never take the GUI down with it.

Entry point: ``run_desktop.py`` in the project root.
"""

from __future__ import annotations

__version__ = "1.3.0"
__all__ = ["__version__"]
