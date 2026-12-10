"""API key hygiene: check a SecurePass key before use, and keep key text out of anything written or printed."""

from __future__ import annotations

import os
import re
from typing import Iterable, List

SECRET_ENV_VARS = ('AUTESSA_API_KEY', 'DEEPGRAM_API_KEY', 'ASSEMBLYAI_API_KEY', 'AWS_SECRET_ACCESS_KEY',
                   'AWS_SESSION_TOKEN')
MASK = '[redacted]'
_KEY_SHAPE = re.compile(r'[^\s:]+:[^\s:]+')      # <keyId>:<secret>, nothing else


class InvalidKey(ValueError):
    """The key is unusable. The message never contains any part of the key."""


def normalize_api_key(raw: str, var: str = 'AUTESSA_API_KEY') -> str:
    """Strip surrounding whitespace (a pasted trailing newline) and check the key looks like ``<keyId>:<secret>``."""
    key = raw.strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in key):
        raise InvalidKey(f'{var} contains a line break or other control character. Paste the key again as a '
                         f'single line: <keyId>:<secret>.')
    if not _KEY_SHAPE.fullmatch(key):
        raise InvalidKey(f'{var} is not in the form <keyId>:<secret> (no spaces). Copy it again from '
                         f'Settings > API keys.')
    return key


def _variants(value: str) -> List[str]:
    """The ways a secret can show up inside an error message: raw, quoted, and with escapes shown."""
    out = {value}
    out.add(repr(value)[1:-1])
    out.add(repr(value.encode('utf-8', 'replace'))[2:-1])
    out.add(value.strip())
    return [v for v in out if v]


def secrets_in_environment(extra: Iterable[str] = ()) -> List[str]:
    """Every key-like value currently set (whole values and, for ``<keyId>:<secret>``, the secret half)."""
    values: List[str] = []
    for name in (*SECRET_ENV_VARS, *extra):
        raw = os.environ.get(name, '')
        if len(raw.strip()) < 4:
            continue
        pieces = {raw, raw.strip(), *re.split(r'[\r\n]+', raw)}
        for piece in list(pieces):
            if ':' in piece:
                pieces.update(p for p in piece.strip().split(':'))
        for piece in pieces:
            piece = piece.strip()
            if len(piece) >= 4:
                values.extend(_variants(piece))
                values.extend(_variants(piece.split(' ')[-1]) if ' ' in piece else [])
    return sorted(set(values), key=len, reverse=True)      # longest first so a whole key goes before its parts


def redact(text: str, extra_env: Iterable[str] = ()) -> str:
    """``text`` with every key, secret and Authorization header value from the environment masked."""
    if not text:
        return text
    for secret in secrets_in_environment(extra_env):
        text = text.replace(secret, MASK)
    return re.sub(r'(?i)(authorization["\']?\s*[:=]\s*)(b?["\']?)[^\s,}"\']+', rf'\1\2{MASK}', text)
