# Samples

Put the calls to benchmark here: the audio in `audio/`, and one line per call in `calls.jsonl` and
`recordings.jsonl`. The two calls already here (from the examples) show the format; add yours beside them or
replace them.

```
samples/
  calls.jsonl         one line per call: what is said, and every sensitive value in it
  recordings.jsonl    one line per call: the audio file, its channels and every word's timing
  audio/
    call-0001.wav
    call-0002.wav
```

Audio is WAV (or anything `ffmpeg` reads). On two-channel recordings put the agent on channel 0 and the caller on
channel 1.

## Files

**`calls.jsonl`**

| Field | |
|---|---|
| `id` | the call's id, matching `clip_id` in `recordings.jsonl` |
| `kind` | `target` (asks for sensitive values) or `lookalike` (nothing sensitive in it) |
| `language`, `locale`, `accent` | `en` or `es`; for example `es-AR`, "Spanish, Rioplatense" |
| `domain` | the kind of business: payment, clinic, bank, insurance, retail, pharmacy, government, nurse line |
| `pattern`, `form` | how the value is asked for (direct, read back, split across turns…) and how it's said (digits, pairs, spelled…) |
| `condition`, `audio_tier` | the line and room conditions, and their severity: normal, mild, moderate or severe |
| `turns`, `transcript` | what each speaker says |
| `entities` | each sensitive value: its type, `category` (PCI, PII, PHI, NER), where it is said, and `scored` |
| `decoys` | look-alike stretches: things that read like a value and are not one |

A value with `scored: false` is left out for every system alike.

**`recordings.jsonl`**

| Field | |
|---|---|
| `clip_id`, `case_id` | the call id |
| `path` | the audio file, relative to this folder |
| `channels`, `layout`, `sample_rate`, `duration_s` | |
| `tokens` | every word with its speaker channel, start and end in milliseconds, and its role: part of a value, a corrected digit, a filler, or other speech; look-alike words are marked |
| `keep` | the business's own details (phone numbers, address, company and agent names) that a system configured per business should leave in |
| `sha256` | of the audio file |
