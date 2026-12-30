"""Entry script used for PyInstaller packaging (also runnable directly)."""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(ROOT, "app")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if APP not in sys.path:
    sys.path.insert(0, APP)

from app.main import main  # noqa: E402

if __name__ == "__main__":
    main()
