import numpy as np
import pandas as pd

from f1pred import sprint
from f1pred.features import build_features
from test_features import POWER_UNITS, make_data

NO_SPEEDS = pd.DataFrame(columns=["Season", "RoundNumber", "SessionCode", "Abbreviation", "SpeedST", "SpeedI2"])


def with_sprints(entries):
    entries = entries.copy()
    sprint_weekend = entries["RoundNumber"].eq(2)
    rng = np.random.default_rng(1)
    for (season, rnd), idx in entries[sprint_weekend].groupby(["Season", "RoundNumber"]).groups.items():
        n = len(idx)
        sq = rng.permutation(n) + 1.0
        entries.loc[idx, "SprintGrid"] = sq
        entries.loc[idx, "SprintPosition"] = rng.permutation(n) + 1.0
        entries.loc[idx, "SprintClassified"] = entries.loc[idx, "SprintPosition"].astype(int).astype(str)
        if season > 2024:
            entries.loc[idx, "SQPosition"] = sq
            entries.loc[idx, "SQBestSeconds"] = 80 + sq * 0.1
    return entries


def sprint_data():
    entries, laps, conditions = make_data()
    entries = with_sprints(entries.assign(SQPosition=np.nan, SQBestSeconds=np.nan, SprintClassified=None))
    feats = build_features(entries, laps, conditions, POWER_UNITS, NO_SPEEDS)
    return feats, sprint.sprint_rows(feats, NO_SPEEDS)


def test_sprint_rows_use_sprint_grid_sq_and_sprint_result():
    feats, sprints = sprint_data()
    assert set(sprints["RoundNumber"]) == {2}
    assert len(sprints) == len(feats[feats["RoundNumber"].eq(2)])
    row = sprints[sprints["Season"].eq(2025)].iloc[0]
    assert row["Grid"] == row["SprintGrid"] == row["QPosition"] == row["SQPosition"]
    assert row["FinishPosition"] == row["SprintPosition"]
    assert row["OutOfPosition"] == row["Grid"] - row["ExpectedRank"]


def test_weekend_without_sprint_quali_falls_back_to_main_quali():
    feats, sprints = sprint_data()
    old = sprints[sprints["Season"].eq(2024)].set_index("DriverId")
    race = feats[feats["Season"].eq(2024) & feats["RoundNumber"].eq(2)].set_index("DriverId")
    assert old["QPosition"].sort_index().equals(race["QPosition"].sort_index())


def test_backtest_scores_every_mode_on_the_same_sprints():
    feats, sprints = sprint_data()
    results = sprint.backtest(feats, sprints, [2026])
    assert set(results) == set(sprint.MODES)
    assert all(len(r) == 1 for r in results.values())
    means, noise = sprint.summarize(results)
    assert {"WinnerLogLoss", "PointsBrier", "Spearman"} <= set(means.index)


def test_flat_dnf_rate_keeps_front_runner_odds_below_certain():
    feats, sprints = sprint_data()
    history = sprints[sprints["Season"] < 2026].assign(Dnf=[1.0] + [0.0] * (len(sprints[sprints["Season"] < 2026]) - 1))
    race = sprints[sprints["Season"].eq(2026)].assign(Score=lambda d: -d["Grid"])
    out = sprint.with_probabilities(race, [], history)
    assert 0 < sprint.dnf_rate(history) < 1
    assert out["PodiumPct"].max() < 100
