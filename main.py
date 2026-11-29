#!/usr/bin/env python3
"""Vibration trend classification and onset estimation.

Entry for make.fun competition
u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08.

Reads one UTF-8 JSON line per case from MAKEFUN_INPUT_DIR (default
/input): {"timestamps": [...], "values": [...]}, and writes one UTF-8
JSON line {"label": ..., "onset_time": ...} per case to the matching
.out file in MAKEFUN_OUTPUT_DIR (default /output).

Method (log-domain, deterministic, stdlib only):
  1. Separate the active operating level from the low inactive floor
     readings by the largest value gap, guarded against glitch hijack
     and against mistaking a genuine step/spike for the floor gap.
  2. Rules A/B: fewer than 15 active readings, or an active span under
     14 days, -> insufficient_data.
  3. Remove isolated sensor glitches (a reading far from its neighbours
     on both sides).
  4. Two time-aware rolling-percentile level series: LONG (+-4 d) for
     step/rise levels, SHORT (+-1 d) for spikes, tails and onsets. A
     window never reaches further than +-2x its half-width, so levels
     never smear across long gaps.
  5. Spike scan on the SHORT series: a peak well above the upper
     envelope, a half-height run of >= 2 readings lasting >= 2.5 d,
     and recovery to (less than halfway back from) the baseline.
  6. Single-split search on the LONG series (prefix-sum means),
     verified by a median level contrast over a 15-reading window,
     a fraction-elevated check (a tail-only elevation must not verify
     a split), a return-to-baseline check, and a consistent-small-step
     fallback; the split is refined by local contrast on the SHORT
     series within the confirmation span constraints.
  7. A split is a sustained_rise when the late level is still well
     above the level just after the departure, else step_stable.
     Onsets are midpoints of the two active readings bracketing the
     split/departure time.
  8. Rule C: a clear upward departure only at the very end, with 2-5
     elevated readings and under 7 days of evidence, -> insufficient_data.
  9. Otherwise no_change.
"""
import json
import math
import os
import sys

# --- tuned constants (tournament champion; see CANDIDATES.md) ---
GAP_MIN = 0.30        # log10 gap that may split active from floor
GLITCH = 0.5          # log10 deviation that marks an isolated glitch
STEP_MIN = 0.07       # log10 level contrast that counts as a change
SPIKE_MIN = 0.15      # log10 peak above the upper envelope for a spike
SPIKE_REC = 0.25      # log10 residual elevation still called a recovery
SPIKE_DUR = 2.5       # days of half-height run a spike must last
RISE_SLOPE = 0.08     # log10 late-vs-just-after-departure for a rise
RISE_ON = 0.10        # log10 above baseline where a rise is departing
C_THRESH = 0.15       # log10 tail elevation that triggers rule C
RETURN_TOL = 0.10     # log10 late-vs-baseline closeness for a return
LONG_DAYS = 4.0       # half-width (days) of the LONG level smoother
SHORT_DAYS = 1.0      # half-width (days) of the SHORT level smoother
SHORT_MIN = 3         # min readings in a SHORT window
SHORT_Q = 0.85        # percentile of the SHORT smoother
VER_W = 15            # readings in the split-verification window
VER_FRAC = 0.65       # fraction of post-split window above the baseline


def _med(a):
    s = sorted(a)
    n = len(s)
    if n == 0:
        return 0.0
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def _pct(a, q):
    s = sorted(a)
    if not s:
        return 0.0
    return s[min(len(s) - 1, max(0, int(q * len(s))))]


def _sustained(t, x):
    """A low cluster that lasts >= 10 days with a narrow level range."""
    if len(t) < 6 or max(x) - min(x) > 0.35:
        return False
    return max(t) - min(t) >= 10


def _overlap_days(lo_t, up_t):
    if not lo_t or not up_t:
        return 0.0
    return min(max(lo_t), max(up_t)) - max(min(lo_t), min(up_t))


def _active(t, x):
    """True for readings on the active operating level (not the floor)."""
    n = len(t)
    med = _med(x)
    xs = sorted(x)
    gaps = []
    for i in range(n - 1):
        if xs[i + 1] - xs[i] >= GAP_MIN:
            gaps.append((xs[i + 1] - xs[i], i))
    gaps.sort(reverse=True)
    thr = None
    for g, i in gaps:
        cut = 0.5 * (xs[i] + xs[i + 1])
        up = [(t[j], x[j]) for j in range(n) if x[j] > cut]
        lo = [(t[j], x[j]) for j in range(n) if x[j] <= cut]
        if len(up) < 4:
            continue  # glitch hijack guard
        up_t = [p[0] for p in up]
        lo_t = [p[0] for p in lo]
        lo_x = [p[1] for p in lo]
        if cut < med:
            thr = cut
            break
        if up_t[-1] - up_t[0] < 14 and (not lo_t or max(lo_t) <= up_t[-1]):
            thr = cut  # rule-B pattern: short active window at the end
            break
        if (up_t[-1] - up_t[0] >= 14 and _sustained(lo_t, lo_x)
                and _overlap_days(lo_t, up_t) < 3
                and _med(lo_x) > math.log10(0.2)):
            continue  # a step/spike, not the floor gap
        if g >= 0.70:
            thr = cut
            break
    if thr is None:
        return [True] * n
    # guard: re-split the low cluster if it hides a sustained level
    for _ in range(2):
        lo = [(t[i], x[i]) for i in range(n) if x[i] <= thr]
        if len(lo) < 6:
            break
        ls = sorted(v for _, v in lo)
        g2, b2 = 0.0, -1
        for i in range(len(ls) - 1):
            if ls[i + 1] - ls[i] > g2:
                g2, b2 = ls[i + 1] - ls[i], i
        if g2 < 0.25:
            break
        cut = 0.5 * (ls[b2] + ls[b2 + 1])
        sub = [(tt, vv) for tt, vv in lo if vv > cut]
        if not _sustained([tt for tt, _ in sub], [vv for _, vv in sub]):
            break
        thr = cut
    return [xi > thr for xi in x]


def _deglitch(x):
    """A reading is a glitch only if it deviates from its neighbours
    AND both immediate neighbours are far from it (a lone spike)."""
    n = len(x)
    keep = [True] * n
    for i in range(n):
        nb = x[max(0, i - 3):i] + x[i + 1:i + 4]
        if len(nb) < 3:
            continue
        if abs(x[i] - _med(nb)) <= GLITCH:
            continue
        left_far = i == 0 or abs(x[i] - x[i - 1]) > 0.5 * GLITCH
        right_far = i == n - 1 or abs(x[i] - x[i + 1]) > 0.5 * GLITCH
        if left_far and right_far:
            keep[i] = False
    return keep


def _smooth(t, x, half_days, min_n, q=0.75):
    """Time-aware rolling q-th percentile. Readings within +-half_days,
    extended to the nearest min_n readings but never further than
    +-2*half_days from the centre (no smearing across long gaps)."""
    n = len(t)
    out = []
    lim = 2.0 * half_days
    for i in range(n):
        lo = i
        while lo > 0 and t[i] - t[lo - 1] <= half_days:
            lo -= 1
        hi = i
        while hi < n - 1 and t[hi + 1] - t[i] <= half_days:
            hi += 1
        while hi - lo + 1 < min_n and (lo > 0 or hi < n - 1):
            dl = t[i] - t[lo - 1] if lo > 0 else 1e18
            dr = t[hi + 1] - t[i] if hi < n - 1 else 1e18
            if dl <= dr and dl <= lim:
                lo -= 1
            elif dr <= lim:
                hi += 1
            else:
                break
        out.append(_pct(x[lo:hi + 1], q))
    return out


def _valid_split(tg, k, ng):
    return (k >= 6 and ng - k >= 7
            and tg[k - 1] - tg[0] >= 10 and tg[-1] - tg[k] >= 14)


def _act_mid(tg, k):
    """Midpoint of the two active readings bracketing split index k."""
    if k <= 0:
        return tg[0]
    if k >= len(tg):
        return tg[-1]
    return 0.5 * (tg[k - 1] + tg[k])


def classify(t, v):
    n = len(t)
    if n < 4:
        return "insufficient_data", None
    x = [math.log10(max(vi, 1e-12)) for vi in v]
    act = _active(t, x)
    ta = [t[i] for i in range(n) if act[i]]
    xa = [x[i] for i in range(n) if act[i]]
    na = len(ta)
    if na < 15:  # rule A
        return "insufficient_data", None
    if ta[-1] - ta[0] < 14:  # rule B
        return "insufficient_data", None
    keep = _deglitch(xa)
    tg = [ta[i] for i in range(na) if keep[i]]
    xg = [xa[i] for i in range(na) if keep[i]]
    ng = len(tg)
    if ng < 15:
        return "insufficient_data", None
    smL = _smooth(tg, xg, LONG_DAYS, 7)
    smS = _smooth(tg, xg, SHORT_DAYS, SHORT_MIN, SHORT_Q)
    nq = max(6, ng // 4)
    base = _med(smL[:nq])
    late = _med(smL[-nq:])
    # ---- spike scan (SHORT series) ----
    base_hi = _pct(smS[:nq], 0.90)
    pk = max(range(ng), key=lambda i: smS[i])
    peak = smS[pk]
    if peak - base_hi >= SPIKE_MIN:
        half = base_hi + 0.5 * (peak - base_hi)
        i0 = pk
        while i0 > 0 and smS[i0 - 1] > half:
            i0 -= 1
        i1 = pk
        while i1 < ng - 1 and smS[i1 + 1] > half:
            i1 += 1
        dur = tg[i1] - tg[i0]
        cnt = i1 - i0 + 1
        rec = late - base
        after = smL[i1 + 1:]
        rec_ok = (len(after) >= 3
                  and _med(after) - base < SPIKE_REC
                  and _med(after) - base < 0.5 * (peak - base))
        if (dur >= SPIKE_DUR and cnt >= 2
                and rec < SPIKE_REC and rec < 0.5 * (peak - base)
                and rec_ok and ng - i0 >= 7 and tg[-1] - tg[i0] >= 14):
            return "spike_recovery", _act_mid(tg, i0)
    # ---- single-split search on the LONG series (prefix-sum means) ----
    pre = [0.0]
    for s in smL:
        pre.append(pre[-1] + s)
    cands = []
    for k in range(6, ng - 6):
        if not _valid_split(tg, k, ng):
            continue
        d = (pre[ng] - pre[k]) / (ng - k) - pre[k] / k
        cands.append((d, k))
    cands.sort(reverse=True)
    split = None
    for d, k in cands[:5]:
        w = VER_W
        lm = (_med(smL[k:min(ng, k + w)])
              - _med(smL[max(0, k - w):k]))
        if lm < STEP_MIN:
            continue
        # fraction of the post-split window clearly above the baseline:
        # a tail-only elevation must not verify a split
        post = smL[k:min(ng, k + w)]
        fthr = base + STEP_MIN
        frac = sum(1 for vv in post if vv > fthr) / max(1, len(post))
        if frac < VER_FRAC:
            # fallback: a small but CONSISTENT level shift
            full_post = smL[k:]
            pm = _med(full_post)
            if pm - _med(smL[:k]) < STEP_MIN:
                continue
            cons = sum(1 for vv in full_post
                       if abs(vv - pm) <= 0.05) / max(1, len(full_post))
            if cons < 0.70:
                continue
        # return-to-baseline: the split is a return, not a departure
        pre_lvl = _med(smL[max(0, k - 7):k])
        if (abs(late - base) < RETURN_TOL
                and abs(pre_lvl - base) >= STEP_MIN
                and abs(late - pre_lvl) >= STEP_MIN):
            continue
        split = (lm, k)
        break
    if split is not None and split[0] >= STEP_MIN:
        _, k = split
        # refine the split by local contrast on the SHORT series,
        # keeping the confirmation span constraints
        k2 = k
        bc = -1.0
        for j in range(max(6, k - 12), min(ng - 6, k + 13)):
            if not _valid_split(tg, j, ng):
                continue
            b = _med(smS[max(0, j - 7):j])
            a = _med(smS[j:min(ng, j + 7)])
            c = a - b
            if c > bc:
                bc, k2 = c, j
        k = k2
        # departure start: walk back from the split until the LONG
        # series is back at the baseline for two readings in a row
        thr = base + RISE_ON
        j = k
        while j >= 2 and not (smL[j - 1] <= thr and smL[j - 2] <= thr):
            j -= 1
        if 0 < j <= k:
            dep = j
            dep_onset = _act_mid(tg, j)
        else:
            dep = k
            dep_onset = _act_mid(tg, k)
        epost = _med(smL[dep:min(ng, dep + max(7, (ng - dep) // 4))])
        if late - epost >= RISE_SLOPE:
            return "sustained_rise", dep_onset
        return "step_stable", _act_mid(tg, k)
    # ---- rule C: clear upward departure only at the very end ----
    for kk in (5, 4, 3, 2):
        if ng - kk < 6:
            continue
        pm = _med(smS[:-kk])
        tm = _med(smS[-kk:])
        if tm - pm < C_THRESH:
            continue
        if smS[-1] - pm < 0.5 * C_THRESH:
            continue
        if smS[-kk - 1] - pm >= C_THRESH:
            continue
        ret = abs(_med(smS[:nq]) - tm) < RETURN_TOL
        if not ret:
            for j in range(0, ng - kk - 6, 3):
                if abs(_med(smS[j:j + 7]) - tm) < RETURN_TOL:
                    ret = True
                    break
        if ret:
            continue
        ft = tg[ng - kk]
        pl = None
        for tt in ta:
            if tt < ft:
                pl = tt
            else:
                break
        if pl is None:
            continue
        if ta[-1] - 0.5 * (pl + ft) < 7:
            return "insufficient_data", None
    return "no_change", None


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    names = sorted(fn for fn in os.listdir(in_dir) if fn.endswith(".in"))
    for fn in names:
        with open(os.path.join(in_dir, fn), encoding="utf-8") as f:
            case = json.loads(f.read().strip())
        label, onset = classify(case["timestamps"], case["values"])
        out = {"label": label, "onset_time": onset}
        with open(os.path.join(out_dir, fn[:-3] + ".out"),
                  "w", encoding="utf-8") as f:
            f.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
