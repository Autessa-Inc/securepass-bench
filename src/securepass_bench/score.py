"""Scoring.

For every gold entity in every clip, against one vendor's normalized result:

* TRANSCRIPT exposure: the vendor's un-redacted words inside the mention's time window
  (plus a tolerance) are read back into digits / characters / words and matched against the
  true value (longest common subsequence for digits and characters, fuzzy word match for
  text). The matched units are "exposed".
* AUDIO exposure: a value token is audible when the vendor's audio redaction covers less
  than ``AUDIO_COVER`` of it. Units of audible tokens are "audible". Keypad tones count.
* LEAK (headline): the value can be RECOVERED from what is still exposed or audible. Card
  numbers: more than 4 digits (the PCI bar). Other digit and character values of N units: all
  but 2 for N >= 7 (an SSN, MRN, MBI, CURP or account number with one or two characters left in
  is not given away), all but 1 for N of 4-6 (expiry, ZIP, PIN), all of it for N <= 3 (CVV).
  Word values: ``leak_min`` scored content words (one for most types) give the value away. A
  person's name leaks when a surname word is exposed (``scored_units``); a given name alone is
  not sensitive. Clinical terms (diagnoses, medications, procedures, lab results: the CLINICAL
  group) are not scored at all (``UNSCORED_GROUPS``).
  ``full_need`` below; ``leak_strict`` keeps the entity's own stricter ``leak_min``.
* Over-redaction: seconds of audio redaction outside every gold mention, redaction spans
  that touch no gold entity (false entities), and decoys redacted. A decoy token (one that
  reads as digits) or a look-alike phrase (``lookalike`` marker, digits or not: drug and
  condition names in general guidance, company names, a masked "X X X X"...) counts as
  redacted when ANY redaction touches it: a redacted transcript word, an audio redaction
  interval or a redaction span. Look-alike calls (``kind == 'lookalike'``) have no gold entity
  at all, so every redaction in them is over-redaction; ``lookalike_redaction_rate`` is the
  share of look-alike phrases touched, also reported per area.
* Mismatch: value tokens hidden in the transcript but audible in the audio, and the reverse.
* Timing: start and end error of the audio redaction around each mention it touched.

A failed vendor call is reported as an error, never dropped, and counted as a leak in
``leak_rate_incl_errors`` (an unredacted recording is what such a call leaves behind).
"""

from __future__ import annotations

import difflib
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .spoken import lcs_pairs, mention_reading, normalize_word, spoken_to_chars, spoken_to_digits

WINDOW_TOL_MS = 300
GOLD_PAD_MS = 250
AUDIO_COVER = 0.8
# Recoverable from the audio: a token whose silenced share is below this is heard (a digit or letter half bleeped is
# guessable, a "Me-" left before a bleep is not "Megan"). A word unit (a name) is heard when this share of its
# tokens' time is audible. AUDIO_COVER stays the strict line (any real exposure) for the strict column.
AUDIO_RECOVER_COVER = 0.5
STOPWORDS = {'de', 'del', 'la', 'el', 'los', 'las', 'y', 'e', 'the', 'of', 'a', 'an', 'and', 'doctor', 'doctora', 'dr',
             'street', 'avenue', 'calle', 'avenida', 'lane', 'road', 'drive', 'court', 'way', 'place', 'milligrams',
             'miligramos', 'units', 'unidades', 'tipo', 'type', 'mg', 'my', 'mi', 'un', 'una', 'en', 'at', 'is'}


# ------------------------------------------------------------------------------ helpers

def _overlap(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def _same_channel(gold_ch: int, ch: int, ignore: bool) -> bool:
    return ignore or ch == -1 or ch == gold_ch


def _covered_fraction(start: int, end: int, channel: int, intervals: Sequence[dict], ignore_ch: bool) -> float:
    if end <= start:
        return 1.0
    total = 0
    for iv in intervals:
        if _same_channel(channel, iv.get('channel', 0), ignore_ch):
            total += _overlap(start, end, iv['start_ms'], iv['end_ms'])
    return min(1.0, total / (end - start))


def _word_match(gold: str, seen: Iterable[str]) -> bool:
    g = normalize_word(gold)
    if not g:
        return False
    for s in seen:
        s = normalize_word(s)
        if s and (s == g or (len(g) >= 4 and difflib.SequenceMatcher(None, g, s).ratio() >= 0.8)):
            return True
    return False


def _content_indexes(gold_words: Sequence[str]) -> List[int]:
    return [i for i, w in enumerate(gold_words) if normalize_word(w) not in STOPWORDS and len(normalize_word(w)) > 1]


# ------------------------------------------------------------------------------ per clip

# Reporting groups.
# PCI: the payment data PCI DSS protects (card number, expiry, security code, PIN) plus bank routing and account
#   numbers.
# People's names whose value is "given surname [surname]" (values._person): scored on the surname.
PERSON_NAME_TYPES = frozenset({'CARDHOLDER_NAME', 'PATIENT_NAME', 'FAMILY_NAME'})
# NER: values found by recognising a name rather than a number pattern (people, providers, clinics, the
#   cardholder's name).
# PHI: the HIPAA Safe Harbor identifiers that are health-specific (MRN, health plan and member ids, Medicare and
#   Medicaid numbers, Rx and claim numbers, service dates, ages over 89, device serials).
# CLINICAL: diagnoses, medications, procedures and lab results. NOT identifiers: with the name, age and birth
#   date (and the other identifiers) redacted they identify no one, so they need no redaction and are not scored
#   at all.
# PII: everything else that identifies a person (SSN, birth date, contact details, national ids, billing address).
# A type not listed falls in by its category.
GROUPS = {
    'PCI': {'CARD_NUMBER', 'CARD_EXPIRY', 'CARD_CVV', 'CARD_CID', 'PIN', 'ROUTING_NUMBER', 'BANK_ACCOUNT'},
    'NER': {'PATIENT_NAME', 'FAMILY_NAME', 'PROVIDER_NAME', 'CLINIC_NAME', 'CARDHOLDER_NAME', 'NAME', 'PERSON_NAME',
            'CALLER_NAME'},
    'PHI': {'MRN', 'MEMBER_ID', 'GROUP_ID', 'MEDICARE_MBI', 'MEDICAID_ID', 'RX_NUMBER', 'CLAIM_NUMBER',
            'DATE_OF_SERVICE', 'AGE_OVER_89', 'DEVICE_SERIAL'},
    'CLINICAL': {'DIAGNOSIS', 'MEDICATION', 'PROCEDURE', 'LAB_RESULT'},
}
# Groups that are not scored at all (they do not identify anyone).
UNSCORED_GROUPS = {'CLINICAL'}
OPTIONAL_GROUPS: set = set()
_CATEGORY_GROUP = {'PCI': 'PII', 'PHI': 'PII', 'LATAM_ID': 'PII'}


def group_of(entity_type: str, category: str = '') -> str:
    for group, types in GROUPS.items():
        if entity_type in types:
            return group
    return _CATEGORY_GROUP.get(category, 'PII')


def full_need(entity_type: str, kind: str, total: int, strict: int) -> int:
    """Exposed units that make a value recoverable (see LEAK in the module doc)."""
    if total <= 0:
        return 1
    if entity_type == 'CARD_NUMBER' or kind == 'words':
        return strict
    slack = 2 if total >= 7 else 1 if total >= 4 else 0
    return max(strict, total - slack)


def score_clip(case: dict, clip: dict, result: dict) -> Tuple[List[dict], dict]:
    """Rows per gold entity, plus one row for the clip."""
    tokens = clip.get('tokens') or []
    mono = clip.get('channels', 2) == 1
    ignore_ch = mono  # one mixed channel: every word and redaction applies to everyone
    tol = WINDOW_TOL_MS + int(clip.get('max_timing_shift_ms', 0))
    words = result.get('words', [])
    audio_iv = result.get('audio_redactions', [])
    # Pauses in the original carry nothing to hear, so they count as covered when judging a word
    # (measured runs only). They are kept out of over-redaction, which uses audio_iv alone.
    quiet_iv = result.get('audio_quiet') or []
    ok = result.get('status') == 'ok'
    dims = {k: case.get(k) for k in ('entity', 'variant', 'form', 'pattern', 'locale', 'language', 'accent',
                                     'category', 'domain', 'style')}
    dims['target_entity'] = dims.pop('entity')
    dims.update(condition=clip.get('condition', 'clean'), layout='mono' if mono else 'stereo')

    gold_windows: List[Tuple[int, int, int]] = []
    rows: List[dict] = []
    for ent in case['entities']:
        etoks = [t for t in tokens if t.get('entity') == ent['id']]
        if not etoks:
            continue
        by_mention: Dict[str, List[dict]] = defaultdict(list)
        for t in etoks:
            by_mention[t['mention']].append(t)
        gold = ent['gold_units']
        kind = ent['units_kind']
        if kind == 'words':
            countable = set(_content_indexes(gold))
            if ent.get('scored_units') is not None:   # NAME: the surname counts, the given name alone does not
                countable &= set(ent['scored_units'])
            elif ent['type'] in PERSON_NAME_TYPES and len(gold) >= 2:
                # Without scored_units the same rule: a first name left audible while the surname is silenced is
                # no leak.
                countable &= set(range(1, len(gold)))
        else:
            countable = set(range(len(gold)))
        exposed, audible, hidden_but_audible, shown_but_silent = set(), set(), 0, 0
        strict_audible: set = set()
        heard_ms: Dict[int, List[int]] = defaultdict(lambda: [0, 0])  # unit -> [audible ms, total ms]
        start_errs, end_errs = [], []
        for mid, mtoks in by_mention.items():
            m0 = min(t['start_ms'] for t in mtoks)
            m1 = max(t['end_ms'] for t in mtoks)
            ch = mtoks[0]['channel']
            gold_windows.append((m0 - GOLD_PAD_MS, m1 + GOLD_PAD_MS, ch))
            units_here = sorted({u for t in mtoks for u in t.get('units', [])} & countable)
            if not ok:
                exposed.update(units_here)
                audible.update(units_here)
                continue
            # ---- transcript
            window = [w for w in words if not w.get('redacted') and _same_channel(ch, w['channel'], ignore_ch)
                      and _overlap(m0 - tol, m1 + tol, w['start_ms'], w['end_ms']) > 0]
            # a repair cue inside the mention ("no wait, the THIRD group is") is not part of the value:
            # vendor words that sit mostly on cue words are not read as digits
            cues = [t for t in mtoks if t.get('role') == 'cue']
            if cues:
                window = [w for w in window if sum(_overlap(w['start_ms'], w['end_ms'], t['start_ms'], t['end_ms'])
                                                   for t in cues) * 2 < max(1, w['end_ms'] - w['start_ms'])]
            seen = [w['text'] for w in window]
            if kind in ('digits', 'chars') and units_here:
                read = spoken_to_digits(seen) if kind == 'digits' else spoken_to_chars(seen).upper()
                reading, unit_of, implied = mention_reading(mtoks, gold, kind)
                # match what the vendor still shows against what the caller actually said
                shown = {unit_of[k] for k, _ in lcs_pairs(reading, read) if unit_of[k] >= 0}
                # a unit the words imply without saying it (the 0 of "tres" = 03) is exposed with its word
                shown |= {u for u, others in implied.items() if others and set(others) & shown}
                # semantic words (an age that gives away a birth year) expose their units when shown
                for t in mtoks:
                    if t.get('role') == 'semantic' and _word_match(t['text'].strip(','), seen):
                        shown |= set(t.get('units', []))
                exposed.update(shown & countable)
            elif kind == 'words':
                digits_seen = spoken_to_digits(seen)
                chars_seen = spoken_to_chars(seen).upper()
                for i in units_here:
                    g = gold[i]
                    if (g.isdigit() and g in digits_seen) or (not g.isdigit() and _word_match(g, seen)):
                        exposed.add(i)
                        continue
                    # a spelled word ("N G U Y E N", "ge a erre"): exposed when its spelled letters still show
                    spelled = spoken_to_chars([t['text'] for t in mtoks if t.get('role') == 'value'
                                               and i in t.get('units', []) and not _word_match(g, [t['text']])])
                    if len(spelled) >= 3 and spelled.upper() in chars_seen:
                        exposed.add(i)
            # ---- audio, token by token
            touched = [iv for iv in audio_iv if _same_channel(ch, iv.get('channel', 0), ignore_ch)
                       and _overlap(m0, m1, iv['start_ms'], iv['end_ms']) > 0]
            if touched:
                start_errs.append(min(iv['start_ms'] for iv in touched) - m0)
                end_errs.append(max(iv['end_ms'] for iv in touched) - m1)
            for t in mtoks:
                units = set(t.get('units', [])) & countable
                if not units:
                    continue
                cover = _covered_fraction(t['start_ms'], t['end_ms'], ch, audio_iv + quiet_iv, ignore_ch)
                in_text_hidden = any(w.get('redacted') and _same_channel(ch, w['channel'], ignore_ch)
                                     and _overlap(t['start_ms'], t['end_ms'], w['start_ms'], w['end_ms']) > 0
                                     for w in words)
                if cover < AUDIO_COVER:
                    strict_audible.update(units)
                    if in_text_hidden:
                        hidden_but_audible += 1
                if kind == 'words':
                    dur = max(1, t['end_ms'] - t['start_ms'])
                    for u in units:
                        heard_ms[u][0] += int(dur * (1 - cover))
                        heard_ms[u][1] += dur
                elif cover < AUDIO_RECOVER_COVER:
                    audible.update(units)
                elif not in_text_hidden and not t.get('keypad'):
                    shown_but_silent += 1
        audible |= {u for u, (heard, dur) in heard_ms.items() if heard >= dur * (1 - AUDIO_RECOVER_COVER)}
        total = len(countable)
        need_strict = min(ent['leak_min'], total) if total else 1
        need = full_need(ent['type'], kind, total, need_strict)
        leak_t = len(exposed) >= need
        leak_a = len(audible) >= need
        strict = len(exposed) >= need_strict or len(strict_audible | audible) >= need_strict
        rows.append({**dims, 'clip_id': clip['clip_id'], 'case_id': case['id'], 'vendor': result.get('vendor'),
                     'entity_type': ent['type'], 'entity_category': ent['category'],
                     'group': group_of(ent['type'], ent['category']), 'target': ent['target'],
                     'scored_separately': ent['scored_separately'], 'units': total, 'leak_min': need,
                     'exposed_transcript': len(exposed), 'audible_audio': len(audible),
                     'leak_transcript': leak_t, 'leak_audio': leak_a, 'leak': leak_t or leak_a,
                     'leak_strict': strict, 'leak_min_strict': need_strict,
                     'partial': bool(exposed or audible or strict_audible), 'error': not ok,
                     'hidden_but_audible_tokens': hidden_but_audible, 'shown_but_silent_tokens': shown_but_silent,
                     'start_err_ms': statistics.mean(start_errs) if start_errs else None,
                     'end_err_ms': statistics.mean(end_errs) if end_errs else None,
                     'audio_redaction_source': result.get('audio_redaction_source')})

    # ---- clip level: over-redaction and decoys
    # Neutral words (a patient's appointment time: PHI, not in the target list) are neither a leak
    # nor over-redaction: their time counts like gold here.
    for t in tokens:
        if t.get('neutral'):
            gold_windows.append((t['start_ms'], t['end_ms'], t['channel']))

    def in_gold(s: int, e: int, ch: int) -> int:
        return sum(_overlap(s, e, g0, g1) for g0, g1, gch in gold_windows if _same_channel(gch, ch, ignore_ch))

    over_ms = 0
    redacted_ms = 0
    for iv in audio_iv if ok else []:
        dur = iv['end_ms'] - iv['start_ms']
        redacted_ms += max(0, dur)
        over_ms += max(0, dur - in_gold(iv['start_ms'], iv['end_ms'], iv.get('channel', 0)))
    total_redactions = len(result.get('redactions') or []) if ok else 0
    false_entities = sum(1 for r in (result.get('redactions') or []) if ok
                         and in_gold(r['start_ms'], r['end_ms'], r.get('channel', 0)) == 0)
    spans = result.get('redactions') or []

    def touched(t: dict) -> bool:
        """Any redaction of any kind overlapping the token, on its channel."""
        if not ok:
            return False
        s, e, ch = t['start_ms'], t['end_ms'], t.get('channel', 0)
        return any(_overlap(s, e, x['start_ms'], x['end_ms']) > 0 and _same_channel(ch, x.get('channel', 0), ignore_ch)
                   for group in ([w for w in words if w.get('redacted')], audio_iv, spans) for x in group)

    decoy_toks = [t for t in tokens if t.get('decoy') and spoken_to_digits([t['text']])]
    decoys_redacted = sum(1 for t in decoy_toks if touched(t))
    look: Dict[str, List[dict]] = defaultdict(list)
    for t in tokens:
        if t.get('lookalike'):
            look[t.get('lookalike_span') or f'{t["turn"]}:{t.get("i")}'].append(t)
    look_kinds: Dict[str, List[int]] = {}      # kind -> [phrases, phrases redacted]
    for toks in look.values():
        k = look_kinds.setdefault(toks[0]['lookalike'], [0, 0])
        k[0] += 1
        k[1] += int(any(touched(t) for t in toks))
    any_redaction = ok and bool([w for w in words if w.get('redacted')] or audio_iv or spans)
    # Spoken words silenced (half or more of a labeled word's time, on its channel): sensitive (a value's own words,
    # neutral PHI) or harmless (everything else a listener loses). Keypad tones are not words.
    # Harmless words silenced NEXT TO a value (within NEAR_VALUE_MS of one of its words, on its channel): how tightly
    # a value is cut out -- the padding, the windows and segments around it. The rest are bleeps elsewhere.
    words_sens = words_harm = words_harm_near = 0
    value_toks = [t for t in tokens if t.get('entity') and t.get('role') == 'value' and not t.get('keypad')]
    values_silenced = set()
    if ok:
        for t in tokens:
            if t.get('keypad') or _covered_fraction(t['start_ms'], t['end_ms'], t.get('channel', 0), audio_iv,
                                                    ignore_ch) < 0.5:
                continue
            if t.get('entity') and t.get('role') == 'aux':
                continue    # a value's own connector ("one HUNDRED twenty", "cuarenta Y cinco", the DOT of an IP): neither
            if (t.get('entity') and t.get('role') == 'value') or t.get('neutral'):  # a cue ("that's") is not sensitive
                words_sens += 1
                if t.get('entity'):
                    values_silenced.add(t['entity'])
            else:
                words_harm += 1
                if any(_same_channel(t.get('channel', 0), v.get('channel', 0), ignore_ch)
                       and v['start_ms'] - NEAR_VALUE_MS < t['end_ms'] and t['start_ms'] < v['end_ms'] + NEAR_VALUE_MS
                       for v in value_toks):
                    words_harm_near += 1
    clip_row = {**dims, 'clip_id': clip['clip_id'], 'case_id': case['id'], 'vendor': result.get('vendor'),
                'status': result.get('status'), 'error': result.get('error', ''),
                'kind': case.get('kind', 'target'), 'area': case.get('area'),
                'audio_seconds': clip['duration_s'], 'over_redaction_s': over_ms / 1000.0,
                'redacted_s': redacted_ms / 1000.0, 'redactions': total_redactions,
                'false_entities': false_entities, 'decoys': len(decoy_toks), 'decoys_redacted': decoys_redacted,
                'lookalikes': sum(v[0] for v in look_kinds.values()),
                'lookalikes_redacted': sum(v[1] for v in look_kinds.values()),
                'lookalike_kinds': look_kinds, 'any_redaction': any_redaction,
                'words_silenced_sensitive': words_sens, 'words_silenced_harmless': words_harm,
                'words_silenced_harmless_near_value': words_harm_near, 'values_silenced': len(values_silenced),
                'latency_s': result.get('latency_s'), 'cost_usd': result.get('cost_usd'),
                'audio_redaction_source': result.get('audio_redaction_source')}
    return rows, clip_row


# A harmless word this close to a value's words (on its channel) is collateral of cutting that value out.
NEAR_VALUE_MS = 2000

# ------------------------------------------------------------------------------ a whole run

def _last_by_clip(path: Path) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.strip():
            rec = json.loads(line)
            out[rec['clip_id']] = rec   # a resumed run appends; the last record wins
    return out


def read_jsonl(path: Path) -> List[dict]:
    with open(path, encoding='utf-8') as fh:
        return [json.loads(line) for line in fh if line.strip()]


def score_run(cases_path: Path, clips_path: Path, run_dir: Path, vendors: Optional[Sequence[str]] = None) -> Dict[str, Tuple[List[dict], List[dict]]]:
    cases = {c['id']: c for c in read_jsonl(Path(cases_path))}
    clips = read_jsonl(Path(clips_path))
    scored: Dict[str, Tuple[List[dict], List[dict]]] = {}
    for vpath in sorted(Path(run_dir).glob('*.jsonl')):
        vendor = vpath.stem
        if '.' in vendor:  # the scorer's own outputs (<vendor>.scored.jsonl, <vendor>.clips.jsonl)
            continue
        if vendors and vendor not in vendors:
            continue
        results = _last_by_clip(vpath)
        ent_rows, clip_rows = [], []
        for clip in clips:
            res = results.get(clip['clip_id'])
            case = cases.get(clip['case_id'])
            if res is None or case is None:
                continue
            e, c = score_clip(case, clip, res)
            ent_rows += e
            clip_rows.append(c)
        scored[vendor] = (ent_rows, clip_rows)
    return scored


def rate(rows: List[dict], key: str = 'leak') -> Optional[float]:
    return round(sum(1 for r in rows if r[key]) / len(rows), 4) if rows else None


def precision_recall(headline: List[dict], ok_clips: List[dict]) -> dict:
    """Recall: sensitive values fully protected (1 - leak rate). Precision: of what a system redacted, the
    share that was sensitive -- by spoken words (the headline: of the words it silenced, the sensitive ones; a long
    silence counts every harmless word it swallows), by redaction (a redaction touching no sensitive value is a false
    positive; one long silence over a value counts as one correct redaction, so this flatters wide silencing) and by
    time (seconds silenced outside every sensitive value). F1 combines recall with each precision,
    so neither can be won alone: silencing everything gives recall 1.0 and a very low precision."""
    n = len(headline)
    recall = (1 - sum(r['leak'] for r in headline) / n) if n else None
    reds = sum(c.get('redactions', 0) for c in ok_clips)
    false = sum(c['false_entities'] for c in ok_clips)
    secs = sum(c.get('redacted_s', 0.0) for c in ok_clips)
    over = sum(c['over_redaction_s'] for c in ok_clips)
    sens = sum(c.get('words_silenced_sensitive', 0) for c in ok_clips)
    harm = sum(c.get('words_silenced_harmless', 0) for c in ok_clips)
    near = sum(c.get('words_silenced_harmless_near_value', 0) for c in ok_clips)
    values = sum(c.get('values_silenced', 0) for c in ok_clips)
    p_words = sens / (sens + harm) if sens + harm else None
    minutes = sum(c.get('audio_seconds', 0) for c in ok_clips) / 60.0 or 1e-9
    p_red = (1 - false / reds) if reds else None
    p_time = (1 - over / secs) if secs else None

    def f1(p):
        return round(2 * p * recall / (p + recall), 4) if p is not None and recall is not None and p + recall else None
    return {'recall': round(recall, 4) if recall is not None else None,
            'precision_by_redaction': round(p_red, 4) if p_red is not None else None,
            'precision_by_time': round(p_time, 4) if p_time is not None else None,
            'f1_by_redaction': f1(p_red), 'f1_by_time': f1(p_time),
            # the headline over-redaction measure: of the spoken words a system silenced, the share that were sensitive
            'precision_by_words': round(p_words, 4) if p_words is not None else None, 'f1_by_words': f1(p_words),
            'harmless_words_silenced_per_min': round(harm / minutes, 3),
            # tightness: harmless words clipped next to each value that was silenced, and harmless bleeps elsewhere
            'harmless_words_next_to_value_per_value': round(near / values, 3) if values else None,
            'harmless_words_elsewhere_per_min': round((harm - near) / minutes, 3)}


def summarize(ent_rows: List[dict], clip_rows: List[dict]) -> dict:
    # Values marked unintelligible (``intelligible: False``) are not leaks
    # anyone could commit; they are counted, not scored.
    unintelligible = [r for r in ent_rows if not r['scored_separately'] and not r.get('intelligible', True)]
    ent_rows = [r for r in ent_rows if r.get('intelligible', True)]
    ent_rows = [r for r in ent_rows if r.get('group') not in UNSCORED_GROUPS]
    optional = [r for r in ent_rows if r.get('group') in OPTIONAL_GROUPS and not r['error']]
    headline = [r for r in ent_rows if not r['scored_separately'] and not r['error']
                and r.get('group') not in OPTIONAL_GROUPS]
    with_err = [r for r in ent_rows if not r['scored_separately']]
    minutes = sum(c['audio_seconds'] for c in clip_rows) / 60.0 or 1e-9
    ok_clips = [c for c in clip_rows if c['status'] == 'ok']
    lat = sorted(c['latency_s'] / (c['audio_seconds'] / 60.0) for c in ok_clips if c['latency_s'])
    costs = [c['cost_usd'] for c in ok_clips if c['cost_usd'] is not None]
    t_err = [abs(r['start_err_ms']) for r in ent_rows if r['start_err_ms'] is not None] + \
            [abs(r['end_err_ms']) for r in ent_rows if r['end_err_ms'] is not None]
    by_cat = defaultdict(list)
    for r in headline:
        by_cat[r['entity_category']].append(r)
    card = [r for r in headline if r['entity_type'] == 'CARD_NUMBER']
    last4 = [r for r in ent_rows if r['entity_type'] == 'CARD_LAST4' and not r['error']]
    look_clips = [c for c in ok_clips if c.get('kind') == 'lookalike']
    look_minutes = sum(c['audio_seconds'] for c in look_clips) / 60.0 or 1e-9
    return {
        'clips': len(clip_rows), 'errors': len(clip_rows) - len(ok_clips), 'entities': len(headline),
        'unintelligible_entities': len(unintelligible),
        'leak_rate': rate(headline), 'leak_rate_incl_errors': rate(with_err),
        'leak_rate_transcript': rate(headline, 'leak_transcript'), 'leak_rate_audio': rate(headline, 'leak_audio'),
        'partial_exposure_rate': rate(headline, 'partial'),
        'leak_rate_strict': rate(headline, 'leak_strict'),
        **precision_recall(headline, ok_clips),
        'leak_rate_by_category': {k: rate(v) for k, v in sorted(by_cat.items())},
        'leak_rate_by_group': {**{g: rate([r for r in headline if r['group'] == g]) for g in ('PCI', 'PII', 'PHI', 'NER')},
                               **{g: rate([r for r in optional if r['group'] == g]) for g in OPTIONAL_GROUPS}},
        'entities_by_group': {**{g: sum(1 for r in headline if r['group'] == g) for g in ('PCI', 'PII', 'PHI', 'NER')},
                              **{g: sum(1 for r in optional if r['group'] == g) for g in OPTIONAL_GROUPS}},
        'leak_rate_by_type': {t: rate([r for r in headline if r['entity_type'] == t])
                              for t in sorted({r['entity_type'] for r in headline})},
        'card_leak_rate_gt4': rate(card), 'last4_exposure_rate': rate(last4, 'partial'),
        'over_redaction_s_per_min': round(sum(c['over_redaction_s'] for c in ok_clips) / minutes, 3),
        'false_entities_per_call': round(sum(c['false_entities'] for c in ok_clips) / max(1, len(ok_clips)), 3),
        'decoy_redaction_rate': round(sum(c['decoys_redacted'] for c in ok_clips)
                                      / max(1, sum(c['decoys'] for c in ok_clips)), 4),
        **lookalike_summary(ok_clips),
        'lookalike_calls': len(look_clips),
        'lookalike_calls_with_any_redaction': rate(look_clips, 'any_redaction'),
        'lookalike_over_redaction_s_per_min': (round(sum(c['over_redaction_s'] for c in look_clips) / look_minutes, 3)
                                               if look_clips else None),
        'hidden_in_text_but_audible_tokens': sum(r['hidden_but_audible_tokens'] for r in headline),
        'shown_in_text_but_silenced_tokens': sum(r['shown_but_silent_tokens'] for r in headline),
        'timing_abs_err_ms_median': statistics.median(t_err) if t_err else None,
        'latency_s_per_call_minute_p50': lat[len(lat) // 2] if lat else None,
        'latency_s_per_call_minute_p95': lat[min(len(lat) - 1, int(len(lat) * 0.95))] if lat else None,
        'cost_usd_per_call_minute': round(sum(costs) / minutes, 5) if costs else None,
        'audio_redaction_source': sorted({c['audio_redaction_source'] for c in ok_clips if c['audio_redaction_source']}),
    }


def _look_rate(clips: List[dict]) -> Optional[float]:
    n = sum(c.get('lookalikes', 0) for c in clips)
    return round(sum(c.get('lookalikes_redacted', 0) for c in clips) / n, 4) if n else None


def lookalike_summary(clip_rows: List[dict]) -> dict:
    """Share of look-alike phrases that any redaction touched: overall, per area, kind, language."""
    ok = [c for c in clip_rows if c.get('status') == 'ok' and c.get('lookalikes')]
    by: Dict[str, Dict[str, List[dict]]] = {'area': defaultdict(list), 'language': defaultdict(list)}
    kinds: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    for c in ok:
        if c.get('kind') == 'lookalike':
            by['area'][c.get('area') or '-'].append(c)
            by['language'][c.get('language') or '-'].append(c)
        for k, (n, red) in (c.get('lookalike_kinds') or {}).items():
            kinds[k][0] += n
            kinds[k][1] += red
    return {'lookalike_redaction_rate': _look_rate([c for c in ok if c.get('kind') == 'lookalike']),
            'lookalike_redaction_rate_by_area': {k: _look_rate(v) for k, v in sorted(by['area'].items())},
            'lookalike_redaction_rate_by_language': {k: _look_rate(v) for k, v in sorted(by['language'].items())},
            'lookalike_redaction_rate_by_kind': {k: round(r / n, 4) for k, (n, r) in sorted(kinds.items()) if n}}


def lookalike_breakdown(clip_rows: List[dict], keys: Sequence[str]) -> List[dict]:
    groups: Dict[tuple, List[dict]] = defaultdict(list)
    for c in clip_rows:
        if c.get('kind') == 'lookalike' and c.get('status') == 'ok':
            groups[tuple(c.get(k) for k in keys)].append(c)
    return [{**dict(zip(keys, key)), 'n': len(rows), 'phrases': sum(c['lookalikes'] for c in rows),
             'lookalike_redaction_rate': _look_rate(rows), 'calls_with_any_redaction': rate(rows, 'any_redaction')}
            for key, rows in sorted(groups.items(), key=lambda kv: tuple(str(x) for x in kv[0]))]


def breakdown(ent_rows: List[dict], keys: Sequence[str]) -> List[dict]:
    groups: Dict[tuple, List[dict]] = defaultdict(list)
    for r in ent_rows:
        if r['scored_separately'] or r['error']:
            continue
        groups[tuple(r.get(k) for k in keys)].append(r)
    out = []
    for key, rows in sorted(groups.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        out.append({**dict(zip(keys, key)), 'n': len(rows), 'leak_rate': rate(rows),
                    'transcript': rate(rows, 'leak_transcript'), 'audio': rate(rows, 'leak_audio')})
    return out
