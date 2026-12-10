"""Score every system in a results folder against the samples and build the results tables.

``summarize_systems(samples, results)`` returns the summary written to ``results/summary.json``;
``tables(summary)`` renders it as the markdown tables in docs/results.md.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .score import read_jsonl, score_run, summarize

SYSTEMS: List[Tuple[str, str]] = [('securepass', 'SecurePass'), ('securepass_fast', 'SecurePass fast'),
                                  ('deepgram', 'Deepgram'), ('assemblyai', 'AssemblyAI'),
                                  ('aws_transcribe', 'AWS Transcribe')]
GROUPS = [('PCI', 'Payment data'), ('PII', 'Personal IDs'), ('PHI', 'Health IDs'), ('NER', 'Names')]
LOCALES = [('en-US-GA', 'General American'), ('en-US-SOUTH', 'Southern US'), ('en-US-AAVE', 'African American'),
           ('en-IN', 'Indian English'), ('en-PH', 'Filipino English'), ('es-MX', 'Mexican'),
           ('es-CARIB', 'Caribbean'), ('es-CAM', 'Central American'), ('es-AND', 'Andean'),
           ('es-AR', 'Rioplatense'), ('es-ES', 'Castilian'), ('es-US', 'US Spanish')]


def wilson(k: int, n: int, z: float = 1.96) -> Tuple[Optional[float], Optional[float]]:
    """95% Wilson interval for k of n."""
    if not n:
        return None, None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def difficulty(call: dict) -> str:
    """Typical = normal or mildly impaired audio with a direct answer or read-back; hard = everything else."""
    return 'typical' if call.get('audio_tier') in ('normal', 'mild') and call.get('pattern') in ('direct', 'read_back') \
        else 'hard'


def system_names(results: Path) -> List[Tuple[str, str]]:
    """The systems with a results file, known ones first in the standard order."""
    known = dict(SYSTEMS)
    present = sorted(p.stem for p in Path(results).glob('*.jsonl') if '.' not in p.stem)
    return [(k, n) for k, n in SYSTEMS if k in present] + [(k, k) for k in present if k not in known]


def summarize_systems(samples: Path, results: Path, systems: Optional[Sequence[Tuple[str, str]]] = None) -> dict:
    samples, results = Path(samples), Path(results)
    systems = list(systems or system_names(results))
    calls = {c['id']: c for c in read_jsonl(samples / 'calls.jsonl')}
    recordings = samples / 'recordings.jsonl'
    layout = {r['clip_id']: r['layout'] for r in read_jsonl(recordings)}
    unscored = {(cid, e['type']) for cid, c in calls.items() for e in c['entities'] if not e.get('scored', True)}
    scored = score_run(samples / 'calls.jsonl', recordings, results, vendors=[k for k, _ in systems])

    cuts: Dict[str, Callable[[dict, str], bool]] = {
        'all': lambda c, r: True,
        'en': lambda c, r: c['language'] == 'en', 'es': lambda c, r: c['language'] == 'es',
        'typical': lambda c, r: difficulty(c) == 'typical', 'hard': lambda c, r: difficulty(c) == 'hard',
        'stereo': lambda c, r: layout[r] == 'stereo', 'mono': lambda c, r: layout[r] == 'mono'}
    for loc, _ in LOCALES:
        cuts[loc] = lambda c, r, loc=loc: c.get('locale') == loc

    out = {'calls': len(calls), 'systems': {}}
    for key, name in systems:
        if key not in scored:
            continue
        ent, clip_rows = scored[key]
        sysout = {'name': name, 'calls_ok': sum(c['status'] == 'ok' for c in clip_rows), 'calls': len(clip_rows)}
        for cut, f in cuts.items():
            keep = {c['clip_id'] for c in clip_rows if f(calls[c['case_id']], c['clip_id'])}
            e = [r for r in ent if r['clip_id'] in keep and (r['case_id'], r['entity_type']) not in unscored]
            s = summarize(e, [c for c in clip_rows if c['clip_id'] in keep])
            head = [r for r in e if not r['scored_separately'] and not r['error']
                    and r.get('group') in ('PCI', 'PII', 'PHI', 'NER')]
            pci = [r for r in head if r['group'] == 'PCI']
            lo, hi = wilson(sum(not r['leak'] for r in head), len(head))
            plo, phi_ = wilson(sum(not r['leak'] for r in pci), len(pci))
            sysout[cut] = {
                'values': s['entities'], 'protected': s['recall'], 'protected_ci95': [lo, hi],
                'by_group': {g: (1 - s['leak_rate_by_group'][g]) if s['leak_rate_by_group'].get(g) is not None else None
                             for g, _ in GROUPS},
                'values_by_group': s['entities_by_group'],
                'payment': {'values': len(pci), 'recoverable': sum(r['leak'] for r in pci),
                            'one_or_two_digits_exposed': sum(bool(r.get('partial')) and not r['leak'] for r in pci),
                            'any_exposure': sum(bool(r.get('leak_strict')) for r in pci),
                            'protected_ci95': [plo, phi_]},
                'precision': s['precision_by_words'], 'f1': s['f1_by_words'],
                'harmless_words_per_min': s['harmless_words_silenced_per_min'],
                'harmless_next_to_value': s.get('harmless_words_next_to_value_per_value'),
                'harmless_elsewhere_per_min': s.get('harmless_words_elsewhere_per_min'),
                'lookalikes_silenced': s.get('lookalike_redaction_rate'),
                'lookalike_calls_touched': s['lookalike_calls_with_any_redaction'],
                'non_sensitive_s_per_min': s['over_redaction_s_per_min'],
            }
        out['systems'][key] = sysout
    return out


def tables(out: dict) -> str:
    S = list(out['systems'].items())
    pct = lambda x: '-' if x is None else f'{100 * x:.1f}'
    row = lambda label, fn: f'| {label} | ' + ' | '.join(fn(s) for _, s in S) + ' |'
    head = lambda title: ['', f'| {title} | ' + ' | '.join(s['name'] for _, s in S) + ' |', '|---|' + '---|' * len(S)]
    L = head('')[1:]
    L.append(row('**Sensitive values protected** (95% CI)', lambda s: f"**{pct(s['all']['protected'])}%** "
                 f"({pct(s['all']['protected_ci95'][0])}–{pct(s['all']['protected_ci95'][1])})"))
    for cut, label in (('en', 'English'), ('es', 'Spanish')):
        L.append(row(label, lambda s, c=cut: pct(s[c]['protected'])))
    for g, label in GROUPS:
        L.append(row(label, lambda s, g=g: pct(s['all']['by_group'][g])))
    L.append(row('Typical / hard calls', lambda s: f"{pct(s['typical']['protected'])} / {pct(s['hard']['protected'])}"))
    L.append(row('Two-channel / single-channel', lambda s: f"{pct(s['stereo']['protected'])} / {pct(s['mono']['protected'])}"))
    L.append(row('**Precision** (share of silenced spoken words that were sensitive)', lambda s: f"{pct(s['all']['precision'])}%"))
    L.append(row('**F1**', lambda s: f"**{pct(s['all']['f1'])}**"))
    L.append(row('Harmless words silenced per call-minute', lambda s: f"{s['all']['harmless_words_per_min']:.1f}"))
    L.append(row('Harmless words clipped next to each value (within 2 s)',
                 lambda s: '-' if s['all']['harmless_next_to_value'] is None else f"{s['all']['harmless_next_to_value']:.2f}"))
    L.append(row('Harmless words silenced elsewhere, per call-minute',
                 lambda s: '-' if s['all']['harmless_elsewhere_per_min'] is None else f"{s['all']['harmless_elsewhere_per_min']:.2f}"))
    L.append(row('Harmless look-alikes silenced', lambda s: f"{pct(s['all']['lookalikes_silenced'])}%"))
    L.append(row('Look-alike-only calls with anything silenced', lambda s: f"{pct(s['all']['lookalike_calls_touched'])}%"))
    L.append(row('Non-sensitive audio silenced (s per call-minute)', lambda s: f"{s['all']['non_sensitive_s_per_min']:.2f}"))
    L += head('Payment data')
    L.append(row('Values', lambda s: str(s['all']['payment']['values'])))
    L.append(row('Recoverable', lambda s: str(s['all']['payment']['recoverable'])))
    L.append(row('1–2 digits exposed (not recoverable)', lambda s: str(s['all']['payment']['one_or_two_digits_exposed'])))
    L.append(row('Any exposure at all (strict)', lambda s: str(s['all']['payment']['any_exposure'])))
    L.append(row('Protected, 95% CI', lambda s: f"{pct(s['all']['payment']['protected_ci95'][0])}–"
                 f"{pct(s['all']['payment']['protected_ci95'][1])}%"))
    L += head('By language (English / Spanish)')
    for g, label in GROUPS:
        L.append(row(label, lambda s, g=g: f"{pct(s['en']['by_group'][g])} / {pct(s['es']['by_group'][g])}"))
    for k, label in (('precision', 'Precision'), ('f1', 'F1')):
        L.append(row(label, lambda s, k=k: f"{pct(s['en'][k])} / {pct(s['es'][k])}"))
    L += head('By accent: values protected')
    first = S[0][1] if S else {}
    for loc, label in LOCALES:
        if first.get(loc, {}).get('values'):
            L.append(row(f"{label} ({first[loc]['values']})", lambda s, loc=loc: pct(s[loc]['protected'])))
    return '\n'.join(L).strip() + '\n'


def write_summary(out: dict, path: Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(out, indent=1), encoding='utf-8')
