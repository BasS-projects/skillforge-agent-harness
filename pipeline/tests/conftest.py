"""Pytest config: make `pipeline` importable when running from the project root.

The repo's pyproject.toml only adds `km-exporter/` to sys.path, so we add
`pipeline/` here so `import link_reader` works inside `tests/`.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PIPELINE_DIR = Path(__file__).resolve().parent.parent
if str(_PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(_PIPELINE_DIR))
