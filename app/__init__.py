"""MediaConverter - a desktop audio/video/image conversion toolbox."""

import os
import sys

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

__version__ = "0.1.2"
