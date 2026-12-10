"""Autessa SecurePass call redaction, through the public client API.

Endpoints (Autessa API, ``Authorization: <key>`` with no ``Bearer`` prefix):

* file mode (default): ``POST /clients/call-redaction/redact`` multipart ``file`` plus an
  ``options`` JSON (``externalId``, ``waitSeconds``, optional ``redact`` types and
  ``language``). 200 returns the finished item; 202 returns ``{itemId, status}`` and the runner polls
  ``GET /clients/call-redaction/items/{itemId}``.
* chunked mode: ``POST /clients/call-redaction/items`` ``{format, sampleRateHz, channels,
  externalId, language}``, ``PUT .../items/{id}/chunks/{seq}?channel=c`` (raw PCM, at most
  5 MB), ``POST .../items/{id}/finalize``, then poll the item. The full recording is always
  redacted as a whole; chunks only carry the upload.

The finished item carries ``redactions[]`` (type, startMs, endMs, channel), ``ranges[]`` (the
audio intervals replaced), ``transcriptUrl`` (words with ``redacted`` flags) and
``redactedAudioUrl``. The runner downloads the redacted audio and MEASURES what is still audible, the
same way as for every vendor that returns audio.

Settings: every redaction type, named in ``redact``. The health and national-ID types are only applied
when a request names them, so leaving ``redact`` out would score SecurePass with them switched off.
``language`` es|en. ``tuning.mode``: ``thorough`` (system ``securepass``) or ``fast`` (``securepass_fast``).
``keep``: each call's business keep list (``keep`` in recordings.jsonl), the details a customer sets once per
business so they are never silenced.
Price: set ``SECUREPASS_PRICE_PER_MIN`` to report cost; otherwise cost is left blank.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import List, Optional

import numpy as np

from .base import Normalized, Runner, http, json_call, multipart, spans_from_words

DOCS = {'api': 'https://api.autessa.com (client API, call-redaction)', 'checked': '2026-11-04'}
CHUNK_BYTES = 4 * 1024 * 1024
# Every redaction type the API's ``redact`` option accepts, so each vendor runs at its best settings.
ALL_TYPES = ['CARD_NUMBER', 'CARD_EXPIRY', 'CARD_CVV', 'SSN', 'BANK_ACCOUNT', 'ACCOUNT_NUMBER', 'DATE_OF_BIRTH',
             'PHONE', 'EMAIL', 'ADDRESS', 'NAME', 'MRN', 'HEALTH_PLAN_ID', 'HEALTH_PLAN_GROUP', 'MEDICARE_MBI',
             'MEDICAID_ID', 'RX_NUMBER', 'CLAIM_NUMBER', 'MEDICATION', 'MEDICAL_CONDITION', 'PROVIDER_NAME',
             'DATE_OF_SERVICE', 'NATIONAL_ID_MX', 'NATIONAL_ID_ES', 'NATIONAL_ID_OTHER']


def _base() -> str:
    return os.environ.get('AUTESSA_BASE_URL', 'https://api.autessa.com').rstrip('/')


def _keep(clip: dict) -> dict:
    """The call's business keep list as the request's ``keep`` option, or nothing."""
    return {'keep': list(clip['keep'])} if clip.get('keep') else {}


class SecurePassRunner(Runner):
    vendor = 'securepass'
    key_env = 'AUTESSA_API_KEY'
    requests_per_second = 2.0
    poll_s = 3.0

    def __init__(self, profile: str = 'default', mode: str = 'file', types: Optional[List[str]] = None,
                 redaction_mode: str = 'thorough'):
        super().__init__(profile)
        self.mode = os.environ.get('SECUREPASS_MODE', mode)   # how the audio is uploaded: file or chunked
        self.types = types
        self.redaction_mode = redaction_mode
        if redaction_mode == 'fast':
            self.vendor = 'securepass_fast'

    def settings(self, language: str, channels: int, locale: str = '') -> dict:
        options = {'language': language, 'waitSeconds': 120, 'redact': list(self.types or ALL_TYPES),
                   'tuning': {'mode': self.redaction_mode}}
        return {'mode': self.mode, 'options': options, 'docs': DOCS, '_billed_per_channel': False}

    def price_per_channel_minute(self, settings: dict) -> Optional[float]:
        price = os.environ.get('SECUREPASS_PRICE_PER_MIN')
        return float(price) if price else None

    def _headers(self) -> dict:
        return {'Authorization': os.environ[self.key_env], 'Idempotency-Key': str(uuid.uuid4()),
                'User-Agent': 'securepass-bench/0.1 (redact)'}

    def call(self, audio_path: Path, clip: dict, settings: dict) -> dict:
        started = time.time()
        if settings['mode'] == 'chunked':
            item = self._chunked(audio_path, clip, settings)
        else:
            options = dict(settings['options'], externalId=clip['clip_id'], **_keep(clip))
            body, ctype = multipart({'file': (audio_path.name, audio_path.read_bytes(), 'audio/wav'),
                                     'options': (None, json.dumps(options).encode(), 'application/json')})
            _, _, data = http('POST', f'{_base()}/clients/call-redaction/redact',
                              {**self._headers(), 'Content-Type': ctype}, body, timeout=600)
            item = json.loads(data)
        item = self._wait(item)
        latency = time.time() - started
        transcript, audio = None, None
        if item.get('transcriptUrl'):
            _, _, t = http('GET', item['transcriptUrl'], timeout=300)
            transcript = json.loads(t)
        if item.get('redactedAudioUrl'):
            _, _, audio = http('GET', item['redactedAudioUrl'], timeout=600)
        return {'response': item, 'transcript': transcript, 'latency_s': latency, 'redacted_audio': audio}

    def _wait(self, item: dict) -> dict:
        while item.get('status') not in ('COMPLETED', 'FAILED', 'PURGED'):
            time.sleep(self.poll_s)
            item = json_call('GET', f'{_base()}/clients/call-redaction/items/{item["itemId"]}',
                             {'Authorization': os.environ[self.key_env]})
        return item

    def _chunked(self, audio_path: Path, clip: dict, settings: dict) -> dict:
        from ..audio import read_audio
        audio, sr = read_audio(audio_path)
        channels = 1 if audio.ndim == 1 else audio.shape[1]
        created = json_call('POST', f'{_base()}/clients/call-redaction/items', self._headers(),
                            {'format': 'pcm16', 'sampleRateHz': sr, 'channels': channels,
                             'externalId': clip['clip_id'], 'language': settings['options']['language'],
                             'redact': settings['options']['redact'], 'tuning': settings['options']['tuning'],
                             **_keep(clip)})
        item_id = created['itemId']
        total = 0
        for c in range(channels):
            pcm = (np.clip(audio if channels == 1 else audio[:, c], -1, 1) * 32767).astype('<i2').tobytes()
            for seq, start in enumerate(range(0, len(pcm), CHUNK_BYTES)):
                http('PUT', f'{_base()}/clients/call-redaction/items/{item_id}/chunks/{seq}?channel={c}',
                     {'Authorization': os.environ[self.key_env], 'Content-Type': 'application/octet-stream'},
                     pcm[start:start + CHUNK_BYTES])
                total = max(total, seq + 1)
        json_call('POST', f'{_base()}/clients/call-redaction/items/{item_id}/finalize', self._headers(),
                  {'totalChunks': total})
        return {'itemId': item_id, 'status': 'QUEUED'}

    def normalize(self, raw: dict, clip: dict, settings: dict) -> Normalized:
        item = raw['response']
        out = Normalized(clip['clip_id'], self.vendor, self.settings_id(settings), latency_s=raw.get('latency_s', 0.0),
                         job_id=item.get('itemId', ''))
        if item.get('status') != 'COMPLETED':
            out.status, out.error = 'error', f'{item.get("status")}: {item.get("errorMessage", "")}'
            return out
        words: List[dict] = []
        for w in (raw.get('transcript') or {}).get('words', []):
            words.append({'text': w.get('text', ''), 'start_ms': int(w['startMs']), 'end_ms': int(w['endMs']),
                          'channel': int(w.get('channel', 0)), 'redacted': bool(w.get('redacted')),
                          'type': w.get('type'), 'keypad': bool(w.get('keypad'))})
        out.words = words
        out.redactions = [{'type': r.get('type', 'REDACTED'), 'start_ms': int(r['startMs']), 'end_ms': int(r['endMs']),
                           'channel': int(r.get('channel', 0))} for r in item.get('redactions') or []] \
            or spans_from_words(words)
        ranges = item.get('ranges') or item.get('redactions') or []
        out.audio_redactions = [{'start_ms': int(r['startMs']), 'end_ms': int(r['endMs']),
                                 'channel': int(r.get('channel', 0))} for r in ranges]
        out.audio_redaction_source = 'declared'
        out.redacted_text = (raw.get('transcript') or {}).get('text', '')
        return out
