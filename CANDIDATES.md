# Tournament — candidate approaches and pairwise bracket

Competition: `u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08`
("Vibration Trend Classification and Onset Estimation", $20, winner-takes-all).

## Judging and test set

Judge brief, in weight order: (1) hidden test score, (2) smaller compressed
repo size, (3) earlier entry. The internal tournament scored every
candidate on the same 70 cases — the 8 public dev examples plus a 62-case
synthetic suite built to mimic the generator (baselines log-uniform 0.25–20,
floor 0.02–0.12, ~1/day irregular sampling + gaps + end burst, weekly/daily
cycles, duty cycles, AR(1) correlated + heavy-tail noise, glitches, floor
blocks, restart transients, overshoots, ramps, and rule A/B/C shapes
including C-transient, C-return, C-glitch and change+tail variants). A case
passes only when the label is right and, for a change, the onset is within
4 days of the raw-reading bracket around the true onset. Per-case time was
also tracked (all candidates run each case in well under the 1.2 s cap).

## Approach families (v1 → v6)

- **v1** — median smoother ±3 readings, single split by means, largest-gap
  active detection. 43/70. Best early score; weak on spikes and onsets.
- **v2** — 75th-percentile smoother ±4 readings. 33/70. Regressed.
- **v3** — LONG ±4 d + SHORT ±1.5 d smoothers, spike scan first, multi-gap
  active detection. 33–34/70.
- **v4** — v3 + time-separated error-X skip, lone-spike deglitcher, spike
  scan with post-run recovery, raw-timestamp onset midpoints, span-aware
  refinement, ≥4-reading upper cluster. 38–39/70.
- **v5** — v4 + smoother window capped at ±2× half-width (no smearing
  across gaps), SHORT smoother min 3 readings / q 0.85, relative spike
  recovery test (late level < halfway back to the peak — the test that
  separates a spike from a step with overshoot), rise_on 0.10. 46/70.
- **v6** — v5 + active-reading onset midpoints (no floor reading can drag
  the bracket), SHORT half-width 1.0 d, median split verification,
  fraction-elevated check, return-to-baseline check, consistent-small-step
  fallback. **51/70, 8/8 dev.**

Ideas tried and rejected on evidence: binned shape-fit rise onset
(flat + (t−c)^p, p ∈ {0.5, 1, 2}) — 36/70, worse than threshold walk-back;
restart-transient spike guard (peak at run start) — lost net score;
lowering the glitch threshold to 0.25–0.3 — lost net score; raw-median and
25th-percentile base estimates — lost net score; relative/min fraction
thresholds — lost net score; relaxing the spike duration to 0 d or
single-reading spikes — lost net score (noise reads as spikes).

## Pairwise bracket (weight order: score, then compactness)

Round 1 — total score on 70 cases. The 13 candidates at 51/70 advance
over the 50/70 group and everything below.

Round 2 — dev score (the public examples are from the real generator, so
they are the best proxy for the hidden tests). Among the 51/70 group,
C32 and C63 fail dev-4 (7/8) and are eliminated; C59, C61, C62, C65, C67,
C68, C75, C76, C77, C78 and C79 all pass 8/8.

Round 3 — compactness. All finalists share the identical program; they
differ only in one parameter value each, so the code size is the same.
Tie-break by parameter centrality: the champion's values sit in the middle
of a broad plateau (every single-parameter neighbour also scores 51/70
except rise_on and step 0.08 / rise_slope 0.06, which score 50), so it is
the least sensitive to hidden-data variation. C59 and C62 are the identical
parameter set; C61 (gap 0.18) has the identical failure list.

**Champion: C59** (parameters below, hard-coded in `main.py`).

## Full score table (final code, 70 cases)

| score | candidates |
| --- | --- |
| 51/70 | C32, C59, C61, C62, C63, C65, C67, C68, C75, C76, C77, C78, C79 |
| 50/70 | C30, C31, C34, C66, C69, C70, C72, C73, C80 |
| 49/70 | C49, C50, C51, C54, C55, C56, C57, C60, C64, C71, C74 |
| 48/70 | C03, C04, C13, C22, C36, C39, C40, C42, C46, C52, C53, C58 |
| 47/70 | C01, C02, C07, C08, C20, C21, C23, C25, C26, C28, C29, C37, C47 |
| 46/70 | C09, C10, C11, C18, C24, C27, C35, C38, C41, C43, C44, C45, C48 |
| 45/70 | C05, C06, C12, C14, C15, C16, C17, C19 |
| 42/70 | C33 |

Dev score of the champion: **8/8** (dev-1 sustained_rise/40.27,
dev-2 no_change, dev-3 insufficient_data, dev-4 step_stable/71.34,
dev-5 no_change, dev-6 step_stable/48.195, dev-7 spike_recovery/38.215,
dev-8 no_change — all pass the house checker).

## Champion parameters

```
gap_min 0.30, glitch 0.5, step_min 0.07, spike_min 0.15, spike_rec 0.25,
spike_dur 2.5 d, rise_slope 0.08, rise_on 0.10, c_thresh 0.15,
return_tol 0.10, long_days 4.0, short_days 1.0, short_min 3, short_q 0.85,
ver_w 15, ver_frac 0.65, median verification, fraction-elevated check,
return-to-baseline check, consistent-small-step fallback, active-reading
onset midpoints.
```

## Known remaining weaknesses (synthetic suite only)

The champion's 19 misses on the 62 synthetic cases are: 6 sparse spikes
(only 1–2 visible readings — the real generator's dev spike is dense, 16
readings, and passes); 3 accelerating-rise onsets (the early rise is too
slow for any threshold method — up to +41 d late); 5 rule-C tail cases
where the split search finds a change before the rule-C check runs;
2 step onsets; 2 rises read as steps; 1 recurring-level return. None of
these failure modes appears in the 8 public examples.
