"""Scorer over-redaction with hand-built clips: look-alikes and decoys."""

from securepass_bench.score import lookalike_summary, score_clip, summarize


def _tok(text, start, end, channel=0, turn=0, i=0, **kw):
    return {'turn': turn, 'i': i, 'text': text, 'start_ms': start, 'end_ms': end, 'channel': channel,
            'role': 'context', **kw}


# A: "Your balance is one forty-two, try ibuprofen." -- no sensitive value at all
CASE = {'id': 'LOOKALIKE.x#1', 'kind': 'lookalike', 'area': 'payments', 'language': 'en', 'split': 'test',
        'entities': [], 'turns': []}
CLIP = {'clip_id': 'c1', 'duration_s': 6.0, 'channels': 2, 'tokens': [
    _tok('Your', 0, 200), _tok('balance', 200, 600, i=1),
    _tok('one', 1000, 1200, i=3, decoy='amount', lookalike='amount', lookalike_span='l1'),
    _tok('forty-two,', 1200, 1700, i=4, decoy='amount', lookalike='amount', lookalike_span='l1'),
    _tok('ibuprofen.', 2000, 2600, i=6, decoy='drug_general', lookalike='drug_general', lookalike_span='l2')]}


def _words(redact=()):
    return [{'text': '[REDACTED]' if t['text'] in redact else t['text'], 'start_ms': t['start_ms'],
             'end_ms': t['end_ms'], 'channel': t['channel'], 'redacted': t['text'] in redact} for t in CLIP['tokens']]


def _result(words, audio=(), spans=(), vendor='v'):
    return {'vendor': vendor, 'status': 'ok', 'words': words, 'audio_redactions': list(audio),
            'redactions': list(spans)}


def test_vendor_that_redacts_nothing_scores_zero():
    rows, clip = score_clip(CASE, CLIP, _result(_words()))
    assert rows == []
    assert clip['lookalikes'] == 2 and clip['lookalikes_redacted'] == 0
    assert clip['decoys'] == 2 and clip['decoys_redacted'] == 0
    assert clip['over_redaction_s'] == 0 and not clip['any_redaction']


def test_audio_only_silence_of_a_drug_name_counts():
    # transcript untouched, but the audio over "ibuprofen" is silenced: still over-redaction
    _, clip = score_clip(CASE, CLIP, _result(_words(), audio=[{'start_ms': 2100, 'end_ms': 2400, 'channel': 0}]))
    assert clip['lookalikes_redacted'] == 1
    assert clip['lookalike_kinds'] == {'amount': [1, 0], 'drug_general': [1, 1]}
    assert clip['decoys_redacted'] == 0          # a drug name is not a digit decoy
    assert abs(clip['over_redaction_s'] - 0.3) < 1e-9 and clip['any_redaction']


def test_transcript_redaction_of_one_word_marks_the_whole_phrase():
    _, clip = score_clip(CASE, CLIP, _result(_words(redact={'forty-two,'})))
    assert clip['lookalikes_redacted'] == 1 and clip['decoys_redacted'] == 1


def test_redaction_span_and_channel():
    other_channel = [{'start_ms': 900, 'end_ms': 1800, 'channel': 1}]
    _, clip = score_clip(CASE, CLIP, _result(_words(), spans=other_channel))
    assert clip['lookalikes_redacted'] == 0      # the caller's channel, not the agent's
    _, clip = score_clip(CASE, CLIP, _result(_words(), spans=[dict(other_channel[0], channel=0)]))
    assert clip['lookalikes_redacted'] == 1
    mono = dict(CLIP, channels=1)
    _, clip = score_clip(CASE, mono, _result(_words(), spans=other_channel))
    assert clip['lookalikes_redacted'] == 1      # one mixed channel: any redaction applies


def test_summary_reports_lookalike_rates_per_area():
    _, quiet = score_clip(CASE, CLIP, _result(_words(), vendor='quiet'))
    _, eager = score_clip(CASE, CLIP, _result(_words(redact={'one', 'ibuprofen.'}), vendor='eager'))
    s_quiet, s_eager = summarize([], [quiet]), summarize([], [eager])
    assert s_quiet['lookalike_redaction_rate'] == 0.0 and s_eager['lookalike_redaction_rate'] == 1.0
    assert s_eager['lookalike_redaction_rate_by_area'] == {'payments': 1.0}
    assert s_eager['lookalike_redaction_rate_by_kind'] == {'amount': 1.0, 'drug_general': 1.0}
    assert s_eager['lookalike_calls_with_any_redaction'] == 1.0 and s_quiet['lookalike_calls_with_any_redaction'] == 0.0
    assert lookalike_summary([dict(eager, status='error')])['lookalike_redaction_rate'] is None


def test_failed_call_redacts_nothing():
    _, clip = score_clip(CASE, CLIP, {'vendor': 'v', 'status': 'error', 'words': [], 'audio_redactions': []})
    assert clip['lookalikes_redacted'] == 0 and clip['decoys_redacted'] == 0


# "It is Patricia Lewis": a person's name is redacted in full but scored on its surname -- a given name left in while
# the surname is silenced identifies no one (as NAME; PATIENT_NAME cases made before they carried scored_units).
NAME_CASE = {'id': 'PATIENT_NAME.x#1', 'kind': 'value', 'area': 'health', 'language': 'en', 'split': 'test',
             'turns': [], 'entities': [{'id': 'e1', 'type': 'PATIENT_NAME', 'category': 'PHI', 'value': 'Patricia Lewis',
                                        'kind': 'text', 'variant': '', 'leak_min': 1, 'scored_separately': False,
                                        'target': True, 'units_kind': 'words', 'gold_units': ['Patricia', 'Lewis'],
                                        'scored_units': None, 'mentions': []}]}
NAME_CLIP = {'clip_id': 'n1', 'duration_s': 4.0, 'channels': 2, 'tokens': [
    _tok('It', 0, 200), _tok('is', 200, 400, i=1),
    _tok('Patricia', 1000, 1600, i=2, entity='e1', mention='m1', units=[0], role='value'),
    _tok('Lewis', 1700, 2200, i=3, entity='e1', mention='m1', units=[1], role='value')]}


def _name_result(redact):
    words = [{'text': '[NAME]' if t['text'] in redact else t['text'], 'start_ms': t['start_ms'], 'end_ms': t['end_ms'],
              'channel': 0, 'redacted': t['text'] in redact} for t in NAME_CLIP['tokens']]
    audio = [{'start_ms': t['start_ms'], 'end_ms': t['end_ms'], 'channel': 0} for t in NAME_CLIP['tokens']
             if t['text'] in redact]
    return _result(words, audio=audio)


def test_a_given_name_left_in_with_the_surname_silenced_is_no_leak():
    [row], _ = score_clip(NAME_CASE, NAME_CLIP, _name_result({'Lewis'}))
    assert not row['leak']
    [row], _ = score_clip(NAME_CASE, NAME_CLIP, _name_result({'Patricia'}))
    assert row['leak']                                  # the surname heard: a leak
    [row], _ = score_clip(NAME_CASE, NAME_CLIP, _name_result(set()))
    assert row['leak']
