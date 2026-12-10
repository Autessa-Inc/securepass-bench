"""AssemblyAI pre-recorded transcription with PII redaction (text and audio).

Settings checked against AssemblyAI's documentation on 2026-11-04:

* PII redaction: https://www.assemblyai.com/docs/pii-redaction and
  https://www.assemblyai.com/docs/guardrails/redact-pii-from-transcripts.md
  - ``redact_pii``, ``redact_pii_policies`` (we send every documented policy),
    ``redact_pii_sub`` (``entity_name`` gives ``[CREDIT_CARD_NUMBER]``), ``redact_pii_audio``,
    ``redact_pii_audio_quality`` (``wav``).
  - Redacted audio: GET ``/v2/transcript/{id}/redacted-audio`` until ``redacted_audio_ready``,
    then download ``redacted_audio_url`` (kept 24 h). Redacted audio is available for
    English and Spanish transcripts.
  - Spanish is among the PII redaction languages (changelog: "PII redaction and entity
    detection available in 13 additional languages").
* Models: https://www.assemblyai.com/docs/pre-recorded-audio/supported-languages.md
  - ``speech_models: ["universal-3-5-pro", "universal-2"]``, the documented pairing (newest
    model with automatic fallback to Universal-2 for languages it lacks).
* Pricing: https://www.assemblyai.com/md/pricing (2026-11-04): Universal-3.5 Pro $0.21/hr,
  PII text redaction +$0.08/hr, PII audio redaction +$0.05/hr; multichannel billed per channel.

Profiles:
  default  the above, ``language_code`` en|es, multichannel for stereo, speaker_labels for mono.
  detect   ``language_detection: true`` instead of a fixed language (code-switching calls).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import List, Optional

from .base import HttpError, REDACTED_TOKEN, Normalized, Runner, http, json_call, spans_from_words

DOCS = {
    'pii': 'https://www.assemblyai.com/docs/pii-redaction',
    'pii_guide': 'https://www.assemblyai.com/docs/guardrails/redact-pii-from-transcripts.md',
    'languages': 'https://www.assemblyai.com/docs/pre-recorded-audio/supported-languages.md',
    'pricing': 'https://www.assemblyai.com/md/pricing',
    'checked': '2026-11-04',
}
BASE = os.environ.get('ASSEMBLYAI_BASE_URL', 'https://api.assemblyai.com')

POLICIES = ['account_number', 'banking_information', 'blood_type', 'credit_card_cvv', 'credit_card_expiration',
            'credit_card_number', 'date', 'date_interval', 'date_of_birth', 'drivers_license', 'drug', 'duration',
            'email_address', 'event', 'filename', 'gender_sexuality', 'healthcare_number', 'injury', 'ip_address',
            'language', 'location', 'location_address', 'location_address_street', 'location_city',
            'location_coordinate', 'location_country', 'location_state', 'location_zip', 'marital_status',
            'medical_condition', 'medical_process', 'money_amount', 'nationality', 'number_sequence', 'occupation',
            'organization', 'passport_number', 'password', 'person_age', 'person_name', 'phone_number',
            'physical_attribute', 'political_affiliation', 'religion', 'statistics', 'time', 'url',
            'us_social_security_number', 'username', 'vehicle_id', 'zodiac_sign']

# 'recommended' profile: the docs say to "specify the information you want to redact" with redact_pii_policies, and
# every example names a small set for the data at hand (https://www.assemblyai.com/docs/pii-redaction, checked
# 2026-11-11). These are the policies for what this benchmark scores: payment data, identifiers, contact details,
# names, dates and ages -- not organizations, times, durations, amounts or clinical terms.
RECOMMENDED_POLICIES = ['account_number', 'banking_information', 'credit_card_cvv', 'credit_card_expiration',
                        'credit_card_number', 'date', 'date_of_birth', 'drivers_license', 'email_address',
                        'healthcare_number', 'ip_address', 'location_address', 'location_address_street',
                        'location_zip', 'number_sequence', 'passport_number', 'person_age', 'person_name',
                        'phone_number', 'us_social_security_number', 'vehicle_id']


class AssemblyAIRunner(Runner):
    vendor = 'assemblyai'
    key_env = 'ASSEMBLYAI_API_KEY'
    requests_per_second = 2.0
    poll_s = 3.0

    def settings(self, language: str, channels: int, locale: str = '') -> dict:
        body = {'speech_models': ['universal-3-5-pro', 'universal-2'], 'punctuate': True, 'format_text': True,
                'redact_pii': True,
                'redact_pii_policies': RECOMMENDED_POLICIES if self.profile == 'recommended' else POLICIES,
                'redact_pii_sub': 'entity_name',
                'redact_pii_audio': True, 'redact_pii_audio_quality': 'wav'}
        if self.profile == 'detect':
            body['language_detection'] = True
        else:
            body['language_code'] = language
        if channels > 1:
            body['multichannel'] = True
        else:
            body['speaker_labels'] = True
        return {'body': body, 'docs': DOCS, '_billed_per_channel': True}

    def price_per_channel_minute(self, settings: dict) -> Optional[float]:
        return (0.21 + 0.08 + 0.05) / 60.0

    def call(self, audio_path: Path, clip: dict, settings: dict) -> dict:
        key = os.environ[self.key_env]
        auth = {'Authorization': key}
        started = time.time()
        _, _, up = http('POST', f'{BASE}/v2/upload', {**auth, 'Content-Type': 'application/octet-stream',
                                                       'X-Retry-Safe': '1'}, audio_path.read_bytes(), timeout=600)
        upload_url = json.loads(up)['upload_url']
        job = json_call('POST', f'{BASE}/v2/transcript', {**auth, 'X-Retry-Safe': '1'},
                        {'audio_url': upload_url, **settings['body']})
        tid = job['id']
        while True:
            job = json_call('GET', f'{BASE}/v2/transcript/{tid}', auth)
            if job.get('status') in ('completed', 'error'):
                break
            time.sleep(self.poll_s)
        latency = time.time() - started
        redacted_audio = None
        if job.get('status') == 'completed' and settings['body'].get('redact_pii_audio'):
            for _ in range(200):
                try:
                    ra = json_call('GET', f'{BASE}/v2/transcript/{tid}/redacted-audio', auth)
                except HttpError as err:
                    # 400 "no redacted audio ... since no words were detected": AssemblyAI found nothing to
                    # redact, so what it leaves a customer is the original recording, scored as such.
                    if err.status == 400 and 'redacted audio' in err.body.lower():
                        redacted_audio = audio_path.read_bytes()
                        break
                    raise
                if ra.get('status') == 'redacted_audio_ready' and ra.get('redacted_audio_url'):
                    _, _, redacted_audio = http('GET', ra['redacted_audio_url'], timeout=600)
                    break
                time.sleep(self.poll_s)
        return {'response': job, 'latency_s': latency, 'redacted_audio': redacted_audio}

    def normalize(self, raw: dict, clip: dict, settings: dict) -> Normalized:
        job = raw['response']
        out = Normalized(clip['clip_id'], self.vendor, self.settings_id(settings), latency_s=raw.get('latency_s', 0.0),
                         job_id=job.get('id', ''))
        if job.get('status') == 'error':
            out.status, out.error = 'error', job.get('error', 'unknown error')
            return out
        words: List[dict] = []
        multichannel = bool(settings['body'].get('multichannel'))
        for w in job.get('words') or []:
            text = w.get('text', '')
            red = bool(REDACTED_TOKEN.match(text))
            channel = int(w.get('channel') or 1) - 1 if multichannel else 0
            words.append({'text': text, 'start_ms': int(w['start']), 'end_ms': int(w['end']), 'channel': channel,
                          'redacted': red, 'type': text.strip('[]().,!?') if red else None})
        out.words = words
        out.redactions = spans_from_words(words)
        out.redacted_text = job.get('text') or ''
        out.audio_redactions = [{'start_ms': s['start_ms'], 'end_ms': s['end_ms'], 'channel': s['channel']}
                                for s in out.redactions]
        out.audio_redaction_source = 'declared'
        return out
