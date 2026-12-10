"""``securepass-bench`` command line.

    securepass-bench run deepgram assemblyai      # or: run all
    securepass-bench score

``run`` sends every call in ``samples/`` to each system and writes ``results/<system>.jsonl``. API keys are
read from the environment or a ``.env`` file (see ``.env.example``). ``score`` scores every results file
against the labels, prints the tables and writes ``results/summary.json`` and the charts.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SYSTEMS = ['securepass', 'securepass_fast', 'deepgram', 'assemblyai', 'aws_transcribe']
CHECKS = ['oracle', 'passthrough']   # reference systems that need no key: they check the scorer


def _check_samples(samples: Path, audio: bool) -> None:
    missing = [p for p in ('calls.jsonl', 'recordings.jsonl') if not (samples / p).is_file()]
    if audio and not missing and not any((samples / 'audio').glob('*.wav')):
        missing.append('audio/*.wav')
    if missing:
        sys.exit(f'{samples}/ is missing {", ".join(missing)}. Download the samples into it first '
                 f'(see samples/README.md).')


def _check_key() -> None:
    """Stop before any call is made if a set SecurePass key is malformed (the message never shows the key)."""
    import os
    from .keys import InvalidKey, normalize_api_key
    raw = os.environ.get('AUTESSA_API_KEY', '')
    if not raw.strip():
        return                              # not set: the runner reports it as skipped
    try:
        os.environ['AUTESSA_API_KEY'] = normalize_api_key(raw)
    except InvalidKey as err:
        sys.exit(f'error: {err}')


def cmd_run(a) -> int:
    from .envfile import load_env
    from .runners import run_vendor
    from .runners.baselines import run_baseline
    load_env()
    samples, results = Path(a.samples), Path(a.results)
    names = SYSTEMS if a.systems == ['all'] else a.systems
    _check_samples(samples, audio=any(n not in CHECKS for n in names))
    if not a.offline and any(n in ('securepass', 'securepass_fast') for n in names):
        _check_key()
    recordings = samples / 'recordings.jsonl'
    for name in names:
        if name in CHECKS:
            summary = run_baseline(name, recordings, results)
        else:
            summary = run_vendor(name, recordings, results, samples, workers=a.workers, limit=a.limit,
                                 offline=a.offline)
        print(json.dumps(summary))
    return 0


def cmd_score(a) -> int:
    from .charts import write_charts
    from .results import summarize_systems, system_names, tables, write_summary
    samples, results = Path(a.samples), Path(a.results)
    _check_samples(samples, audio=False)
    systems = system_names(results)
    if not systems:
        sys.exit(f'no results in {results}/: run "securepass-bench run <system>" first')
    out = summarize_systems(samples, results, systems)
    write_summary(out, results / 'summary.json')
    figures = write_charts(out, Path(a.figures or results / 'figures'))
    print(tables(out))
    print(f'summary: {results / "summary.json"}; charts: {Path(next(iter(figures.values()))[0]).parent}')
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog='securepass-bench', description='Run redaction systems over the securepass-bench samples and score them.')
    sub = p.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run', help='run one or more systems over the samples')
    r.add_argument('systems', nargs='+', choices=SYSTEMS + CHECKS + ['all'], metavar='SYSTEM',
                   help=f'{", ".join(SYSTEMS)}, or all; {" and ".join(CHECKS)} check the scorer')
    r.add_argument('--samples', default='samples', help='folder with calls.jsonl, recordings.jsonl and audio/')
    r.add_argument('--results', default='results')
    r.add_argument('--workers', type=int, default=4)
    r.add_argument('--limit', type=int, help='only the first N calls (a quick check)')
    r.add_argument('--offline', action='store_true', help='replay cached responses; call no API')
    r.set_defaults(fn=cmd_run)
    s = sub.add_parser('score', help='score every system in results/, print the tables and draw the charts')
    s.add_argument('--samples', default='samples')
    s.add_argument('--results', default='results')
    s.add_argument('--figures', help='where to write the charts (default: results/figures)')
    s.set_defaults(fn=cmd_score)
    a = p.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    return a.fn(a)


if __name__ == '__main__':
    sys.exit(main())
