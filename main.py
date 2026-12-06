#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot (JSON: {"snapshot_date": ..., "games": [...]}) from
/input/<id>.in and writes {"ranked": [...]} to /output/<id>.out.

Method (fitted on the 12 public practice snapshots, leave-one-case-out
validated): each eligible game (visits < 25000) gets a robust level and
daily log-growth rate from its 14 daily counts (winsorized Theil-Sen fit,
with an explicit one-day-spike cut). Two small models score it -- a
logistic model for P(breakout) and a ridge model for log future coverage
-- and the final order is the rank-sum of the two, with the logistic
probability adjusted by an archetype prior (steady growers break out most
often, launches less, flat/spike/fading games rarely). The whole
platform's drift (median growth of the established games) tells us the
week kind: a strongly negative drift means a week where nothing broke
out, so we answer with an empty list; otherwise the list length adapts
to the week (viral 10, normal 7, quiet 3), because extra wrong picks
dilute the score when only a few games break out.

Standard library only. Deterministic: no randomness, stable ordering.
"""

import json
import math
import os
import sys

# ---------------------------------------------------------------- models
# Fitted on the 12 public practice snapshots (logistic: L2=10 on the
# breakout indicator; ridge: L2=1 on log future coverage). Feature order:
# [1, log level, slope, nnz/14, log visits, fav ratio, log session,
#  log days since release, spike ratio, week drift, slope*nnz/14,
#  log level*slope, launch flag, max day jump, last3/prev3 accel,
#  fav*slope, log session*slope, slope*nnz/(nnz+3)].
# Weights include the intercept at index 0; MU/SD standardize features
# 1..17 (the intercept is not standardized).
LOG_W = [-5.606161, 0.994141, -0.208955, -0.020619, 0.391337, 0.407683,
         0.44029, -0.28628, -0.101664, 0.685903, 0.752685, 0.300735,
         0.144759, -0.258678, 0.090243, -0.073192, -0.032402, 0.222237]
LOG_MU = [4.566892, 0.005827, 0.852258, 8.059432, 0.052467, 2.459892,
          3.572775, 2.970668, -0.002717, 0.003598, 0.045733, 0.127312,
          2.374386, 1.340083, 0.000408, 0.017001, 0.003655]
LOG_SD = [1.524711, 0.087362, 0.287697, 1.316321, 0.029847, 0.620091,
          1.581743, 4.494699, 0.018776, 0.059165, 0.500189, 0.333322,
          2.53692, 0.959442, 0.005321, 0.225758, 0.058084]
LIN_W = [-3.438779, 1.478101, -0.843161, 0.185207, 0.053419, 0.044084,
         0.085409, -0.098516, 0.01852, 0.108649, 0.06173, 0.162348,
         0.080891, 0.058328, 0.024582, 0.05162, 0.25949, 0.688074]
LIN_MU = LOG_MU
LIN_SD = LOG_SD

# Archetype priors (breakout rate of steady growers = 1). The logistic
# probability is multiplied by the square root of the prior.
PRIOR = {"grower": 1.0, "launch": 0.63, "flat": 0.30, "spike": 0.20,
         "fading": 0.05}

# Week drift (median daily log-growth of established games) below this
# means a week where nothing broke out: answer with an empty list.
GATE_DRIFT = -0.016
# Drift at/above this is a viral week (10 picks); at/above -0.003 a
# normal week (7 picks); below that a quiet week (3 picks).
VIRAL_DRIFT = 0.015
NORMAL_DRIFT = -0.003
# Games whose daily visits are clearly fading never broke out in practice.
FADE_SLOPE = -0.02


# ---------------------------------------------------------------- helpers
def _med(values):
    s = sorted(values)
    return s[len(s) // 2] if s else 0.0


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def _robust_level_slope(daily):
    """Robust (level, daily log-slope) of a game's daily visits.

    A one-day spike that fades is cut out first (a >3x jump from a
    nonzero base, followed by days averaging under 60% of the spike
    day, or a spike on the last day). The slope is then the median
    pairwise (Theil-Sen) slope of the winsorized log counts, and the
    level is the fitted value at the last day, clamped to the recent
    tail so a short ramp cannot inflate it without bound.
    """
    n = len(daily)
    base_med = _med([v for v in daily if v > 0])
    cut = None
    for j in range(1, n):
        prev = daily[j - 1]
        if prev > 0 and daily[j] > 3.0 * prev and daily[j] > 3.0 * base_med:
            after = daily[j + 1:]
            if after and _mean(after) < 0.6 * daily[j]:
                cut = j
                break
            if not after:
                cut = j
                break
    series = daily if cut is None else daily[:cut]
    pts = [(i, v) for i, v in enumerate(series) if v > 0]
    if not pts:
        return 0.0, 0.0
    m = _med([v for _, v in pts])
    cap = 3.0 * m if m > 0 else float("inf")
    pts = [(i, min(v, cap)) for i, v in pts]
    if len(pts) == 1:
        return float(pts[0][1]), 0.0
    slopes = []
    for a in range(len(pts)):
        for b in range(a + 1, len(pts)):
            ia, va = pts[a]
            ib, vb = pts[b]
            if ib > ia:
                slopes.append((math.log(vb) - math.log(va)) / (ib - ia))
    slope = _med(slopes) if slopes else 0.0
    last_idx = len(series) - 1
    inter = _med([math.log(v) - slope * i for i, v in pts])
    level = math.exp(inter + slope * last_idx)
    tail = [v for v in series[-3:] if v > 0]
    if tail:
        level = min(level, 2.0 * max(tail) + 1.0)
        level = max(level, 0.25 * _med(tail))
    return level, slope


def _archetype(game, level, slope):
    daily = game["daily_visits"]
    nnz = sum(1 for v in daily if v > 0)
    nz = [v for v in daily if v > 0]
    spike = (max(daily) / _med(nz)) if nz and _med(nz) > 0 else 1.0
    if nnz <= 4:
        return "launch"
    if spike > 6:
        return "spike"
    if slope > 0.03:
        return "grower"
    if slope < -0.03:
        return "fading"
    return "flat"


def _features(game, level, slope, drift):
    daily = game["daily_visits"]
    nnz = sum(1 for v in daily if v > 0)
    nz = [v for v in daily if v > 0]
    spike = (max(daily) / _med(nz)) if nz and _med(nz) > 0 else 1.0
    visits = game["visits"]
    fav = game["favorites"] / visits if visits else 0.0
    sess = game["avg_session_min"]
    log_level = math.log(max(1.0, level))
    log_sess = math.log(max(1.0, sess))
    sl = max(-0.2, min(1.0, slope))
    jump = 1.0
    for a, b in zip(daily, daily[1:]):
        if a > 0 and b / a > jump:
            jump = b / a
    last3 = _mean(daily[-3:])
    prev3 = _mean(daily[-6:-3]) if len(daily) >= 6 else _mean(daily[:3])
    accel = last3 / prev3 if prev3 > 0 else (2.0 if last3 > 0 else 1.0)
    return [
        1.0,
        log_level,
        sl,
        nnz / 14.0,
        math.log(max(1.0, visits)),
        fav,
        log_sess,
        math.log(max(1.0, game["days_since_release"])),
        min(spike, 20.0),
        drift,
        sl * (nnz / 14.0),
        log_level * sl,
        1.0 if nnz <= 4 else 0.0,
        min(jump, 10.0),
        min(accel, 5.0),
        fav * sl,
        log_sess * sl,
        sl * (nnz / (nnz + 3.0)),
    ]


def _model_score(weights, mu, sd, feats):
    total = weights[0]
    for i in range(17):
        total += weights[i + 1] * (feats[i + 1] - mu[i]) / sd[i]
    return total


def rank(snapshot):
    """Return the ranked list of game ids for one snapshot."""
    games = snapshot["games"]
    big = [g for g in games if g["visits"] >= 25000]
    pool = big if big else games
    drift = _med([_robust_level_slope(g["daily_visits"])[1] for g in pool])
    if drift < GATE_DRIFT:
        return []
    elig = [g for g in games if g["visits"] < 25000]
    scored = []
    for g in elig:
        level, slope = _robust_level_slope(g["daily_visits"])
        feats = _features(g, level, slope, drift)
        logit = _model_score(LOG_W, LOG_MU, LOG_SD, feats)
        prob = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, logit))))
        prob *= PRIOR[_archetype(g, level, slope)] ** 0.5
        cover = _model_score(LIN_W, LIN_MU, LIN_SD, feats)
        scored.append((prob, cover, slope, g["id"]))
    # Rank-sum ensemble of the two models (stable sort keeps snapshot
    # order for exact ties, so the run is deterministic).
    by_prob = sorted(range(len(scored)), key=lambda i: -scored[i][0])
    by_cover = sorted(range(len(scored)), key=lambda i: -scored[i][1])
    rank_prob = {i: r for r, i in enumerate(by_prob)}
    rank_cover = {i: r for r, i in enumerate(by_cover)}
    order = sorted(range(len(scored)),
                   key=lambda i: rank_prob[i] + rank_cover[i])
    if drift >= VIRAL_DRIFT:
        limit = 10
    elif drift >= NORMAL_DRIFT:
        limit = 7
    else:
        limit = 3
    picks = []
    for i in order:
        if scored[i][2] < FADE_SLOPE:
            continue
        picks.append(scored[i][3])
        if len(picks) >= limit:
            break
    return picks


def main(argv):
    if len(argv) >= 3:
        in_path, out_path = argv[1], argv[2]
    else:
        in_dir = "/input"
        out_dir = "/output"
        names = sorted(n for n in os.listdir(in_dir) if n.endswith(".in"))
        if not names:
            return 0
        stem = names[0][:-3]
        in_path = os.path.join(in_dir, names[0])
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, stem + ".out")
    try:
        with open(in_path, "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
        picks = rank(snapshot)
    except Exception:
        picks = []
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": picks}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
