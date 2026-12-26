"""GrabTube desktop entry point for PyInstaller."""
from __future__ import annotations

import os
import sys

# Ensure the backend package is importable when frozen
if getattr(sys, "frozen", False):
    bundle_dir = sys._MEIPASS
    os.chdir(bundle_dir)
    sys.path.insert(0, bundle_dir)

from backend.app.desktop import main

if __name__ == "__main__":
    main()