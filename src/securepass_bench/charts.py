"""The results charts, as static SVG in a light and a dark version (``docs/figures/<name>-<theme>.svg``).

Built from ``results/summary.json`` by ``securepass-bench score``. Every number in a chart is also in the
tables in docs/results.md.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence, Tuple
from xml.sax.saxutils import escape

THEMES = {
    'light': {'surface': '#fcfcfb', 'text': '#0b0b0b', 'text2': '#52514e', 'muted': '#8a8984', 'grid': '#e6e5e0',
              'gray': '#b4b3ad', 'series': ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4'],
              'accent_soft': '#86b6ef'},
    'dark': {'surface': '#1a1a19', 'text': '#f0efec', 'text2': '#c3c2b7', 'muted': '#8f8e86', 'grid': '#2f2f2d',
             'gray': '#5f5e59', 'series': ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181'],
             'accent_soft': '#1c5cab'},
}
FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
ORDER = ['securepass', 'securepass_fast', 'deepgram', 'assemblyai', 'aws_transcribe']


def _svg(w: int, h: int, t: dict, body: List[str], title: str, subtitle: str) -> str:
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}" role="img" aria-label="{escape(title)}">',
            f'<title>{escape(title)}</title>',
            f'<rect width="{w}" height="{h}" fill="{t["surface"]}"/>',
            f'<text x="24" y="34" font-size="17" font-weight="600" fill="{t["text"]}">{escape(title)}</text>',
            f'<text x="24" y="56" font-size="13" fill="{t["text2"]}">{escape(subtitle)}</text>']
    return '\n'.join(head + body + ['</svg>']) + '\n'


def _hbar(x: float, y: float, w: float, h: float, fill: str, r: float = 4) -> str:
    """A horizontal bar: square at the baseline (left), 4px rounded at the data end."""
    if w <= 0:
        return ''
    r = min(r, w, h / 2)
    return (f'<path d="M{x:.1f},{y:.1f} H{x + w - r:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} '
            f'V{y + h - r:.1f} Q{x + w:.1f},{y + h:.1f} {x + w - r:.1f},{y + h:.1f} H{x:.1f} Z" fill="{fill}"/>')


def _systems(summary: dict) -> List[Tuple[str, dict]]:
    s = summary['systems']
    return [(k, s[k]) for k in ORDER if k in s] + [(k, v) for k, v in s.items() if k not in ORDER]


def _color(t: dict, key: str, i: int) -> str:
    return t['series'][ORDER.index(key) if key in ORDER else i % len(t['series'])]


def tradeoff(summary: dict, t: dict) -> str:
    """Protection (y) against precision (x), one dot per system: up and to the right is better."""
    W, H, L, R, T, B = 760, 470, 72, 40, 84, 60
    # A system that silenced nothing has no precision: it has no place on this chart.
    systems = [(k, s) for k, s in _systems(summary) if s['all']['precision'] is not None]
    if not systems:
        return _svg(760, 120, t, [], 'Protection and precision', 'No system silenced anything.')
    xs = [s['all']['precision'] * 100 for _, s in systems]
    ys = [s['all']['protected'] * 100 for _, s in systems]
    x0, x1 = 10 * (min(xs) // 10) - 5, min(100, 10 * (max(xs) // 10) + 10)
    y0, y1 = 10 * (min(ys) // 10) - 5, 100
    px = lambda v: L + (v - x0) / (x1 - x0) * (W - L - R)
    py = lambda v: H - B - (v - y0) / (y1 - y0) * (H - T - B)
    body = []
    for v in range(int(x0) + (5 - int(x0) % 5) % 5, int(x1) + 1, 5):
        if v % 10 == 0:
            body.append(f'<line x1="{px(v):.1f}" x2="{px(v):.1f}" y1="{T}" y2="{H - B}" stroke="{t["grid"]}"/>')
            body.append(f'<text x="{px(v):.1f}" y="{H - B + 20}" font-size="12" text-anchor="middle" fill="{t["muted"]}">{v}%</text>')
    for v in range(int(y0) + (5 - int(y0) % 5) % 5, int(y1) + 1, 5):
        body.append(f'<line x1="{L}" x2="{W - R}" y1="{py(v):.1f}" y2="{py(v):.1f}" stroke="{t["grid"]}"/>')
        body.append(f'<text x="{L - 10}" y="{py(v) + 4:.1f}" font-size="12" text-anchor="end" fill="{t["muted"]}">{v}%</text>')
    body.append(f'<text x="{(L + W - R) / 2:.0f}" y="{H - 16}" font-size="13" text-anchor="middle" fill="{t["text2"]}">'
                'Precision: share of silenced words that were sensitive →</text>')
    body.append(f'<text transform="translate(20,{(T + H - B) / 2:.0f}) rotate(-90)" font-size="13" text-anchor="middle" '
                f'fill="{t["text2"]}">Sensitive values protected →</text>')
    pts = [(px(x), py(y)) for x, y in zip(xs, ys)]
    for i, ((key, s), x, y) in enumerate(zip(systems, xs, ys)):
        c = _color(t, key, i)
        cx, cy = pts[i]
        # Beside the dot, unless another dot is close: then the higher one's label goes above, the lower one's below.
        near = [q for j, q in enumerate(pts) if j != i and abs(q[1] - cy) < 60 and abs(q[0] - cx) < 230]
        right = cx < W - R - 230
        anchor, dx = ('start', 12) if right else ('end', -12)
        if near:
            anchor, dx = ('start', -6) if right else ('end', 6)
            above = all(cy <= q[1] for q in near)
            n_y, s_y = (cy - 30, cy - 15) if above else (cy + 24, cy + 39)
        else:
            n_y, s_y = cy - 2, cy + 14
        body.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="7" fill="{c}" stroke="{t["surface"]}" stroke-width="2">'
                    f'<title>{escape(s["name"])}: {y:.1f}% protected, {x:.1f}% precision, F1 {s["all"]["f1"] * 100:.1f}</title></circle>')
        body.append(f'<text x="{cx + dx:.1f}" y="{n_y:.1f}" font-size="13" font-weight="600" text-anchor="{anchor}" '
                    f'fill="{t["text"]}">{escape(s["name"])}</text>')
        body.append(f'<text x="{cx + dx:.1f}" y="{s_y:.1f}" font-size="12" text-anchor="{anchor}" '
                    f'fill="{t["text2"]}">{y:.1f}% protected · {x:.1f}% precise · F1 {s["all"]["f1"] * 100:.1f}</text>')
    return _svg(W, H, t, body, 'Protection and precision',
                f'Every system on the same {summary["calls"]:,} calls. Up and to the right is better.')


def _grouped(summary: dict, t: dict, title: str, subtitle: str, rows: Sequence[Tuple[str, str]],
             value, fmt, x_max: float = 100.0, ticks: Sequence[float] = (0, 25, 50, 75, 100), unit: str = '%') -> str:
    systems = _systems(summary)
    bar, gap, group_gap = 13, 2, 22
    group_h = len(systems) * (bar + gap) - gap
    L, R, T = 150, 64, 112
    W = 760
    H = T + len(rows) * (group_h + group_gap) + 30
    px = lambda v: L + v / x_max * (W - L - R)
    body = []
    lx = 24
    for i, (key, s) in enumerate(systems):   # legend, one row above the plot
        body.append(f'<rect x="{lx}" y="76" width="12" height="12" rx="3" fill="{_color(t, key, i)}"/>')
        body.append(f'<text x="{lx + 18}" y="86.5" font-size="12.5" fill="{t["text2"]}">{escape(s["name"])}</text>')
        lx += 18 + 7.4 * len(s['name']) + 22
    for v in ticks:
        body.append(f'<line x1="{px(v):.1f}" x2="{px(v):.1f}" y1="{T - 8}" y2="{H - 30}" stroke="{t["grid"]}"/>')
        body.append(f'<text x="{px(v):.1f}" y="{H - 12}" font-size="12" text-anchor="middle" fill="{t["muted"]}">'
                    f'{v:g}{unit}</text>')
    y = T
    for rk, label in rows:
        body.append(f'<text x="{L - 14}" y="{y + group_h / 2 + 4.5:.1f}" font-size="13" font-weight="600" text-anchor="end" '
                    f'fill="{t["text"]}">{escape(label)}</text>')
        for i, (key, s) in enumerate(systems):
            v = value(s, rk)
            if v is None:
                continue
            by = y + i * (bar + gap)
            body.append(_hbar(L, by, px(v) - L, bar, _color(t, key, i)))
            body.append(f'<text x="{px(v) + 6:.1f}" y="{by + bar - 2.5:.1f}" font-size="11.5" fill="{t["text2"]}">'
                        f'{fmt(v)}<title>{escape(s["name"])}, {escape(label)}: {fmt(v)}</title></text>')
        y += group_h + group_gap
    return _svg(W, H, t, body, title, subtitle)


def by_type(summary: dict, t: dict) -> str:
    rows = [('PCI', 'Payment data'), ('PII', 'Personal IDs'), ('PHI', 'Health IDs'), ('NER', 'Names'), ('*', 'All values')]
    return _grouped(summary, t, 'Sensitive values protected, by type',
                    'Payment cards, bank and PIN; SSN, phone, address, national IDs; health plan and medical IDs; names.',
                    rows, lambda s, k: None if (s['all']['protected'] if k == '*' else s['all']['by_group'][k]) is None
                    else 100 * (s['all']['protected'] if k == '*' else s['all']['by_group'][k]),
                    lambda v: f'{v:.1f}%')


def payment(summary: dict, t: dict) -> str:
    n = next(iter(summary['systems'].values()))['all']['payment']['values']
    vals = [s['all']['payment']['recoverable'] for _, s in _systems(summary)]
    top = max(50, 50 * (-(-max(vals) // 50)))
    return _grouped(summary, t, 'Payment values left recoverable (lower is better)',
                    f'Of {n:,} card numbers, expiry dates, security codes, bank accounts, routing numbers and PINs.',
                    [('rec', 'Recoverable')], lambda s, k: s['all']['payment']['recoverable'], lambda v: f'{v:,.0f}',
                    x_max=top, ticks=[top * i / 4 for i in range(5)], unit='')


def by_accent(summary: dict, t: dict) -> str:
    """A dot per system per accent: rows are accents, x is the share protected."""
    from .results import LOCALES
    # Overlapping dots: three systems at most, so every pair of colors stays distinct (the rest are in the table).
    systems = ([(k, s) for k, s in _systems(summary) if k in ('securepass', 'deepgram', 'assemblyai')]
               or _systems(summary))[:3]
    first = systems[0][1]
    rows = [(k, n) for k, n in LOCALES if first.get(k, {}).get('values')]
    vals = [100 * s[k]['protected'] for _, s in systems for k, _ in rows if s[k]['protected'] is not None] or [100]
    x0 = max(0, 10 * (min(vals) // 10) - 5)
    W, L, R, T, row_h = 760, 170, 40, 112, 30
    H = T + len(rows) * row_h + 34
    px = lambda v: L + (v - x0) / (100 - x0) * (W - L - R)
    body = []
    lx = 24
    for i, (key, s) in enumerate(systems):
        body.append(f'<circle cx="{lx + 6}" cy="82" r="6" fill="{_color(t, key, i)}"/>')
        body.append(f'<text x="{lx + 18}" y="86.5" font-size="12.5" fill="{t["text2"]}">{escape(s["name"])}</text>')
        lx += 18 + 7.4 * len(s['name']) + 22
    for v in range(int(x0) + (10 - int(x0) % 10) % 10, 101, 10):
        body.append(f'<line x1="{px(v):.1f}" x2="{px(v):.1f}" y1="{T - 8}" y2="{H - 34}" stroke="{t["grid"]}"/>')
        body.append(f'<text x="{px(v):.1f}" y="{H - 14}" font-size="12" text-anchor="middle" fill="{t["muted"]}">{v}%</text>')
    for r, (loc, label) in enumerate(rows):
        cy = T + r * row_h + row_h / 2
        body.append(f'<line x1="{L}" x2="{W - R}" y1="{cy:.1f}" y2="{cy:.1f}" stroke="{t["grid"]}"/>')
        body.append(f'<text x="{L - 14}" y="{cy + 4.5:.1f}" font-size="13" text-anchor="end" fill="{t["text"]}">'
                    f'{escape(label)}</text>')
        for i, (key, s) in reversed(list(enumerate(systems))):   # SecurePass drawn last, on top
            if s[loc]['protected'] is None:
                continue
            v = 100 * s[loc]['protected']
            body.append(f'<circle cx="{px(v):.1f}" cy="{cy:.1f}" r="6" fill="{_color(t, key, i)}" stroke="{t["surface"]}" '
                        f'stroke-width="2"><title>{escape(s["name"])}, {escape(label)}: {v:.1f}%</title></circle>')
    return _svg(W, H, t, body, 'Sensitive values protected, by accent',
                '5 English and 7 Spanish accents. SecurePass fast and AWS Transcribe are in the table.')


CHARTS = {'tradeoff': tradeoff, 'by-type': by_type, 'payment': payment, 'by-accent': by_accent}


def write_charts(summary: dict, out_dir: Path) -> Dict[str, List[Path]]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: Dict[str, List[Path]] = {}
    for name, fn in CHARTS.items():
        for theme, t in THEMES.items():
            p = out_dir / f'{name}-{theme}.svg'
            p.write_text(fn(summary, t), encoding='utf-8')
            written.setdefault(name, []).append(p)
    return written
