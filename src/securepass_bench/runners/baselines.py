"""Two reference systems that need no network, used to check the scorer end to end.

* ``oracle``: redacts exactly the gold value tokens (transcript and audio). Must score a 0%
  leak rate with no over-redaction; anything else is a scorer bug.
* ``passthrough``: transcribes perfectly and redacts nothing. Must leak every entity.

They are labeled baselines in reports, never vendors.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from .base import Normalized, spans_from_words

BASELINES = ['oracle', 'passthrough']


def baseline_result(name: str, clip: dict) -> Normalized:
    out = Normalized(clip['clip_id'], name, name, language=clip.get('language', ''),
                     audio_seconds=clip['duration_s'], billed_minutes=0.0, cost_usd=0.0)
    for t in clip.get('tokens', []):
        if t.get('keypad'):
            continue
        hide = name == 'oracle' and bool(t.get('entity'))
        out.words.append({'text': '[REDACTED]' if hide else t['text'], 'start_ms': t['start_ms'], 'end_ms': t['end_ms'],
                          'channel': t['channel'], 'redacted': hide, 'type': 'REDACTED' if hide else None})
    if name == 'oracle':
        hidden = [t for t in clip.get('tokens', []) if t.get('entity')]
        out.audio_redactions = [{'start_ms': t['start_ms'], 'end_ms': t['end_ms'], 'channel': t['channel']}
                                for t in hidden]
        out.redactions = spans_from_words(out.words)
        out.audio_redaction_source = 'declared'
    return out


def run_baseline(name: str, clips_path: Path, run_dir: Path) -> Dict[str, object]:
    run_dir.mkdir(parents=True, exist_ok=True)
    out = run_dir / f'{name}.jsonl'
    n = 0
    with Path(clips_path).open(encoding='utf-8') as src, out.open('w', encoding='utf-8') as fh:
        for line in src:
            if line.strip():
                fh.write(json.dumps(baseline_result(name, json.loads(line)).to_json(), ensure_ascii=False) + '\n')
                n += 1
    return {'vendor': name, 'status': 'done', 'ok': n, 'output': str(out)}
