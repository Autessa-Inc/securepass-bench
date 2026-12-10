"""Amazon Transcribe batch transcription with PII redaction.

Docs: https://docs.aws.amazon.com/transcribe/latest/dg/pii-redaction-batch.html (checked 2026-11-10).
* Redaction languages include en-US, en-GB, en-IN, en-AU and es-US. A call is sent as en-US or es-US
  (Latin American and Castilian Spanish both go as es-US, the only Spanish redaction dialect).
* Settings: ContentRedaction RedactionType=PII, PiiEntityTypes=ALL, RedactionOutput=redacted;
  ChannelIdentification on for two-channel calls (each channel transcribed and redacted separately).
* Output: a transcript in which each redacted item reads "[PII]", with word timings. No redacted
  audio is returned, so audio redaction is DERIVED from the redacted words' times, as for Deepgram.
* AWS's docs state the feature "does not meet the requirements for de-identification under ... HIPAA".

Configuration (.env): AWS_TRANSCRIBE_BUCKET (an S3 bucket in the account/region the job runs in);
AWS_PROFILE / AWS_REGION as usual (region must support batch redaction, e.g. us-west-2).
Inputs and outputs are written under ``securepass-bench/transcribe/`` and deleted after each call.
Price: set AWS_TRANSCRIBE_PRICE_PER_MIN (standard tier + PII redaction add-on) to report cost.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import List, Optional

from .base import Normalized, Runner, spans_from_words

DOCS = {'redaction': 'https://docs.aws.amazon.com/transcribe/latest/dg/pii-redaction-batch.html',
        'checked': '2026-11-10'}
PREFIX = 'securepass-bench/transcribe'


RECOMMENDED_TYPES = ['ADDRESS', 'AGE', 'BANK_ACCOUNT_NUMBER', 'BANK_ROUTING', 'CREDIT_DEBIT_CVV', 'CREDIT_DEBIT_EXPIRY',
                     'CREDIT_DEBIT_NUMBER', 'DATE_TIME', 'DRIVER_ID', 'EMAIL', 'IP_ADDRESS', 'LICENSE_PLATE', 'NAME',
                     'PASSPORT_NUMBER', 'PHONE', 'PIN', 'SSN']


class AwsTranscribeRunner(Runner):
    vendor = 'aws_transcribe'
    key_env = 'AWS_TRANSCRIBE_BUCKET'
    requests_per_second = 4.0
    poll_s = 4.0

    def __init__(self, profile: str = 'default'):
        super().__init__(profile)
        import boto3
        session = boto3.session.Session(profile_name=os.environ.get('AWS_PROFILE'),
                                        region_name=os.environ.get('AWS_REGION', 'us-west-2'))
        self.s3 = session.client('s3')
        self.transcribe = session.client('transcribe')

    def settings(self, language: str, channels: int, locale: str = '') -> dict:
        code = 'es-US' if language.startswith('es') else 'en-US'
        # 'recommended': PiiEntityTypes named for what this benchmark scores, as the docs' examples name what is needed
        # (https://docs.aws.amazon.com/transcribe/latest/dg/pii-redaction-batch.html, checked 2026-11-11); DATE_TIME
        # is the only type that covers a date of birth.
        pii = RECOMMENDED_TYPES if self.profile == 'recommended' else 'ALL'   # default profile: every PII type
        return {'language_code': code, 'channel_identification': channels > 1, 'pii': pii, 'docs': DOCS,
                '_billed_per_channel': False}

    def price_per_channel_minute(self, settings: dict) -> Optional[float]:
        price = os.environ.get('AWS_TRANSCRIBE_PRICE_PER_MIN')
        return float(price) if price else None

    def call(self, audio_path: Path, clip: dict, settings: dict) -> dict:
        bucket = os.environ[self.key_env]
        job = f"spb-{clip['clip_id'][:24]}-{uuid.uuid4().hex[:8]}"
        in_key = f'{PREFIX}/in/{job}{Path(audio_path).suffix}'
        out_key = f'{PREFIX}/out/{job}.json'
        started = time.time()
        out_keys = [out_key]
        self.s3.upload_file(str(audio_path), bucket, in_key)
        try:
            args = dict(TranscriptionJobName=job, LanguageCode=settings['language_code'],
                        Media={'MediaFileUri': f's3://{bucket}/{in_key}'},
                        OutputBucketName=bucket, OutputKey=out_key,
                        ContentRedaction={'RedactionType': 'PII', 'RedactionOutput': 'redacted',
                                          'PiiEntityTypes': [settings['pii']] if isinstance(settings['pii'], str)
                                          else list(settings['pii'])})
            if settings['channel_identification']:
                args['Settings'] = {'ChannelIdentification': True}
            self.transcribe.start_transcription_job(**args)
            while True:
                status = self.transcribe.get_transcription_job(TranscriptionJobName=job)['TranscriptionJob']
                if status['TranscriptionJobStatus'] in ('COMPLETED', 'FAILED'):
                    break
                time.sleep(self.poll_s)
            if status['TranscriptionJobStatus'] == 'FAILED':
                raise RuntimeError(f"Transcribe job failed: {status.get('FailureReason', '')[:200]}")
            # With redaction the transcript is written under its own name; the job says where.
            tr = status.get('Transcript') or {}
            uri = tr.get('RedactedTranscriptFileUri') or tr.get('TranscriptFileUri') or ''
            key = uri.split(f'/{bucket}/', 1)[-1] if f'/{bucket}/' in uri else out_key
            out_keys.append(key)
            body = self.s3.get_object(Bucket=bucket, Key=key)['Body'].read()
            latency = time.time() - started
            return {'response': json.loads(body), 'latency_s': latency, 'job': job}
        finally:
            for key in [in_key] + out_keys:
                try:
                    self.s3.delete_object(Bucket=bucket, Key=key)
                except Exception:
                    pass
            try:
                self.transcribe.delete_transcription_job(TranscriptionJobName=job)
            except Exception:
                pass

    def normalize(self, raw: dict, clip: dict, settings: dict) -> Normalized:
        res = raw['response'].get('results', {})
        out = Normalized(clip['clip_id'], self.vendor, self.settings_id(settings),
                         latency_s=raw.get('latency_s', 0.0), job_id=raw.get('job', ''))
        groups: List[tuple] = []
        labels = (res.get('channel_labels') or {}).get('channels')
        if labels:
            for ch in labels:
                idx = int(str(ch.get('channel_label', 'ch_0')).split('_')[-1])
                groups.append((idx, ch.get('items', [])))
        else:
            groups.append((0, res.get('items', [])))
        words: List[dict] = []
        for channel, items in groups:
            for it in items:
                if it.get('type') != 'pronunciation' or 'start_time' not in it:
                    continue
                text = (it.get('alternatives') or [{}])[0].get('content', '')
                red = '[PII]' in text
                words.append({'text': text, 'start_ms': int(float(it['start_time']) * 1000),
                              'end_ms': int(float(it['end_time']) * 1000), 'channel': channel,
                              'redacted': red, 'type': 'PII' if red else None})
        words.sort(key=lambda w: (w['start_ms'], w['channel']))
        out.words = words
        out.redactions = spans_from_words(words)
        out.audio_redactions = [{'start_ms': s['start_ms'], 'end_ms': s['end_ms'], 'channel': s['channel']}
                                for s in out.redactions]
        out.audio_redaction_source = 'derived'
        out.redacted_text = (res.get('transcripts') or [{}])[0].get('transcript', '')
        return out
