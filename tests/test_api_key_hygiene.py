import json
from pathlib import Path

import pytest

from securepass_bench import cli
from securepass_bench.keys import InvalidKey, normalize_api_key, redact
from securepass_bench.runners import process_clip
from securepass_bench.runners.base import Runner

SECRET = 's3cr3t-unit-value'
KEY = f'kid_unit0001:{SECRET}'


def test_surrounding_whitespace_is_stripped():
    assert normalize_api_key(f'  {KEY}\r\n') == KEY


@pytest.mark.parametrize('bad', [f'{KEY}\nX-Extra: 1', f'{KEY}\x00', 'kid_only', f'kid: {SECRET}', f'{KEY} more', ':x', ''])
def test_malformed_keys_are_rejected_without_echoing_them(bad):
    with pytest.raises(InvalidKey) as err:
        normalize_api_key(bad)
    assert SECRET not in str(err.value) and 'kid_unit0001' not in str(err.value)
    assert 'AUTESSA_API_KEY' in str(err.value)


def test_run_stops_before_any_call_and_names_no_secret(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('AUTESSA_API_KEY', f'{KEY}\nX-Extra: 1')
    monkeypatch.chdir(tmp_path)
    samples = tmp_path / 'samples'
    (samples / 'audio').mkdir(parents=True)
    (samples / 'calls.jsonl').write_text('')
    (samples / 'recordings.jsonl').write_text('')
    (samples / 'audio' / 'a.wav').write_bytes(b'')
    with pytest.raises(SystemExit) as exit_:
        cli.main(['run', 'securepass', '--samples', str(samples), '--results', str(tmp_path / 'results')])
    assert SECRET not in str(exit_.value.code) and 'AUTESSA_API_KEY' in str(exit_.value.code)
    assert not (tmp_path / 'results').exists()
    assert SECRET not in capsys.readouterr().out


def test_redact_masks_the_key_the_secret_and_the_header(monkeypatch):
    monkeypatch.setenv('AUTESSA_API_KEY', f'{KEY}\nX-Extra: 1')
    for text in (f"Invalid header value b'{KEY}\nX-Extra: 1'", f'bad {SECRET} here', f'{KEY}',
                 f"headers {{'Authorization': '{KEY}'}}", f'Authorization: {KEY}'):
        out = redact(text)
        assert SECRET not in out and 'kid_unit0001' not in out, out
        assert '[redacted]' in out


def test_redact_leaves_ordinary_errors_alone(monkeypatch):
    monkeypatch.setenv('AUTESSA_API_KEY', KEY)
    assert redact('HTTP 500: upstream timeout') == 'HTTP 500: upstream timeout'


class _LeakyRunner(Runner):
    vendor = 'securepass'
    key_env = 'AUTESSA_API_KEY'

    def settings(self, language, channels, locale=''):
        return {}

    def call(self, audio_path, clip, settings):
        raise ValueError(f"Invalid header value b'{KEY}\nX-Extra: 1'")

    def normalize(self, raw, clip, settings):
        raise AssertionError


def test_a_failed_call_never_stores_the_key(monkeypatch, tmp_path):
    monkeypatch.setenv('AUTESSA_API_KEY', f'{KEY}\nX-Extra: 1')
    clip = {'clip_id': 'c1', 'sha256': 'a' * 64, 'path': 'audio/a.wav', 'channels': 1, 'duration_s': 1.0}
    res = process_clip(_LeakyRunner(), clip, tmp_path, tmp_path / 'cache')
    assert res.status == 'error'
    assert SECRET not in json.dumps(res.to_json())
