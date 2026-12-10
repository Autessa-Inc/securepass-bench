"""What every vendor runner shares: HTTP with retries, rate limiting, caching, resume.

A runner turns one clip into a :class:`Normalized` result: the vendor's words with times and a
redacted flag, its redaction spans, the audio intervals it silenced or beeped, latency and
cost. Raw responses are cached under ``cache/<vendor>/<sha>-<settings id>.json`` (``<sha>`` is the
first 24 hex characters of the clip's sha256, ``<settings id>`` the first 10 of the sha256 of the
settings JSON), so a rerun (or a rescore) never pays twice; results already in the output file
are skipped, so an interrupted run resumes where it stopped.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

REDACTED_TOKEN = re.compile(r'^\W*(\[[A-Z0-9_]+\]|#+|\*+|<[A-Z_]+>)\W*$')


class HttpError(Exception):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f'HTTP {status} from {url}: {body[:300]}')
        self.status, self.body = status, body


def http(method: str, url: str, headers: Optional[dict] = None, body: Optional[bytes] = None,
         timeout: float = 120.0, attempts: int = 5) -> Tuple[int, dict, bytes]:
    """One HTTP call with retries on 429/502/503/504 (exponential backoff, jitter, Retry-After).

    A POST is retried only when it carries an Idempotency-Key, or when the vendor's API is
    safe to repeat (uploads and transcript submissions create a new job; we accept a duplicate
    job over a lost one and record the job id we keep).
    """
    headers = dict(headers or {})
    retry_post = method != 'POST' or 'Idempotency-Key' in headers or headers.pop('X-Retry-Safe', None) == '1'
    delay = 1.0
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            data = err.read()
            if err.code in (429, 502, 503, 504) and attempt < attempts and retry_post:
                wait = float(err.headers.get('Retry-After') or delay)
                time.sleep(wait + random.uniform(0, wait / 2))
                delay = min(60.0, delay * 2)
                continue
            raise HttpError(err.code, data.decode('utf-8', 'replace'), url) from None
        except (urllib.error.URLError, TimeoutError) as err:
            if attempt < attempts and retry_post:
                time.sleep(delay + random.uniform(0, delay / 2))
                delay = min(60.0, delay * 2)
                continue
            raise
    raise RuntimeError('unreachable')


def json_call(method: str, url: str, headers: Optional[dict] = None, payload=None, **kw) -> dict:
    h = dict(headers or {})
    body = None
    if payload is not None:
        body = json.dumps(payload).encode('utf-8')
        h.setdefault('Content-Type', 'application/json')
    _, _, data = http(method, url, h, body, **kw)
    return json.loads(data.decode('utf-8')) if data else {}


def multipart(fields: Dict[str, Tuple[Optional[str], bytes, str]]) -> Tuple[bytes, str]:
    """Encode ``{name: (filename or None, bytes, content type)}`` as multipart/form-data."""
    boundary = uuid.uuid4().hex
    out = bytearray()
    for name, (filename, data, ctype) in fields.items():
        out += f'--{boundary}\r\n'.encode()
        disp = f'form-data; name="{name}"' + (f'; filename="{filename}"' if filename else '')
        out += f'Content-Disposition: {disp}\r\nContent-Type: {ctype}\r\n\r\n'.encode()
        out += data + b'\r\n'
    out += f'--{boundary}--\r\n'.encode()
    return bytes(out), f'multipart/form-data; boundary={boundary}'


class RateLimiter:
    """At most ``per_second`` request starts per second across threads."""

    def __init__(self, per_second: float):
        self.interval = 1.0 / per_second if per_second > 0 else 0.0
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self.interval
        if start > now:
            time.sleep(start - now)


@dataclass
class Normalized:
    clip_id: str
    vendor: str
    settings_id: str
    status: str = 'ok'                  # ok | error | unsupported
    error: str = ''
    language: str = ''
    words: List[dict] = field(default_factory=list)          # {text, start_ms, end_ms, channel, redacted, type?}
    redactions: List[dict] = field(default_factory=list)     # {type, start_ms, end_ms, channel}
    audio_redactions: List[dict] = field(default_factory=list)  # {start_ms, end_ms, channel}
    audio_redaction_source: str = 'none'   # measured | declared | derived | none
    # measured only: where the ORIGINAL has no speech energy, so nothing can be heard whatever the vendor did
    audio_quiet: List[dict] = field(default_factory=list)  # {start_ms, end_ms, channel}
    redacted_text: str = ''
    latency_s: float = 0.0
    audio_seconds: float = 0.0
    billed_minutes: float = 0.0
    cost_usd: Optional[float] = None
    job_id: str = ''
    notes: List[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return asdict(self)


def spans_from_words(words: List[dict], gap_ms: int = 400) -> List[dict]:
    """Merge consecutive redacted words (same channel) into redaction spans."""
    spans: List[dict] = []
    for w in sorted((w for w in words if w.get('redacted')), key=lambda w: (w['channel'], w['start_ms'])):
        last = spans[-1] if spans else None
        if last and last['channel'] == w['channel'] and w['start_ms'] - last['end_ms'] <= gap_ms \
                and last['type'] == (w.get('type') or 'REDACTED'):
            last['end_ms'] = max(last['end_ms'], w['end_ms'])
        else:
            spans.append({'type': w.get('type') or 'REDACTED', 'start_ms': w['start_ms'], 'end_ms': w['end_ms'],
                          'channel': w['channel']})
    return spans


def measured_audio_redactions(original: np.ndarray, orig_sr: int, redacted: np.ndarray, red_sr: int,
                              frame_ms: int = 20, min_ms: int = 60,
                              quiet_out: Optional[List[dict]] = None) -> List[dict]:
    """Where the vendor's redacted audio no longer carries the original speech.

    Both signals are brought to 8 kHz; per 20 ms frame where the original has speech energy,
    a low normalized correlation with the original (beep, silence, noise) marks the frame as
    redacted. Works whatever the vendor substitutes, and checks what is actually audible.

    Frames where the original has no speech energy (the pauses inside and between words) are
    neither redacted nor audible. Pass ``quiet_out`` to collect them, so the scorer can judge a
    word by its speech frames only; otherwise a fully silenced word with a pause in it would
    look partly audible.
    """
    from ..audio import resample
    rate = 8000
    o = resample(original, orig_sr, rate)
    r = resample(redacted, red_sr, rate)
    if o.ndim == 1:
        o = o[:, None]
    if r.ndim == 1:
        r = r[:, None]
    if r.shape[1] != o.shape[1]:
        o = o.mean(axis=1, keepdims=True)
        r = r.mean(axis=1, keepdims=True)
        per_channel = False
    else:
        per_channel = True
    n = min(len(o), len(r))
    o, r = o[:n], r[:n]
    # Undo a constant offset (codec delay) of up to 100 ms by cross-correlating a mixdown.
    lag = _best_lag(o.mean(axis=1), r.mean(axis=1), int(0.1 * rate))
    if lag > 0:
        r = np.concatenate([r[lag:], np.zeros((lag, r.shape[1]), r.dtype)])
    elif lag < 0:
        r = np.concatenate([np.zeros((-lag, r.shape[1]), r.dtype), r[:lag]])
    frame = rate * frame_ms // 1000
    out: List[dict] = []
    for c in range(o.shape[1]):
        oc, rc = o[:, c], r[:, c]
        m = n // frame
        of = oc[:m * frame].reshape(m, frame)
        rf = rc[:m * frame].reshape(m, frame)
        energy = (of ** 2).mean(axis=1)
        speech = energy > max(1e-7, np.percentile(energy, 95) * 0.01)
        num = (of * rf).sum(axis=1)
        den = np.sqrt((of ** 2).sum(axis=1) * (rf ** 2).sum(axis=1)) + 1e-12
        corr = num / den
        hit = speech & (corr < 0.5)
        if quiet_out is not None:
            q0 = None
            for i, quiet in enumerate(list(~speech) + [False]):
                if quiet and q0 is None:
                    q0 = i
                elif not quiet and q0 is not None:
                    quiet_out.append({'start_ms': q0 * frame_ms, 'end_ms': i * frame_ms,
                                      'channel': c if per_channel else -1})
                    q0 = None
        start = None
        for i, h in enumerate(list(hit) + [False]):
            if h and start is None:
                start = i
            elif not h and start is not None:
                if (i - start) * frame_ms >= min_ms:
                    out.append({'start_ms': start * frame_ms, 'end_ms': i * frame_ms,
                                'channel': c if per_channel else -1})
                start = None
    return out


def _best_lag(a: np.ndarray, b: np.ndarray, max_lag: int) -> int:
    n = min(len(a), len(b), 8000 * 30)
    if n < max_lag * 4:
        return 0
    a, b = a[:n], b[:n]
    size = 1 << (2 * n - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(b, size) * np.conj(np.fft.rfft(a, size)), size)
    lags = np.concatenate([corr[:max_lag + 1], corr[-max_lag:]])
    idx = int(np.argmax(lags))
    return idx if idx <= max_lag else idx - len(lags)


class Runner:
    """Subclasses implement :meth:`call` (raw vendor exchange) and :meth:`normalize`."""
    vendor = 'base'
    key_env = ''
    requests_per_second = 2.0

    def __init__(self, profile: str = 'default'):
        self.profile = profile

    # -- to implement
    def settings(self, language: str, channels: int, locale: str = '') -> dict:
        raise NotImplementedError

    def call(self, audio_path: Path, clip: dict, settings: dict) -> dict:
        raise NotImplementedError

    def normalize(self, raw: dict, clip: dict, settings: dict) -> Normalized:
        raise NotImplementedError

    def price_per_channel_minute(self, settings: dict) -> Optional[float]:
        return None

    # -- shared
    def settings_id(self, settings: dict) -> str:
        return hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:10]

    def billed_minutes(self, clip: dict, settings: dict) -> float:
        return clip['duration_s'] / 60.0 * (clip['channels'] if settings.get('_billed_per_channel') else 1)
