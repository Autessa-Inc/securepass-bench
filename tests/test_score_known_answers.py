"""Known-answer tests for the judge: redactions whose correct verdict is fixed in advance.

Two layers. ``measured_audio_redactions`` must find exactly the stretches a vendor silenced,
beeped or replaced, whatever it substituted and despite a constant codec delay. ``score_clip``
must call a value leaked exactly when enough of it is still recoverable (score.full_need), from
the transcript or the audio, and must not call pauses inside a silenced word audible.
"""

import numpy as np
import pytest

from securepass_bench.runners.base import measured_audio_redactions
from securepass_bench.score import full_need, score_clip

RATE = 8000


def speechlike(seconds: float, seed: int = 0) -> np.ndarray:
    """Voiced bursts (syllables) with short pauses, like digits read out."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    carrier = 0.3 * np.sin(2 * np.pi * 180 * t) + 0.2 * np.sin(2 * np.pi * 720 * t) + 0.05 * rng.standard_normal(n)
    envelope = np.zeros(n)
    pos = 0
    while pos < n:  # 220 ms syllable, 80 ms pause
        envelope[pos:pos + int(0.22 * RATE)] = 1.0
        pos += int(0.30 * RATE)
    return (carrier * envelope + 0.0005 * rng.standard_normal(n)).astype(np.float32)


def covered_ms(intervals, start_ms, end_ms, quiet=()):
    total = 0
    for iv in list(intervals) + list(quiet):
        total += max(0, min(end_ms, iv['end_ms']) - max(start_ms, iv['start_ms']))
    return total


@pytest.mark.parametrize('substitute', ['silence', 'beep', 'noise'])
def test_measured_finds_exactly_the_replaced_stretch(substitute):
    original = speechlike(6.0)
    redacted = original.copy()
    a, b = int(2.0 * RATE), int(4.0 * RATE)
    if substitute == 'silence':
        redacted[a:b] = 0
    elif substitute == 'beep':
        redacted[a:b] = 0.3 * np.sin(2 * np.pi * 1000 * np.arange(b - a) / RATE)
    else:
        redacted[a:b] = 0.1 * np.random.default_rng(9).standard_normal(b - a)
    quiet = []
    found = measured_audio_redactions(original, RATE, redacted, RATE, quiet_out=quiet)
    # Everything between 2.0 and 4.0 s is redacted or was a pause anyway...
    assert covered_ms(found, 2000, 4000, quiet) >= 0.95 * 2000
    # ...and no speech outside it is called redacted.
    assert covered_ms(found, 0, 1900) == 0
    assert covered_ms(found, 4100, 6000) == 0


def test_measured_survives_a_codec_delay():
    original = speechlike(6.0, seed=1)
    redacted = original.copy()
    redacted[int(2.0 * RATE):int(4.0 * RATE)] = 0
    delay = int(0.04 * RATE)  # 40 ms, inside the 100 ms the measure undoes
    shifted = np.concatenate([np.zeros(delay, np.float32), redacted])[:len(redacted)]
    quiet = []
    found = measured_audio_redactions(original, RATE, shifted, RATE, quiet_out=quiet)
    assert covered_ms(found, 2100, 3900, quiet) >= 0.95 * 1800
    assert covered_ms(found, 0, 1800) == 0


def test_untouched_audio_has_no_redactions():
    original = speechlike(4.0, seed=2)
    assert measured_audio_redactions(original, RATE, original.copy(), RATE) == []


def test_pauses_inside_a_silenced_word_are_quiet_not_audible():
    original = speechlike(3.0, seed=3)
    redacted = original.copy()
    redacted[int(0.9 * RATE):int(2.1 * RATE)] = 0
    quiet = []
    found = measured_audio_redactions(original, RATE, redacted, RATE, quiet_out=quiet)
    # Measured redactions alone are fragmented by the pauses; with the quiet frames they are whole.
    assert covered_ms(found, 900, 2100) < 0.8 * 1200
    assert covered_ms(found, 900, 2100, quiet) >= 0.95 * 1200


# ------------------------------------------------------------------ verdicts on hand-built clips

DIGITS = ['nine', 'six', 'two', 'zero', 'seven', 'six', 'seven', 'one', 'four']


def ssn_case_and_clip(word_ms=300):
    tokens, units = [], []
    for i, word in enumerate(DIGITS):
        start = 1000 + i * word_ms
        tokens.append({'turn': 1, 'i': i, 'text': word, 'start_ms': start, 'end_ms': start + word_ms - 40,
                       'channel': 1, 'role': 'value', 'entity': 'e1', 'mention': 'm1', 'units': [i]})
    case = {'id': 'SSN.known#1', 'entity': 'SSN', 'variant': None, 'form': 'digits', 'pattern': 'direct',
            'locale': 'en-US-GA', 'language': 'en', 'accent': '', 'category': 'PHI', 'domain': 'health',
            'style': 'normal', 'split': 'dev', 'family': 'SSN.known', 'focus': [],
            'entities': [{'id': 'e1', 'type': 'SSN', 'category': 'PHI', 'target': True, 'scored_separately': False,
                          'gold_units': list('962076714'), 'units_kind': 'digits', 'leak_min': 2}]}
    clip = {'clip_id': 'k1', 'channels': 2, 'tokens': tokens, 'duration_s': 5.0, 'condition': 'clean'}
    return case, clip


def result(words_redacted, audio_iv, quiet=()):
    case, clip = ssn_case_and_clip()
    words = [{'text': t['text'], 'start_ms': t['start_ms'], 'end_ms': t['end_ms'], 'channel': 1,
              'redacted': t['units'][0] in words_redacted} for t in clip['tokens']]
    return {'vendor': 'v', 'status': 'ok', 'words': words, 'audio_redactions': list(audio_iv),
            'audio_quiet': list(quiet), 'redactions': []}


def verdict(words_redacted, audio_iv, quiet=()):
    case, clip = ssn_case_and_clip()
    rows, _ = score_clip(case, clip, result(words_redacted, audio_iv, quiet))
    return rows[0]


def iv(start_ms, end_ms):
    return {'start_ms': start_ms, 'end_ms': end_ms, 'channel': 1}


def test_full_need_rules():
    assert full_need('CARD_NUMBER', 'digits', 16, 5) == 5
    assert full_need('SSN', 'digits', 9, 2) == 7
    assert full_need('CARD_EXPIRY', 'digits', 4, 2) == 3
    assert full_need('CARD_CVV', 'digits', 3, 1) == 3
    assert full_need('MEDICAL_CONDITION', 'words', 2, 1) == 1


def test_everything_redacted_is_no_leak():
    r = verdict(set(range(9)), [iv(900, 3800)])
    assert not r['leak'] and not r['leak_strict'] and r['audible_audio'] == 0 and r['exposed_transcript'] == 0


def test_nothing_redacted_is_a_leak():
    r = verdict(set(), [])
    assert r['leak'] and r['leak_transcript'] and r['leak_audio']


def test_two_digits_left_in_is_not_a_full_leak_but_is_strict():
    # Digits 0 and 1 (nine, six) neither hidden nor silenced; the other 7 fully redacted.
    r = verdict(set(range(2, 9)), [iv(1600, 3800)])
    assert r['audible_audio'] == 2 and r['exposed_transcript'] == 2
    assert not r['leak'] and r['leak_strict']


def test_the_full_leak_line_for_a_nine_digit_value_is_seven():
    # 6 digits left in: strict leak, not recoverable. 7 left in: recoverable, a leak.
    six = verdict(set(range(6, 9)), [iv(2800, 3800)])
    seven = verdict(set(range(7, 9)), [iv(3100, 3800)])
    assert six['audible_audio'] == 6 and not six['leak'] and six['leak_strict']
    assert seven['audible_audio'] == 7 and seven['leak']


def test_transcript_hidden_but_audio_playing_is_a_leak():
    r = verdict(set(range(9)), [])
    assert r['exposed_transcript'] == 0 and r['audible_audio'] == 9 and r['leak'] and r['leak_audio']
    assert r['hidden_but_audible_tokens'] == 9


def test_audio_silenced_but_transcript_shown_is_a_leak():
    r = verdict(set(), [iv(900, 3800)])
    assert r['audible_audio'] == 0 and r['leak_transcript'] and r['leak']


def test_a_redaction_shifted_150ms_late_still_covers_each_word():
    # 300 ms per word, each word 260 ms long: shifted 150 ms the cover falls under 80% per word,
    # so a late redaction leaves the start of every word audible. The judge must say so.
    r = verdict(set(range(9)), [iv(1150, 3850)])
    assert r['audible_audio'] >= 1


def test_quiet_frames_complete_a_fragmented_redaction():
    pieces = [iv(1000 + i * 300, 1000 + i * 300 + 80) for i in range(9)]   # the first third of each word
    quiet = [iv(1000 + i * 300 + 80, 1000 + i * 300 + 300) for i in range(9)]  # the rest was a pause
    assert verdict(set(range(9)), pieces)['audible_audio'] == 9
    assert verdict(set(range(9)), pieces, quiet)['audible_audio'] == 0


def test_a_sliver_left_before_a_bleep_is_exposure_not_a_recoverable_leak():
    # each digit's first 30% left audible (a bleep starting late): strict exposure, but no digit can be recovered
    late = [iv(1000 + i * 300 + 80, 1000 + i * 300 + 300) for i in range(9)]
    r = verdict(set(range(9)), late)
    assert r['audible_audio'] == 0 and not r['leak'] and r['leak_strict']


def test_label_check_decodes_keypad_tones():
    from securepass_bench.audio import dtmf_tone
    from securepass_bench.audio import dtmf_key
    for key in '0123456789*#':
        assert dtmf_key(dtmf_tone(key, 16000)) == key
    assert dtmf_key(np.random.default_rng(1).standard_normal(1600) * 0.1) is None


def test_silencing_everything_has_full_recall_and_low_precision():
    from securepass_bench.score import precision_recall
    headline = [{'leak': False}] * 10
    clips = [{'redactions': 50, 'false_entities': 45, 'redacted_s': 100.0, 'over_redaction_s': 92.0}]
    pr = precision_recall(headline, clips)
    assert pr['recall'] == 1.0 and pr['precision_by_redaction'] == 0.1 and pr['precision_by_time'] == 0.08
    assert pr['f1_by_redaction'] < 0.2
