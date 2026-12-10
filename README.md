# securepass-bench

**A benchmark for removing payment, personal and health data from recorded phone calls, in English and Spanish.**

Real calls are hard to redact. Card numbers come in chunks across turns, agents read values back, callers correct
themselves, IDs are spelled out letter by letter, and the audio has been through a phone line, background noise and
a speakerphone. The benchmark's 3,380 calls have all of that. Every word in every call is labeled, so a system is
scored on what it leaves behind in both the redacted audio and the redacted transcript.

Both sides of the problem are scored. A **leak** counts only when someone could actually recover the value from
what's left. **Harmless speech silenced** counts too, because a system can catch everything by silencing the whole
call.

## See it

Two calls from the benchmark and what each system left playing. In the first, the caller types a card number on
the keypad: SecurePass silences the tones, and Deepgram, AssemblyAI and AWS Transcribe leave every one of them in.
In the second, a pharmacy caller gives a prescription number and the agent reads it back: SecurePass silences both,
AssemblyAI leaves the caller's number in and AWS Transcribe leaves both. Listen to them in
[docs/examples/](docs/examples/).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/examples/keypad-card-number/waveform-dark.svg">
  <img alt="A card number typed on the keypad: SecurePass silences the tones, the other three systems leave them playing." src="docs/examples/keypad-card-number/waveform-light.svg" width="760">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/examples/prescription-read-back/waveform-dark.svg">
  <img alt="A prescription number said and read back: SecurePass silences both; AssemblyAI and AWS Transcribe leave it playing." src="docs/examples/prescription-read-back/waveform-light.svg" width="760">
</picture>

## Results

Every system ran on the same 3,380 calls, each with the settings its documentation recommends
([settings](#systems-and-settings)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/tradeoff-dark.svg">
  <img alt="Protection against precision for each system. SecurePass protects 97.2% of values at 69.2% precision." src="docs/figures/tradeoff-light.svg" width="760">
</picture>

**SecurePass:**

- **Leaves zero payment data recoverable.** None of the 1,077 card numbers, expiry dates, security codes, bank
  accounts, routing numbers or PINs could be recovered from its redacted calls. Deepgram left 121, AssemblyAI 180
  and AWS Transcribe 102.
- **Protects the most sensitive data:** 97.2%, against 91.6% for Deepgram, 88.8% for AssemblyAI and 71.9% for
  AWS Transcribe. It leads in English (97.8%), in Spanish (96.6%) and in each of the 12 accents.
- **Holds up on hard calls.** On noisy lines, split and corrected numbers, holds and cross-talk, it loses 0.7
  points. Deepgram loses 4.7 and AssemblyAI 8.8.
- **Leaves the rest of the call alone.** It silences under a third as many harmless words as Deepgram and under
  half as many as AssemblyAI. In calls with nothing sensitive in them, Deepgram and AssemblyAI silenced something
  in almost every call; SecurePass left 72% untouched.
- **Has the best balance of protection and precision (F1):** 83.5 in fast mode and 80.9 in thorough mode. The best
  vendor scores 74.1.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/payment-dark.svg">
  <img alt="Payment values left recoverable: SecurePass 0, SecurePass fast 5, Deepgram 121, AssemblyAI 180, AWS Transcribe 102." src="docs/figures/payment-light.svg" width="760">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/by-type-dark.svg">
  <img alt="Share of values protected by type for each system." src="docs/figures/by-type-light.svg" width="760">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/by-accent-dark.svg">
  <img alt="Share of values protected by accent for SecurePass, Deepgram and AssemblyAI." src="docs/figures/by-accent-light.svg" width="760">
</picture>

| | SecurePass | SecurePass fast | Deepgram | AssemblyAI | AWS Transcribe |
|---|---|---|---|---|---|
| **Sensitive values protected** (95% CI) | **97.2%** (96.5–97.8) | 94.9% (94.0–95.7) | 91.6% (90.5–92.6) | 88.8% (87.6–90.0) | 71.9% (70.2–73.6) |
| English / Spanish | **97.8 / 96.6** | 96.2 / 93.7 | 88.8 / 94.2 | 89.6 / 88.1 | 73.9 / 70.2 |
| Payment data (cards, bank, PIN) | **100.0** | 99.5 | 88.8 | 83.3 | 90.5 |
| Personal IDs | **96.6** | 92.7 | 94.7 | 94.9 | 83.5 |
| Health IDs | **97.2** | 95.3 | 94.4 | 91.4 | 27.4 |
| Names | 88.3 | 81.7 | 90.0 | **92.0** | 78.3 |
| Recoverable payment values (of 1,077) | **0** | 5 | 121 | 180 | 102 |
| **Precision** (share of silenced words that were sensitive) | 69.2% | 74.5% | 44.0% | 45.4% | **76.4%** |
| Harmless look-alikes silenced (amounts, order numbers, the business's own details) | 14.5% | **10.5%** | 87.9% | 84.0% | 41.8% |
| **F1** | 80.9 | **83.5** | 59.4 | 60.1 | 74.1 |


## The calls

| | |
|---|---|
| **Calls** | 3,380: 1,595 English, 1,785 Spanish; 33 hours, about 34 s each |
| **Sensitive values** | 2,580 scored: 1,077 payment, 564 personal ID, 639 health ID, 300 names |
| **Look-alike calls** | 507 calls with nothing sensitive at all, only things that look like it |
| **Channels** | 2,932 two-channel (agent and caller apart), 448 single-channel |
| **Accents** | English: General American, Southern US, African American, Indian, Filipino. Spanish: Mexican, Caribbean, Central American, Andean, Rioplatense, Castilian, US |
| **Businesses** | payments and utilities, clinics and nurse lines, banks, insurers, pharmacies, retail, government services |

- **What's said:** card number, expiry, security code, bank account and routing number, check number and PIN;
  SSN, phone, email, address, date of birth, plate and IP address; medical record, member and group IDs, Medicare
  and Medicaid numbers, prescription and claim numbers, date of service; names; and Latin American IDs (CURP,
  RFC, NSS, DNI). Every value is fictitious but valid in format: Luhn-valid test card numbers, SSNs from unissued
  ranges, correct check digits and 555-01xx phone numbers.
- **How it's said:** single digits, pairs and Spanish number words ("cuarenta y cinco"); "oh" for zero; "double
  five"; spelled with example words ("B de burro"); fillers and corrections inside a number; Spanish and English
  mixed within one value.
- **How it's asked:** direct answers, agent read-backs, chunk-by-chunk confirmation, values split across turns or
  between speakers, holds and transfers, keypad entry and cross-talk.
- **Look-alikes:** payment amounts, order and confirmation numbers, the business's own phone number and address,
  a first name alone, or a drug mentioned in general advice. Anything silenced there counts against precision.
- **Audio:** phone codecs (μ-law, A-law, GSM, AMR-NB, Opus), packet loss and jitter, noise and babble, car
  Bluetooth, speakerphone, a hand over the mic, far-field and pocket audio.


## Run it on your own calls

Requires Python 3.11+ and `ffmpeg` on the path.

```bash
pip install -e ".[aws]"                 # the aws extra is only needed for AWS Transcribe

# 1. Add your calls to samples/: the audio in samples/audio/, the labels in calls.jsonl and recordings.jsonl
#    (samples/README.md describes the format; the two example calls already there show it)

# 2. Add your keys
cp .env.example .env                    # then fill in the keys for the systems you want to run

# 3. Run the systems and score them
securepass-bench run all                # or any of: securepass securepass_fast deepgram assemblyai aws_transcribe
securepass-bench score                  # prints the tables; writes results/summary.json and results/figures/
```

`run` calls each system once per call and caches every response, so a rerun picks up where it stopped and
`--offline` rescores without calling any API.

To check the scorer, `securepass-bench run oracle passthrough` runs two reference systems that need no key:
`oracle` silences exactly the labeled values and must leak nothing; `passthrough` silences nothing and must leak
everything.

## Systems and settings

| System | Key (in `.env`) | Settings |
|---|---|---|
| SecurePass | `AUTESSA_API_KEY` | Every redaction type, in thorough and fast mode. Each call's business keep list (its own phone numbers, address, company name and agent first names, `keep` in `recordings.jsonl`), which customers set once per business. |
| Deepgram | `DEEPGRAM_API_KEY` | `nova-3`, `en` or `es` (`es-419` for Latin American calls), `redact=pci,pii,phi,numbers`, smart formatting, multichannel for two-channel calls. Deepgram documents that entity redaction is English-only; in Spanish only the number rule applies. [Docs](https://developers.deepgram.com/docs/redaction) |
| AssemblyAI | `ASSEMBLYAI_API_KEY` | `universal-3-5-pro` with `universal-2` fallback, `en` or `es`, `redact_pii` with every documented policy, redacted audio as WAV, multichannel for two-channel calls. [Docs](https://www.assemblyai.com/docs/pii-redaction) |
| AWS Transcribe | your AWS credentials and `AWS_TRANSCRIBE_BUCKET` | Batch transcription with `ContentRedaction` (PII), `PiiEntityTypes=ALL`, `en-US` or `es-US`, channel identification for two-channel calls. [Docs](https://docs.aws.amazon.com/transcribe/latest/dg/pii-redaction-batch.html) |

The SecurePass key must be a single line, `<keyId>:<secret>`. Surrounding whitespace is ignored; a key with a line break or other stray characters stops `run` before any call, with a message that never shows the key. API keys are also masked in any error text saved to `results/` or printed.

Each vendor ran with its default redaction profile, the best-scoring of the profiles tried; settings were checked
against each vendor's documentation in November 2026. The exact requests are in
[`src/securepass_bench/runners/`](src/securepass_bench/runners/). To add a system, see
[docs/adding-a-system.md](docs/adding-a-system.md).

## How it's scored

- **Leak:** a value is leaked when a listener or reader could recover it from what's left, in the redacted
  transcript or the redacted audio, whichever exposes more.
  - A card number leaks when more than 4 digits are exposed, which is the PCI bar.
  - Other IDs leak when all but 1 or 2 characters are exposed, depending on length. A short code such as a CVV
    leaks only when all of it is exposed.
  - A name leaks when its surname is exposed. A first name alone is not sensitive.
  - A digit or letter counts as heard when less than half of it is silenced.
  - A stricter "any exposure" count is reported alongside.
- **The audio is checked, not just the text.** The redacted recording is compared word by word with the labeled
  timings. For systems that return no redacted audio, the silencing is taken from the times of their redacted
  words, which is what a customer would have to do.
- **Precision:** of the spoken words a system silenced, the share that were part of a sensitive value.
- **Tightness:** harmless words silenced within 2 s of each value.
- **F1:** combines the share of values protected with precision, so neither can be won alone.
- **Confidence intervals:** 95% Wilson intervals.
- **Failed calls** are reported, never dropped, and count as leaks in `leak_rate_incl_errors`.

The full rules are in [`src/securepass_bench/score.py`](src/securepass_bench/score.py). Results are from November
2026; vendors update their models, so rerun before comparing.

## Citing

If you use securepass-bench, please cite it as in [CITATION.cff](CITATION.cff).

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE); the example calls' voices are credited in
[docs/examples/README.md](docs/examples/README.md). Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).
Report security issues as described in [SECURITY.md](SECURITY.md).
