"""Deepgram pre-recorded transcription with redaction.

Settings checked against Deepgram's documentation on 2026-11-04:

* Redaction: https://developers.deepgram.com/docs/redaction
  - ``redact`` takes groups ``pci``, ``pii``, ``phi``, ``numbers`` (also ``aggressive_numbers``)
    or entity labels, repeated as ``redact=pci&redact=numbers``.
  - "Entity redaction is English only." For non-English pre-recorded audio "only numbers are
    redacted, even if you request true". So for Spanish only ``numbers`` does anything; we
    still send the entity groups (recorded as unsupported) so the request is the same.
  - Redacted text appears as ``[CREDIT_CARD_1]``-style tags, or ``[REDACTED]`` for digit rules.
  - No redacted audio is returned: audio redaction is DERIVED from the redacted words' times,
    which is what a customer would have to do themselves.
* Entities: https://developers.deepgram.com/docs/supported-entity-types
* Models and languages: https://developers.deepgram.com/docs/models-languages-overview
  - ``nova-3`` supports ``es`` and ``es-419``; ``nova-3-medical`` supports English and
    ``multi`` (which includes Spanish).
* Pricing: https://deepgram.com/pricing (pay as you go, 2026-11-04): Nova-3 monolingual
  $0.0043/min, Redaction add-on $0.0020/min. Multichannel audio is billed per channel.

Profiles:
  default  nova-3, language en|es (es-419 for Latin American locales), redact pci+pii+phi+numbers,
           smart_format, punctuate; multichannel for stereo, diarize for mono.
  medical  nova-3-medical (en, or multi for Spanish), same redaction.
  entities nova-3 with pci+pii+phi only (no number rule), to separate the two mechanisms.
"""

from __future__ import annotations

import os
import time
import urllib.parse
from pathlib import Path
from typing import List, Optional

from .base import REDACTED_TOKEN, Normalized, Runner, http, spans_from_words

DOCS = {
    'redaction': 'https://developers.deepgram.com/docs/redaction',
    'entities': 'https://developers.deepgram.com/docs/supported-entity-types',
    'models': 'https://developers.deepgram.com/docs/models-languages-overview',
    'pricing': 'https://deepgram.com/pricing',
    'checked': '2026-11-04',
}
URL = os.environ.get('DEEPGRAM_BASE_URL', 'https://api.deepgram.com') + '/v1/listen'


class DeepgramRunner(Runner):
    vendor = 'deepgram'
    key_env = 'DEEPGRAM_API_KEY'
    requests_per_second = 4.0

    def settings(self, language: str, channels: int, locale: str = '') -> dict:
        es = language == 'es'
        if self.profile == 'medical':
            model, lang = 'nova-3-medical', ('multi' if es else 'en')
        else:
            model = 'nova-3'
            lang = ('es-419' if locale and locale not in ('es-ES',) else 'es') if es else 'en'
        # 'recommended': the docs' pci + pii (+ phi for health data) in English, without `numbers` ("redacts sequences
        # of three or more numerals"); in Spanish entity redaction does nothing ("only numbers are redacted"), so
        # numbers stays on there (https://developers.deepgram.com/docs/redaction, checked 2026-11-11).
        no_numbers = self.profile == 'entities' or (self.profile == 'recommended' and not es)
        redact = ['pci', 'pii', 'phi'] + ([] if no_numbers else ['numbers'])
        params = [('model', model), ('language', lang), ('smart_format', 'true'), ('punctuate', 'true')]
        params += [('redact', r) for r in redact]
        params += [('multichannel', 'true')] if channels > 1 else [('diarize', 'true')]
        unsupported = ['pci', 'pii', 'phi'] if es else []
        return {'params': params, 'unsupported': unsupported, 'docs': DOCS, '_billed_per_channel': True}

    def price_per_channel_minute(self, settings: dict) -> Optional[float]:
        return 0.0043 + 0.0020

    def call(self, audio_path: Path, clip: dict, settings: dict) -> dict:
        key = os.environ[self.key_env]
        url = URL + '?' + urllib.parse.urlencode(settings['params'])
        started = time.time()
        status, headers, body = http('POST', url, {'Authorization': f'Token {key}', 'Content-Type': 'audio/wav',
                                                   'X-Retry-Safe': '1'}, audio_path.read_bytes(), timeout=600)
        import json
        return {'response': json.loads(body), 'latency_s': time.time() - started,
                'request_id': headers.get('dg-request-id', '')}

    def normalize(self, raw: dict, clip: dict, settings: dict) -> Normalized:
        res = raw['response']
        out = Normalized(clip['clip_id'], self.vendor, self.settings_id(settings), latency_s=raw.get('latency_s', 0.0),
                         job_id=res.get('metadata', {}).get('request_id', raw.get('request_id', '')))
        words: List[dict] = []
        channels = res.get('results', {}).get('channels', [])
        for c, ch in enumerate(channels):
            alts = ch.get('alternatives') or [{}]
            for w in alts[0].get('words', []):
                text = w.get('punctuated_word') or w.get('word', '')
                red = bool(REDACTED_TOKEN.match(text)) or bool(REDACTED_TOKEN.match(w.get('word', '')))
                tag = text.strip('[]().,!?') if red else None
                words.append({'text': text, 'start_ms': int(w['start'] * 1000), 'end_ms': int(w['end'] * 1000),
                              'channel': c if len(channels) > 1 else 0, 'redacted': red,
                              'type': tag.rstrip('_0123456789') if tag else None})
        out.words = words
        out.redactions = spans_from_words(words)
        out.audio_redactions = [{'start_ms': s['start_ms'], 'end_ms': s['end_ms'], 'channel': s['channel']}
                                for s in out.redactions]
        out.audio_redaction_source = 'derived'
        out.redacted_text = '\n'.join((ch.get('alternatives') or [{}])[0].get('transcript', '') for ch in channels)
        if settings.get('unsupported'):
            out.notes.append('requested but not supported for this language: ' + ','.join(settings['unsupported']))
        return out
