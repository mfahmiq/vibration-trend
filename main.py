#!/usr/bin/env python3
"""Vibration trend classification with onset estimation.

Entry for make.fun competition
u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08.

Each case is one UTF-8 JSON line {"timestamps": [...], "values": [...]}
found in MAKEFUN_INPUT_DIR (default /input); for every case one line
{"label": ..., "onset_time": ...} is written to the matching .out file
in MAKEFUN_OUTPUT_DIR (default /output).

Approach (log scale, deterministic, stdlib only): split the live level
off the quiet floor at the widest value gap (guarded against glitch
hijack and step/spike confusion); < 15 live readings or a live span
under 14 days is insufficient_data (rules A/B); drop isolated glitches;
two time-aware rolling-percentile level curves, LONG (+-4 d) for
step/rise levels and SHORT (+-1 d) for spikes, tails and onsets, neither
reaching past twice its half-width; spike hunt on the SHORT curve
(peak, half-height run >= 2 readings / >= 2.5 d, return to baseline);
one-split search on the LONG curve (prefix-sum means) confirmed by a
median contrast, a share-elevated check, a return-to-baseline check and
a steady-small-step fallback, then sharpened on the SHORT curve; a
confirmed split is sustained_rise if the late level is still clearly
above the level just after departure, else step_stable; onsets are
midpoints of the two live readings straddling the split/departure;
rule C (clear upward departure only at the very end, 2-5 lifted
readings, under 7 days of evidence) is insufficient_data; otherwise
no_change.
"""
import json
import math
import os
import sys

# Tuned cutoffs (tournament champion; see CANDIDATES.md).
FLOOR_GAP = 0.30      # log10 gap splitting live level from floor
GLITCH_DEV = 0.5      # log10 deviation marking an isolated glitch
LEVEL_STEP = 0.07     # log10 level contrast counting as a change
SPIKE_PEAK = 0.15     # log10 peak above the upper envelope
SPIKE_REMAIN = 0.25   # log10 residual elevation still a recovery
SPIKE_DAYS = 2.5      # days a half-height spike run must last
RISE_GAIN = 0.08      # log10 late level vs just-after-departure
RISE_START = 0.10     # log10 above baseline where a rise departs
TAIL_JUMP = 0.15      # log10 tail elevation triggering rule C
RETURN_CLOSE = 0.10   # log10 late-vs-baseline closeness for a return
LONG_HALF = 4.0       # half-width (days) of the LONG smoother
SHORT_HALF = 1.0      # half-width (days) of the SHORT smoother
SHORT_NEED = 3        # minimum readings in a SHORT window
SHORT_PCT = 0.85      # percentile of the SHORT smoother
CHECK_SPAN = 15       # readings in the split-verification window
CHECK_FRAC = 0.65     # fraction of post-split window above baseline


def median(vals):
    """Median; 0.0 if empty."""
    ordered = sorted(vals)
    count = len(ordered)
    if count == 0:
        return 0.0
    mid = count // 2
    if count % 2:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def percentile(vals, q):
    """q-th percentile by index; 0.0 if empty."""
    ordered = sorted(vals)
    if not ordered:
        return 0.0
    idx = int(q * len(ordered))
    if idx < 0:
        idx = 0
    elif idx > len(ordered) - 1:
        idx = len(ordered) - 1
    return ordered[idx]


def time_overlap(lo_times, up_times):
    """Days the two clusters' time ranges overlap; 0 if either empty."""
    if not lo_times or not up_times:
        return 0.0
    start = max(min(lo_times), min(up_times))
    end = min(max(lo_times), max(up_times))
    return end - start


def low_cluster_sustained(times, vals):
    """True when a low cluster spans >= 10 days in a narrow band."""
    if len(times) < 6:
        return False
    if max(vals) - min(vals) > 0.35:
        return False
    return max(times) - min(times) >= 10


def split_is_valid(times, k, total):
    """A split needs >= 6 readings before it, >= 7 after, and spans of
    >= 10 days before and >= 14 days after it."""
    if k < 6 or total - k < 7:
        return False
    if times[k - 1] - times[0] < 10:
        return False
    return times[-1] - times[k] >= 14


def bracket_midpoint(times, k):
    """Midpoint of the two readings straddling split index k."""
    if k <= 0:
        return times[0]
    if k >= len(times):
        return times[-1]
    return 0.5 * (times[k - 1] + times[k])


def active_mask(times, logs):
    """True for readings on the live operating level (not the floor)."""
    n = len(times)
    centre = median(logs)
    ordered = sorted(logs)
    gaps = [(b - a, i) for i, (a, b) in enumerate(zip(ordered, ordered[1:]))
            if b - a >= FLOOR_GAP]
    gaps.sort(reverse=True)
    cut = None
    for gap, i in gaps:
        split = 0.5 * (ordered[i] + ordered[i + 1])
        upper = [(times[j], logs[j]) for j in range(n) if logs[j] > split]
        lower = [(times[j], logs[j]) for j in range(n) if logs[j] <= split]
        if len(upper) < 4:
            continue  # a lone glitch must not hijack the split
        up_times = [p[0] for p in upper]
        lo_times = [p[0] for p in lower]
        lo_vals = [p[1] for p in lower]
        if split < centre:
            cut = split
            break
        if up_times[-1] - up_times[0] < 14 and (
                not lo_times or max(lo_times) <= up_times[-1]):
            cut = split  # rule-B pattern: short live window at the end
            break
        if (up_times[-1] - up_times[0] >= 14
                and low_cluster_sustained(lo_times, lo_vals)
                and time_overlap(lo_times, up_times) < 3
                and median(lo_vals) > math.log10(0.2)):
            continue  # a step or spike, not the floor gap
        if gap >= 0.70:
            cut = split
            break
    if cut is None:
        return [True] * n
    # Guard: re-split the low cluster if it hides a sustained level.
    for _round in range(2):
        lower = [(times[i], logs[i]) for i in range(n) if logs[i] <= cut]
        if len(lower) < 6:
            break
        low_sorted = sorted(v for _, v in lower)
        widest = max(range(len(low_sorted) - 1),
                     key=lambda i: low_sorted[i + 1] - low_sorted[i])
        widest_gap = low_sorted[widest + 1] - low_sorted[widest]
        if widest_gap < 0.25:
            break
        split = 0.5 * (low_sorted[widest] + low_sorted[widest + 1])
        above = [(tt, vv) for tt, vv in lower if vv > split]
        if not low_cluster_sustained([tt for tt, _ in above],
                                     [vv for _, vv in above]):
            break
        cut = split
    return [v > cut for v in logs]


def remove_glitches(vals):
    """Drop a reading only when it deviates from its neighbours AND
    both immediate neighbours are far from it (a lone spike)."""
    n = len(vals)
    keep = [True] * n
    for i, val in enumerate(vals):
        neigh = vals[max(0, i - 3):i] + vals[i + 1:i + 4]
        if len(neigh) < 3:
            continue
        if abs(val - median(neigh)) <= GLITCH_DEV:
            continue
        far_left = i == 0 or abs(val - vals[i - 1]) > 0.5 * GLITCH_DEV
        far_right = i == n - 1 or abs(val - vals[i + 1]) > 0.5 * GLITCH_DEV
        if far_left and far_right:
            keep[i] = False
    return keep


def rolling_level(times, vals, half_days, min_count, q=0.75):
    """Time-aware rolling q-th percentile (never past +-2*half_days)."""
    n = len(times)
    reach = 2.0 * half_days
    out = []
    for i in range(n):
        lo = i
        while lo > 0 and times[i] - times[lo - 1] <= half_days:
            lo -= 1
        hi = i
        while hi < n - 1 and times[hi + 1] - times[i] <= half_days:
            hi += 1
        while hi - lo + 1 < min_count and (lo > 0 or hi < n - 1):
            dist_lo = times[i] - times[lo - 1] if lo > 0 else 1e18
            dist_hi = times[hi + 1] - times[i] if hi < n - 1 else 1e18
            if dist_lo <= dist_hi and dist_lo <= reach:
                lo -= 1
            elif dist_hi <= reach:
                hi += 1
            else:
                break
        out.append(percentile(vals[lo:hi + 1], q))
    return out


def classify_case(times, values):
    count = len(times)
    if count < 4:
        return "insufficient_data", None
    logs = [math.log10(max(v, 1e-12)) for v in values]
    live = active_mask(times, logs)
    live_t = [times[i] for i in range(count) if live[i]]
    live_x = [logs[i] for i in range(count) if live[i]]
    n_live = len(live_t)
    if n_live < 15:  # rule A
        return "insufficient_data", None
    if live_t[-1] - live_t[0] < 14:  # rule B
        return "insufficient_data", None
    keep = remove_glitches(live_x)
    tg = [live_t[i] for i in range(n_live) if keep[i]]
    xg = [live_x[i] for i in range(n_live) if keep[i]]
    ng = len(tg)
    if ng < 15:
        return "insufficient_data", None
    long_s = rolling_level(tg, xg, LONG_HALF, 7)
    short_s = rolling_level(tg, xg, SHORT_HALF, SHORT_NEED, SHORT_PCT)
    nq = max(6, ng // 4)
    base = median(long_s[:nq])
    late = median(long_s[-nq:])
    # ---- spike scan (SHORT series) ----
    upper_env = percentile(short_s[:nq], 0.90)
    pk = 0
    for i in range(1, ng):
        if short_s[i] > short_s[pk]:
            pk = i
    peak = short_s[pk]
    if peak - upper_env >= SPIKE_PEAK:
        half = upper_env + 0.5 * (peak - upper_env)
        i0 = pk
        while i0 > 0 and short_s[i0 - 1] > half:
            i0 -= 1
        i1 = pk
        while i1 < ng - 1 and short_s[i1 + 1] > half:
            i1 += 1
        dur = tg[i1] - tg[i0]
        run = i1 - i0 + 1
        rec = late - base
        after = long_s[i1 + 1:]
        rec_ok = (len(after) >= 3
                  and median(after) - base < SPIKE_REMAIN
                  and median(after) - base < 0.5 * (peak - base))
        if (dur >= SPIKE_DAYS and run >= 2
                and rec < SPIKE_REMAIN and rec < 0.5 * (peak - base)
                and rec_ok and ng - i0 >= 7 and tg[-1] - tg[i0] >= 14):
            return "spike_recovery", bracket_midpoint(tg, i0)
    # ---- single-split search on the LONG series (prefix-sum means) ----
    prefix = [0.0]
    for s in long_s:
        prefix.append(prefix[-1] + s)
    cands = []
    for k in range(6, ng - 6):
        if not split_is_valid(tg, k, ng):
            continue
        d = (prefix[ng] - prefix[k]) / (ng - k) - prefix[k] / k
        cands.append((d, k))
    cands.sort(reverse=True)
    split = None
    for d, k in cands[:5]:
        w = CHECK_SPAN
        contrast = (median(long_s[k:min(ng, k + w)])
                    - median(long_s[max(0, k - w):k]))
        if contrast < LEVEL_STEP:
            continue
        # A tail-only lift must not confirm a split.
        post = long_s[k:min(ng, k + w)]
        fthr = base + LEVEL_STEP
        frac = sum(1 for vv in post if vv > fthr) / max(1, len(post))
        if frac < CHECK_FRAC:
            # Fallback: a small but CONSISTENT level shift.
            full_post = long_s[k:]
            post_med = median(full_post)
            if post_med - median(long_s[:k]) < LEVEL_STEP:
                continue
            steady = sum(1 for vv in full_post
                         if abs(vv - post_med) <= 0.05) / max(1, len(full_post))
            if steady < 0.70:
                continue
        # Return-to-baseline: the split is a return, not a departure.
        pre_lvl = median(long_s[max(0, k - 7):k])
        if (abs(late - base) < RETURN_CLOSE
                and abs(pre_lvl - base) >= LEVEL_STEP
                and abs(late - pre_lvl) >= LEVEL_STEP):
            continue
        split = (contrast, k)
        break
    if split is not None and split[0] >= LEVEL_STEP:
        _, k = split
        # Sharpen the split by local contrast on the SHORT series.
        k2 = k
        best = -1.0
        for j in range(max(6, k - 12), min(ng - 6, k + 13)):
            if not split_is_valid(tg, j, ng):
                continue
            before = median(short_s[max(0, j - 7):j])
            after_j = median(short_s[j:min(ng, j + 7)])
            c = after_j - before
            if c > best:
                best, k2 = c, j
        k = k2
        # Walk back from the split to the departure start.
        thr = base + RISE_START
        j = k
        while j >= 2 and not (long_s[j - 1] <= thr and long_s[j - 2] <= thr):
            j -= 1
        if 0 < j <= k:
            dep = j
            dep_onset = bracket_midpoint(tg, j)
        else:
            dep = k
            dep_onset = bracket_midpoint(tg, k)
        just_after = median(long_s[dep:min(ng, dep + max(7, (ng - dep) // 4))])
        if late - just_after >= RISE_GAIN:
            return "sustained_rise", dep_onset
        return "step_stable", bracket_midpoint(tg, k)
    # ---- rule C: clear upward departure only at the very end ----
    for kk in (5, 4, 3, 2):
        if ng - kk < 6:
            continue
        before_tail = median(short_s[:-kk])
        tail = median(short_s[-kk:])
        if tail - before_tail < TAIL_JUMP:
            continue
        if short_s[-1] - before_tail < 0.5 * TAIL_JUMP:
            continue
        if short_s[-kk - 1] - before_tail >= TAIL_JUMP:
            continue
        returned = abs(median(short_s[:nq]) - tail) < RETURN_CLOSE
        if not returned:
            for j in range(0, ng - kk - 6, 3):
                if abs(median(short_s[j:j + 7]) - tail) < RETURN_CLOSE:
                    returned = True
                    break
        if returned:
            continue
        first_tail = tg[ng - kk]
        prev_live = None
        for tt in live_t:
            if tt < first_tail:
                prev_live = tt
            else:
                break
        if prev_live is None:
            continue
        if live_t[-1] - 0.5 * (prev_live + first_tail) < 7:
            return "insufficient_data", None
    return "no_change", None


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(os.listdir(in_dir)):
        if not name.endswith(".in"):
            continue
        with open(os.path.join(in_dir, name), encoding="utf-8") as f:
            case = json.loads(f.read().strip())
        label, onset = classify_case(case["timestamps"], case["values"])
        result = {"label": label, "onset_time": onset}
        with open(os.path.join(out_dir, name[:-3] + ".out"),
                  "w", encoding="utf-8") as f:
            f.write(json.dumps(result, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
