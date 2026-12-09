# f1-prediction

Published as **Parc Fermé**, race odds locked after qualifying: https://f1.raigon.dev/

Predicts an F1 race once qualifying is done: the finishing order, plus each driver's chance of
winning, reaching the podium, scoring points, or retiring. Saves it as a web page you can open on
your phone or send to someone.

![Predicted order against the result for the 2026 São Paulo Grand Prix](docs/site-result.png)

![Win, podium, points and DNF chances for all 22 drivers](docs/site-field.png)

The 2026 season is done: [2026 in review](https://f1.raigon.dev/2026/).

It doesn't beat "everyone finishes where they started" on order. The useful part is the percentages,
which hold up against past races. The full story, how the model works and every command are in
[WRITEUP.md](WRITEUP.md).

## Running it

Double-click `next.bat`, or run `python -m f1pred next`. It looks at the
schedule and does whatever's due: predicts after qualifying, predicts again once the official
grid is out, and scores after the race. If nothing's due it tells you the next session. Add
`--publish` to commit and push `site/` too (only on `main`). `--penalty`, `--pitlane` and `--grid`
work the same as on `predict`; given after the race is already predicted, they predict it again.

To skip the clicking, `scripts/schedule-next.ps1` sets up a Windows task that runs
`next --publish --notify` hourly from Friday 16:00 to Monday 18:00 Manila time (that covers every sprint quali, quali and result, including races in the Americas that end on Monday), logging to `data/next.log`. `--notify`
pops a Windows toast when a step finishes or fails. Outside a race weekend it just exits. `scripts/schedule-next.ps1 -Remove` takes it off again.

`--publish` also mirrors `data/raw` and the saved predictions to an orphan `data` branch, and
copies in any files there that are missing locally (it never overwrites). The `Next` workflow
uses that branch to run `next --publish` every 3 hours on GitHub, so a race still gets
predicted and scored when the PC is off.

After a race, `python -m f1pred score --refresh` scores it and rebuilds `site/`. Commit and push
`site/` and GitHub deploys it about a minute later. `python -m f1pred site` rebuilds the site on its own.

Sprints: `python -m f1pred sprint <season> <round>` after sprint qualifying. It reuses the race
model with the sprint grid and SQ times, and tunes the odds on past sprints only. On 24 sprints
(2023-2026) it's level with the sprint grid on win and podium odds and a bit worse on order.
`sprint-backtest` reruns that check. It shows as a Sprint tab on the race page.

## Upkeep

Each new season, add a row per team to `reference/power_units.csv`. `build` warns if one is missing.
When the regulations change (next expected 2031), add that year to `ERA_STARTS` in
`src/f1pred/config.py`, since races from the same era get 3x training weight when the pecking order
resets.

The retirement model gives races from the current era 10x weight, because reliability resets with new
cars. Without that it predicted about 14% retirements in 2026 against a real 18%; with it, 17%.

## Setup

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install -e .
pytest
```

The notebooks need Jupyter on top: `pip install -r requirements-dev.txt`, then pick the `.venv`
kernel.

## Layout

```
src/f1pred/   fetch, build, features, model, evaluate, probabilities, dnf, predict, sprint, report,
              score, market, season, weekend, plotting
  web/        the website: page data, SVG charts, Jinja templates and CSS
tests/        one test file per module, plus leakage checks in test_features.py
notebooks/    exploration and review only
reference/    power_units.csv, engine supplier per team per season
```
