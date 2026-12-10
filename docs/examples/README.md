# Examples

Calls from the benchmark, 15 to 20 seconds around the moment a number is given, both sides of the call. Each folder has what every system left
playing:

| File | |
|---|---|
| `original.wav` | the call as recorded |
| `securepass.wav` | SecurePass's redacted audio |
| `assemblyai.wav` | AssemblyAI's redacted audio |
| `deepgram.wav`, `aws_transcribe.wav` | the call with the words each of them redacted silenced (neither returns redacted audio) |
| `waveform-light.svg`, `waveform-dark.svg` | the audio for each system, with the number shaded |

- [keypad-card-number](keypad-card-number/): a Mexican Spanish payment call. The agent asks for the card number
  and the caller types it on the keypad. SecurePass silences the tones; Deepgram, AssemblyAI and AWS Transcribe
  leave every one of them in, and keypad tones decode straight back to the digits.
- [prescription-read-back](prescription-read-back/): an English pharmacy call. The caller asks for a refill and
  gives the prescription number, and the agent reads it back. SecurePass and Deepgram silence both; AssemblyAI
  silences only the read-back, so the caller's number stays in; AWS Transcribe leaves both.
- [keypad-security-code](keypad-security-code/): an English payment call. The caller types the card's security
  code on the keypad. SecurePass silences the tones; the other three leave them in.
- [spanish-prescription-number](spanish-prescription-number/): a Castilian Spanish pharmacy call. The caller gives
  the prescription number half in Spanish and half in English. SecurePass silences all of it; Deepgram silences the
  Spanish half and leaves "one six one one" playing; AWS Transcribe leaves all of it; AssemblyAI replaces it with a
  tone.

The card numbers, security code and prescription numbers are test values.

The voices are Kokoro-82M voices `ef_dora`, `em_santa`, `em_alex`, `af_bella`, `am_michael` and `af_heart`
([model](https://huggingface.co/hexgrad/Kokoro-82M), Apache-2.0), and in the Castilian call the Piper voices
`es_ES-sharvard` (training data CC BY 3.0), `es_ES-carlfm` (public domain) and `es_AR-daniela` (training data
CC BY-SA 4.0, OpenSLR 61) ([voices](https://huggingface.co/rhasspy/piper-voices), MIT models).
