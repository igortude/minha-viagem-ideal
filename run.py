#!/usr/bin/env python3
"""Atalho para iniciar o app: python3 run.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from server import main  # noqa: E402

if __name__ == "__main__":
    main()
