# Results

Every system ran on the same 3,380 calls (1,595 English, 1,785 Spanish), with 2,580 scored sensitive values. 507 of
the calls are look-alike calls with nothing sensitive in them. SecurePass ran in thorough and fast
mode; each vendor used the settings in the [README](../README.md#systems-and-settings).

Rebuild every table and chart here with `securepass-bench score`.

## Headline

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/tradeoff-dark.svg">
  <img alt="Protection against precision for each system." src="figures/tradeoff-light.svg" width="760">
</picture>

|  | SecurePass | SecurePass fast | Deepgram | AssemblyAI | AWS Transcribe |
|---|---|---|---|---|---|
| **Sensitive values protected** (95% CI) | 97.2% (96.5–97.8) | 94.9% (94.0–95.7) | 91.6% (90.5–92.6) | 88.8% (87.6–90.0) | 71.9% (70.2–73.6) |
| English | 97.8 | 96.2 | 88.8 | 89.6 | 73.9 |
| Spanish | 96.6 | 93.7 | 94.2 | 88.1 | 70.2 |
| Payment data | 100.0 | 99.5 | 88.8 | 83.3 | 90.5 |
| Personal IDs | 96.6 | 92.7 | 94.7 | 94.9 | 83.5 |
| Health IDs | 97.2 | 95.3 | 94.4 | 91.4 | 27.4 |
| Names | 88.3 | 81.7 | 90.0 | 92.0 | 78.3 |
| Typical / hard calls | 97.5 / 96.8 | 95.3 / 94.3 | 93.4 / 88.7 | 92.2 / 83.4 | 71.4 / 72.8 |
| Two-channel / single-channel | 97.0 / 98.3 | 94.5 / 97.4 | 91.3 / 93.7 | 89.6 / 83.6 | 71.2 / 77.0 |
| **Precision** (share of silenced spoken words that were sensitive) | 69.2% | 74.5% | 44.0% | 45.4% | 76.4% |
| **F1** | 80.9 | 83.5 | 59.4 | 60.1 | 74.1 |
| Harmless words silenced per call-minute | 6.1 | 4.5 | 19.8 | 15.0 | 3.7 |
| Harmless words clipped next to each value (within 2 s) | 1.38 | 1.05 | 0.40 | 0.37 | 0.43 |
| Harmless words silenced elsewhere, per call-minute | 4.20 | 3.09 | 19.25 | 14.47 | 3.24 |
| Harmless look-alikes silenced | 14.5% | 10.5% | 87.9% | 84.0% | 41.8% |
| Look-alike-only calls with anything silenced | 27.8% | 22.3% | 99.6% | 100.0% | 91.9% |
| Non-sensitive audio silenced (s per call-minute) | 3.89 | 3.07 | 9.79 | 6.09 | 1.97 |

Typical calls have normal or mildly impaired audio and a direct answer or read-back. Hard calls are everything else.

## Payment data

1,077 payment values: card numbers, expiry dates, security codes (CVV/CID), bank accounts, routing numbers and PINs.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/payment-dark.svg">
  <img alt="Payment values left recoverable for each system." src="figures/payment-light.svg" width="760">
</picture>

| Payment data | SecurePass | SecurePass fast | Deepgram | AssemblyAI | AWS Transcribe |
|---|---|---|---|---|---|
| Values | 1077 | 1077 | 1077 | 1077 | 1077 |
| Recoverable | 0 | 5 | 121 | 180 | 102 |
| 1–2 digits exposed (not recoverable) | 40 | 70 | 399 | 647 | 515 |
| Any exposure at all (strict) | 4 | 22 | 285 | 525 | 294 |
| Protected, 95% CI | 99.6–100.0% | 98.9–99.8% | 86.7–90.5% | 80.9–85.4% | 88.6–92.1% |

## By type

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/by-type-dark.svg">
  <img alt="Share of values protected by type for each system." src="figures/by-type-light.svg" width="760">
</picture>

## By language

| By language (English / Spanish) | SecurePass | SecurePass fast | Deepgram | AssemblyAI | AWS Transcribe |
|---|---|---|---|---|---|
| Payment data | 100.0 / 100.0 | 99.4 / 99.6 | 85.5 / 91.9 | 88.5 / 78.3 | 92.5 / 88.6 |
| Personal IDs | 97.7 / 95.7 | 95.1 / 90.7 | 90.5 / 98.3 | 95.1 / 94.7 | 89.8 / 78.0 |
| Health IDs | 99.7 / 94.8 | 98.7 / 92.0 | 92.4 / 96.3 | 87.6 / 95.1 | 27.9 / 26.8 |
| Names | 85.4 / 90.8 | 80.3 / 82.8 | 89.8 / 90.2 | 87.6 / 95.7 | 77.4 / 79.1 |
| Precision | 73.2 / 66.4 | 78.2 / 71.7 | 41.9 / 45.8 | 46.0 / 45.0 | 75.1 / 77.6 |
| F1 | 83.7 / 78.7 | 86.3 / 81.3 | 57.0 / 61.6 | 60.8 / 59.6 | 74.5 / 73.7 |

## By accent

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/by-accent-dark.svg">
  <img alt="Share of values protected by accent." src="figures/by-accent-light.svg" width="760">
</picture>

| By accent: values protected | SecurePass | SecurePass fast | Deepgram | AssemblyAI | AWS Transcribe |
|---|---|---|---|---|---|
| General American (313) | 97.4 | 95.9 | 87.5 | 89.8 | 73.2 |
| Southern US (245) | 98.8 | 97.1 | 86.1 | 87.8 | 72.7 |
| African American (219) | 98.2 | 97.3 | 91.3 | 90.4 | 78.1 |
| Indian English (237) | 97.5 | 95.8 | 91.6 | 91.6 | 73.0 |
| Filipino English (225) | 97.3 | 95.1 | 88.0 | 88.4 | 72.9 |
| Mexican (219) | 96.4 | 93.6 | 94.1 | 89.0 | 62.6 |
| Caribbean (151) | 96.7 | 94.0 | 93.4 | 87.4 | 74.2 |
| Central American (145) | 96.5 | 91.7 | 93.1 | 86.9 | 73.8 |
| Andean (154) | 96.8 | 94.2 | 94.8 | 88.3 | 74.0 |
| Rioplatense (207) | 96.1 | 93.2 | 95.7 | 87.9 | 64.7 |
| Castilian (231) | 95.7 | 93.5 | 93.1 | 87.9 | 67.5 |
| US Spanish (234) | 98.3 | 95.3 | 94.9 | 88.9 | 77.3 |
