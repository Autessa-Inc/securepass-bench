# Adding a system

Any redaction system that takes a recording and returns a redacted recording, a redacted transcript, or both can
be scored. A system is a runner: a small class in [`src/securepass_bench/runners/`](../src/securepass_bench/runners/)
with three methods.

```python
from pathlib import Path
from securepass_bench.runners.base import Normalized, Runner, json_call


class MyVendorRunner(Runner):
    vendor = 'my_vendor'
    key_env = 'MY_VENDOR_API_KEY'      # read from the environment (or .env)
    requests_per_second = 2.0

    def settings(self, language: str, channels: int, locale: str = '') -> dict:
        # The request settings for one call. They are hashed into the cache key, so a change re-runs the call.
        return {'language': language, 'redact': ['pci', 'pii', 'phi'], 'multichannel': channels > 1}

    def call(self, audio_path: Path, clip: dict, settings: dict) -> dict:
        # One request to the vendor. Return its raw response; put the redacted audio's bytes, if any,
        # under 'redacted_audio'. Exceptions are recorded as a failed call and scored, never dropped.
        ...

    def normalize(self, raw: dict, clip: dict, settings: dict) -> Normalized:
        # The vendor's words, with times in ms, channel and a redacted flag, plus what it silenced.
        out = Normalized(clip['clip_id'], self.vendor, self.settings_id(settings), language=clip['language'])
        ...
        return out
```

Register it in `get_runner()` in [`runners/__init__.py`](../src/securepass_bench/runners/__init__.py) and add its
name to `SYSTEMS` in [`cli.py`](../src/securepass_bench/cli.py), then run and score it like any other system:

```bash
securepass-bench run my_vendor
securepass-bench score          # scores every results/*.jsonl, yours included
```

## What the scorer reads

- **`words`**: each word the system transcribed, with `start_ms`, `end_ms`, `channel` and `redacted`. A word the
  system replaced with a tag (`[CARD_NUMBER]`, `***`) counts as redacted.
- **`audio_redactions`**: the stretches it silenced or beeped, per channel. When the system returns redacted audio,
  pass it as `redacted_audio` and leave this empty: `measured_audio_redactions()` compares it with the original
  and finds the silenced stretches itself, so what is scored is what a listener would hear
  (`audio_redaction_source = 'measured'`).
- **`status`**: `ok`, `error` or `unsupported`. A failed call is reported in every table and counts as a leak in
  `leak_rate_incl_errors`.

A value is leaked when it can be recovered from the transcript or from the audio, whichever exposes more
([How it's scored](../README.md#how-its-scored)). A system that returns only a transcript is scored on the
transcript and reported as leaving all audio playing.

## Settings

Run each system with the settings its documentation recommends for redacting payment, personal and health data,
for each language. Write them in the runner with a link to that documentation, as the existing runners do. If a
system has a setting that scores better, use it and say so.

## Checking the scorer

Two reference systems need no network: `oracle` redacts exactly the labeled values and must score 0 leaks with
no harmless words silenced; `passthrough` redacts nothing and must leak every value.

```bash
securepass-bench run oracle passthrough
securepass-bench score
```
