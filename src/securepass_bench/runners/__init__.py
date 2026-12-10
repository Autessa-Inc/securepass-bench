"""Run a vendor over a clip set: ``run_vendor('deepgram', clips_path, run_dir)``."""

from __future__ import annotations

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

from ..keys import normalize_api_key, redact
from .base import Normalized, RateLimiter, Runner, measured_audio_redactions


def get_runner(vendor: str, profile: str = 'default', **kw) -> Runner:
    if vendor == 'deepgram':
        from .deepgram import DeepgramRunner
        return DeepgramRunner(profile)
    if vendor == 'assemblyai':
        from .assemblyai import AssemblyAIRunner
        return AssemblyAIRunner(profile)
    if vendor == 'aws_transcribe':
        from .aws_transcribe import AwsTranscribeRunner
        return AwsTranscribeRunner(profile)
    if vendor in ('securepass', 'securepass_fast'):
        from .securepass import SecurePassRunner
        return SecurePassRunner(profile, redaction_mode='fast' if vendor == 'securepass_fast' else 'thorough', **kw)
    raise ValueError(f'unknown vendor {vendor!r}')


VENDORS = ['securepass', 'securepass_fast', 'deepgram', 'assemblyai', 'aws_transcribe']


def _load_clips(clips_path: Path) -> List[dict]:
    with Path(clips_path).open(encoding='utf-8') as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _process_clip(runner: Runner, clip: dict, audio_dir: Path, cache_dir: Path, offline: bool = False) -> Normalized:
    """One clip: cached raw response if present, else call the vendor; then normalize."""
    from ..audio import read_audio
    settings = runner.settings(clip.get('language', 'en'), clip['channels'], clip.get('locale', ''))
    sid = runner.settings_id(settings)
    raw_path = cache_dir / f'{clip["sha256"][:24]}-{sid}.json'
    audio_path = Path(audio_dir) / clip['path']
    red_path = raw_path.with_suffix('.redacted.wav')
    if raw_path.exists():
        raw = json.loads(raw_path.read_text(encoding='utf-8'))
        if red_path.exists():
            raw['redacted_audio'] = red_path.read_bytes()
    elif offline:
        return Normalized(clip['clip_id'], runner.vendor, sid, status='error', error='no cached response (offline)')
    else:
        try:
            raw = runner.call(audio_path, clip, settings)
        except Exception as err:  # recorded and scored as a failed call, never silently dropped
            return Normalized(clip['clip_id'], runner.vendor, sid, status='error', error=str(err)[:500])
        cache_dir.mkdir(parents=True, exist_ok=True)
        audio_bytes = raw.pop('redacted_audio', None)
        raw_path.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
        if audio_bytes:
            red_path.write_bytes(audio_bytes)
            raw['redacted_audio'] = audio_bytes
    result = runner.normalize(raw, clip, settings)
    if raw.get('redacted_audio') and result.status == 'ok':
        try:
            original, osr = read_audio(audio_path)
            redacted, rsr = read_audio(red_path)
            declared = len(result.audio_redactions)
            quiet: list = []
            result.audio_redactions = measured_audio_redactions(original, osr, redacted, rsr, quiet_out=quiet)
            result.audio_quiet = quiet
            result.audio_redaction_source = 'measured'
            result.notes.append(f'declared audio redactions: {declared}')
        except Exception as err:
            result.notes.append(f'could not measure redacted audio: {err}')
    result.language = clip.get('language', '')
    result.audio_seconds = clip['duration_s']
    result.billed_minutes = runner.billed_minutes(clip, settings)
    price = runner.price_per_channel_minute(settings)
    result.cost_usd = round(price * result.billed_minutes, 6) if price is not None else None
    return result


def process_clip(runner: Runner, clip: dict, audio_dir: Path, cache_dir: Path, offline: bool = False) -> Normalized:
    """As ``_process_clip``, but no key or Authorization value can reach the stored error or notes."""
    try:
        res = _process_clip(runner, clip, audio_dir, cache_dir, offline)
    except Exception as err:
        res = Normalized(clip['clip_id'], runner.vendor, '', status='error', error=str(err)[:500])
    res.error = redact(res.error, [runner.key_env])
    res.notes = [redact(n, [runner.key_env]) for n in res.notes]
    return res


def run_vendor(vendor: str, clips_path: Path, run_dir: Path, audio_dir: Optional[Path] = None,
               profile: str = 'default', workers: int = 4, limit: Optional[int] = None,
               offline: bool = False, **runner_kw) -> Dict[str, object]:
    runner = get_runner(vendor, profile, **runner_kw)
    if not offline and not os.environ.get(runner.key_env):
        return {'vendor': vendor, 'status': 'skipped', 'reason': f'{runner.key_env} is not set'}
    if not offline and runner.key_env == 'AUTESSA_API_KEY':
        os.environ[runner.key_env] = normalize_api_key(os.environ[runner.key_env], runner.key_env)
    clips = _load_clips(clips_path)
    if limit:
        clips = clips[:limit]
    audio_dir = Path(audio_dir or Path(clips_path).parent)
    run_dir.mkdir(parents=True, exist_ok=True)
    # A non-default profile is its own result set (deepgram_recommended.jsonl) beside the default's.
    out_path = run_dir / f"{vendor}{'' if profile == 'default' else '_' + profile}.jsonl"
    done = set()
    if out_path.exists():
        for line in out_path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                rec = json.loads(line)
                if rec.get('status') == 'ok':
                    done.add(rec['clip_id'])
    todo = [c for c in clips if c['clip_id'] not in done]
    cache_dir = run_dir / 'cache' / vendor
    limiter = RateLimiter(runner.requests_per_second)
    lock = threading.Lock()
    counts = {'ok': 0, 'error': 0}

    def work(clip: dict) -> None:
        limiter.wait()
        res = process_clip(runner, clip, audio_dir, cache_dir, offline)
        with lock:
            with out_path.open('a', encoding='utf-8') as fh:
                fh.write(json.dumps(res.to_json(), ensure_ascii=False) + '\n')
            counts['ok' if res.status == 'ok' else 'error'] += 1

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(work, todo))
    return {'vendor': vendor, 'status': 'done', 'skipped_already_done': len(done), **counts,
            'output': str(out_path)}
