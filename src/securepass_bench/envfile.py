"""Read API keys from a ``.env`` file in the current folder, so each person runs with their own.

Lines are ``NAME=value``; blank lines and ``#`` comments are skipped, and surrounding quotes are
removed. A variable already set in the environment wins over the file. Values are never printed.
"""

from __future__ import annotations

import os
from pathlib import Path


def load_env(path: str | os.PathLike = '.env') -> None:
    file = Path(path)
    if not file.is_file():
        return
    for raw in file.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = line.split('=', 1)
        name = name.strip().removeprefix('export ').strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        if name and value and name not in os.environ:
            os.environ[name] = value
