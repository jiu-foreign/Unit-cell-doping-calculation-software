#!/usr/bin/env python
"""Single entry point for the CellDopeEnum doping-configuration enumerator.

Usage (one command):
    python run_enum.py --structure <undoped.xsd-or-dir> --supercell 1 1 1 \
        --dopant Eu3+=2 --out runs/demo
"""

from __future__ import annotations

import sys

from dopenum.cli import main

if __name__ == "__main__":
    sys.exit(main())
