# How Parc Fermé works

The longer write-up behind https://f1.raigon.dev/. The [README](README.md) has setup and the weekly commands.

## What it's actually good at

Straight answer: it doesn't predict the finishing order any better than assuming everyone finishes
where they started. That was tested properly, across 48 races in the 2024 and 2025 seasons, model
against grid, race by race. Everything landed inside the margin of error, and a couple of variants
came out worse.

The percentages are the real output, and a starting grid can't give you those. The grid tells you
Norris starts first. It can't tell you he's 31% to win, or that Stroll has a 33% chance of not
finishing. Those numbers hold up against races that already happened: across 2025 the eventual
winner scored 1.04 on log loss, against 2.99 for treating every driver as equally likely.

The retirement estimate is the weak one. Over 2025 it scores exactly the same as just using the
field's recent failure rate (0.090 Brier each), so no better. It only pulls ahead in 2026 (0.144
against 0.155), when reliability shifted and a per-driver estimate started to matter.

So read the order as "the grid, give or take", and pay attention to the numbers next to it.

## How 2026 went

Rounds 15 to 23 were predicted after qualifying and before the race, then scored afterwards. Over
those 9 races:

| | Model | Starting grid |
|---|---|---|
| Order match (Spearman, 1 is perfect) | 0.77 | 0.65 |
| Podium spots called | 67% | 56% |
| Places off per driver | 3.1 | 3.7 |
| Winners picked | 5 of 9 | 6 of 9 |

Nine races is too few to say it beats the grid, and the full-season backtests above say it doesn't.
Polymarket an hour before the start priced the winner better: 0.95 log loss against the model's
1.55. The market knows about upgrades, strategy and weather, which qualifying doesn't.

Rounds 1 to 14 were filled in afterwards, still only from earlier races, so the whole season has a
page. Treat those as a replay, not a test: the feature set was picked partly by backtesting on
rounds 4 to 14, so they flatter the model. All 23 together come to 0.73 against 0.67 on order and
15 of 23 winners for both. The [season review](https://f1.raigon.dev/2026/review/) has the best
calls and the biggest misses. The running tally is in `data/processed/predictions/scorecard.csv`.

## How it works

Practice, qualifying, sprint and race sessions from 2022 on. Telemetry is never loaded, since it was
97% of the storage and lap times already carry the pace.

The model mostly looks at the grid and qualifying: grid slot, pit-lane start, qualifying position,
gap to pole, gap to teammate. On top of that it gets one pace estimate: where the driver ranks on
practice lap time, recent finishes and the team's recent qualifying, and how far behind that they're
starting. That's for the fast car stuck at the back, like Antonelli going from 19th on the grid to a
win at Monza. It also knows the track: how well grid order has held there before and how often it
brings out a safety car, so starting 16th in Baku counts for less than starting 16th in Monaco. Both
improved the 2024 and 2025 backtests but not the (shorter) 2026 one.

It also knows whether it rained in practice, qualifying or a sprint that weekend. A wet weekend
tends to scramble qualifying, so the model leans on the grid less, and drivers who usually gain
places in the wet get a nudge. It lowered winner log loss in every season from 2023 to 2026. The
actual race-day rain didn't help on its own, so there's no forecast in it.

Raw practice pace, recent form, career record and track history are all built and available, just
switched off, because on their own they made things worse. With about 100 races to learn from, the
model memorises those features instead of learning from them.

Underneath it's an `XGBRanker` in pairwise mode, so it learns to order drivers within a race rather
than guess each position on its own. The percentages come from simulating each race 20,000 times
from those scores, with the spread tuned on how the top three actually finished recently. A separate
model estimates each driver's chance of retiring and drops them to the back. Win and podium chances
are then mixed 70/30 with how often that grid slot has won or podiumed before, which reins in an
overconfident favourite. It helped winner and podium scores in every season from 2024 to 2026.

Every measurement is walk-forward, so predicting a race only ever uses races that happened before
it. Tests in `tests/test_features.py` guard against leaking future information.

## A race weekend, step by step

`next` runs these for you. Run it after qualifying and before the race, since qualifying is what it works from. Timing data
takes a few minutes to land, so give it about 90 minutes after the session starts.

```
python -m f1pred weekend 2026 16
```

That fetches the new sessions, rebuilds, predicts and saves everything for the race in
`data/processed/predictions/2026/round_16/`. Open the `.html` in any browser, or send the `.png`, a
full-page picture made with your installed Edge or Chrome. If qualifying isn't out yet it stops and
says so; add `--wait 60` to keep retrying every 5 minutes for up to an hour.

The same thing as separate steps, e.g. to re-run just the prediction after adding a penalty:

```
python -m f1pred fetch --seasons 2026 --rounds 16
python -m f1pred build
python -m f1pred predict 2026 16 --no-refresh
python -m f1pred report 2026 16
```

Use the round number rather than the race name. A number is used as-is, while a name gets
fuzzy-matched and can quietly land on the wrong event.

Once the race is over, `python -m f1pred score --refresh` tells you how it did and updates
`scorecard.csv`. Run `python -m f1pred market 2026` before it to save Polymarket's winner odds from
an hour before the start; `score` then puts the market's winner log loss next to ours, and the
site shows both on each race page and the scorecard. Prices stay
up after the race, so it can catch up on any round you missed.

**The starting grid is fetched for you.** Penalties never appear in the timing data (Antonelli's
12-place drop at Monza isn't in any qualifying message), so `predict` pulls the official starting
grid from formula1.com, with OpenF1 as a backup. The race page says which one it used. If neither
has published it yet, the model assumes everyone starts where they qualified and the page says the
grid is provisional.

You can still set it by hand, which skips the fetch:

```
python -m f1pred weekend 2026 16 --penalty VER=5 --pitlane STR
```

Prefer the exact slot when you know it: `--grid RUS=19`. "Back of the grid" depends on who else got
penalised, so at Singapore 2026 `--penalty RUS=30` put Russell 22nd when he actually started 19th.

**Run it before the race starts.** Once the result exists, `predict` refuses, since a prediction made
in hindsight doesn't count when you score it. `--backfill` saves one anyway.

## The other commands

`fetch` on its own downloads every season from 2022 to now. It's resumable, skips what it already
has, and ignores sessions that haven't happened yet. FastF1 allows 500 calls an hour so a full
download takes a few hours, but week to week it only grabs the new sessions.

`build` combines the downloads and runs sanity checks. `backtest` replays past races, which is the
only honest way to tell whether a change helped. Add `--probabilities` to score the percentages
too, and judge changes on those (winner log loss, podium and points Brier) over the full 2024 and
2025 seasons. Beating grid order by a hair on 2026 alone is noise.

`season 2026` builds one page for the whole season: model against grid order race by race, and
whether the podium percentages came true about as often as they said.
