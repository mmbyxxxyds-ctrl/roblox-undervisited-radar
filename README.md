# Undervisited Radar — Rank the Next Roblox Breakout

[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=roblox-undervisited-radar)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/mmbyxxxyds-ctrl/roblox-undervisited-radar/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=roblox-undervisited-radar)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/mmbyxxxyds-ctrl/roblox-undervisited-radar/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=roblox-undervisited-radar)

Entry for the make.fun bounty
[Undervisited Radar: Rank the Next Roblox Breakout](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
($500 prize pool). `main.py` reads one snapshot of Roblox game records
and writes the eligible games (under 25,000 total visits) most likely to
pass 100,000 visits within the next 30 days, likeliest first.

## How to run

The grader mounts one snapshot at `/input/<id>.in` and reads the answer
from `/output/<id>.out`:

```sh
python3 main.py
```

For local testing you can also pass the paths explicitly:

```sh
python3 main.py examples/input/p01.in /tmp/p01.out
```

Python 3.13, standard library only, no network. Runs in ~0.1 s per
snapshot (cap is 2 s) and is fully deterministic.

## How it ranks

The snapshots are simulated, so the signal has to come from the shape of
each game's 14 daily visit counts, not from names or ids:

1. **Robust level and growth.** Each game's daily counts are fitted with
   a winsorized Theil–Sen log-linear fit, after cutting out a one-day
   spike that fades within days. That separates steady growers from
   spike-and-fade games and from flat games.
2. **Two small models, fitted on the 12 public practice snapshots.**
   A logistic model estimates P(breakout) and a ridge model estimates
   log future coverage (future visits vs. the visits still needed to
   reach 100,000). The final order is the rank-sum of the two.
3. **Archetype prior.** Steady growers break out most often (~9% in
   practice), new launches less (~6%), flat/spike/fading games almost
   never (0–1%). The logistic probability is adjusted by that prior.
4. **Week kind from platform drift.** The median growth of the
   established games (25,000+ visits) shows the week's kind: strongly
   negative drift means a week where nothing broke out, so the answer
   is an empty list (an empty list is the only passing answer there).
   Otherwise the list length adapts — viral weeks 10 picks, normal
   weeks 7, quiet weeks 3 — because extra wrong picks dilute the
   score when only a few games break out. Games whose visits are
   clearly fading are never picked.

## Practice results (official checker, dev bar 0.4)

| case | score | | case | score |
| ---- | ----- | | ---- | ----- |
| ex1  | 1.000 | | p07  | 0.632 |
| p01  | 0.296 | | p08  | 1.000 |
| p02  | 0.765 | | p09  | 0.842 |
| p03  | 0.765 | | p10  | 1.000 |
| p04  | 0.510 | | p11  | 1.000 |
| p05  | 0.448 | | p12  | 1.000 |
| p06  | 0.638 | | | |

12 of 13 pass at the 0.4 bar. p01 (0.296) still passes the 0.2 bar;
its second breakout is a 3-day-old launch whose future is genuinely
hard to read from the snapshot. The three no-breakout weeks are all
answered with an empty list.
