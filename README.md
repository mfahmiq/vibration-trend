# Vibration Trend Classification and Onset Estimation

[![make.fun · u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08](https://make.fun/badge/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08.svg)](https://make.fun/bounty/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08?utm_source=github&utm_medium=readme&utm_campaign=u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08)
[![rank](https://make.fun/badge/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08/mfahmiq/vibration-trend/rank.svg)](https://make.fun/bounty/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08)
[![reward](https://make.fun/badge/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08/mfahmiq/vibration-trend/reward.svg)](https://make.fun/bounty/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08?utm_source=github&utm_medium=readme&utm_campaign=u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08)

Entry for the make.fun bounty **"Vibration Trend Classification and Onset
Estimation"** (`u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08`,
$20, winner-takes-all). Given a vibration time series, it classifies the
trend as `sustained_rise`, `step_stable`, `spike_recovery`, `no_change`, or
`insufficient_data` (rules A/B/C), and estimates the change onset within the
required 4-day tolerance.

## How it works

Log-domain, deterministic, Python 3.13 standard library only:

1. **Active vs floor** — the low inactive floor readings are separated from
   the active operating level by the largest value gap, guarded against
   glitch hijack and against mistaking a genuine step/spike for the floor
   gap. Rules A/B (fewer than 15 active readings, or an active span under
   14 days) give `insufficient_data`.
2. **Deglitch** — a reading is removed only if it deviates from its
   neighbours *and* both immediate neighbours are far from it.
3. **Two level series** — time-aware rolling-percentile smoothers: LONG
   (±4 d) for step/rise levels, SHORT (±1 d) for spikes, tails and onsets.
   A window never reaches further than ±2× its half-width, so levels never
   smear across long gaps.
4. **Spike scan** — a peak well above the upper envelope, a half-height run
   of ≥ 2 readings lasting ≥ 2.5 d, and recovery to less than halfway back
   from the peak (the relative recovery test is what separates a spike from
   a step with overshoot).
5. **Split search** — a single split on the LONG series (prefix-sum means),
   verified by a median level contrast, a fraction-elevated check (a
   tail-only elevation must not verify a split), a return-to-baseline
   check, and a consistent-small-step fallback; refined by local contrast
   on the SHORT series within the confirmation span constraints.
6. **Rise vs step** — a split is a `sustained_rise` when the late level is
   still well above the level just after the departure, else `step_stable`.
   Onsets are midpoints of the two active readings bracketing the
   split/departure time.
7. **Rule C** — a clear upward departure only at the very end, with 2–5
   elevated readings and under 7 days of evidence, gives
   `insufficient_data`; otherwise `no_change`.

## How to run

```sh
MAKEFUN_INPUT_DIR=/input MAKEFUN_OUTPUT_DIR=/output python3 main.py
```

Reads every `*.in` file in `MAKEFUN_INPUT_DIR` (default `/input`) — one
UTF-8 JSON line `{"timestamps": [...], "values": [...]}` — and writes the
matching `*.out` file to `MAKEFUN_OUTPUT_DIR` (default `/output`), one
UTF-8 JSON line `{"label": ..., "onset_time": ...}`. Deterministic: two
runs produce byte-identical outputs. Fast: ~2 ms of compute per case
(41–75 ms wall per case including interpreter startup; the cap is 1200 ms),
and ~0.4 s for a 24,463-reading, 3,650-day series.

## Local verification

All 8 public examples pass the house checker (`examples/reference/checker/`):

| case | expected | got | time |
| --- | --- | --- | --- |
| dev-1 | sustained_rise / 42.0869 | sustained_rise / 40.27 | 42.5 ms |
| dev-2 | no_change / null | no_change / null | 41.3 ms |
| dev-3 | insufficient_data / null | insufficient_data / null | 49.1 ms |
| dev-4 | step_stable / 74.088 | step_stable / 71.34 | 43.8 ms |
| dev-5 | no_change / null | no_change / null | 51.1 ms |
| dev-6 | step_stable / 50.9925 | step_stable / 48.195 | 52.5 ms |
| dev-7 | spike_recovery / 38.9931 | spike_recovery / 38.215 | 41.8 ms |
| dev-8 | no_change / null | no_change / null | 75.0 ms |

**Dev score: 8/8.** On a 62-case synthetic suite built to mimic the
generator (gaps, floor blocks, restart transients, glitches, cycles,
heavy-tail/correlated noise, rule A/B/C shapes), the champion scores
43/62 (51/70 including the dev cases). See `CANDIDATES.md` for the full
tournament.

## Files

- `main.py` — the entry program (stdlib only, no binaries).
- `CANDIDATES.md` — all 80 tournament candidates and the pairwise bracket
  that selected the champion.
- `README.md` — this file.
- `LICENSE` — MIT.
