import numpy as np
import pandas as pd
import pytest

from f1pred import probabilities as pb


def test_probabilities_sum_and_follow_scores():
    scores = pd.Series([2.0, 1.0, 0.0, -1.0, -2.0], index=list("abcde"))
    p = pb.finish_probabilities(scores, temperature=1.0)
    assert p["WinPct"].sum() == pytest.approx(100)
    assert p["PodiumPct"].sum() == pytest.approx(300)
    assert p["WinPct"].is_monotonic_decreasing
    assert p["ExpectedPosition"].is_monotonic_increasing


def test_log_likelihood_matches_brute_force():
    s = np.array([1.0, 0.5, -0.2])
    t = 0.7
    w = np.exp(s / t)
    expected = np.log(w[1] / w.sum()) + np.log(w[0] / (w[0] + w[2]))
    assert pb.order_log_likelihood(s, [2, 1, 3], t) == pytest.approx(expected)


def test_top_k_log_likelihood_only_scores_first_picks():
    s = np.array([1.0, 0.5, -0.2, 0.3])
    t = 1.3
    w = np.exp(s / t)
    finish = [2, 1, 4, 3]
    first_pick = np.log(w[1] / w.sum())
    second_pick = np.log(w[0] / (w.sum() - w[1]))
    assert pb.order_log_likelihood(s, finish, t, top_k=1) == pytest.approx(first_pick)
    assert pb.order_log_likelihood(s, finish, t, top_k=2) == pytest.approx(first_pick + second_pick)
    assert pb.order_log_likelihood(s, finish, t, top_k=None) == pytest.approx(pb.order_log_likelihood(s, finish, t))


def test_fit_temperature_recovers_noise_level():
    rng = np.random.default_rng(1)
    races = []
    for i in range(300):
        scores = pd.Series(rng.normal(size=10) * 2)
        finish = pb.simulate_positions(scores, temperature=2.0, n_sims=1, seed=i)[0]
        races.append(pd.DataFrame({"Score": scores, "FinishPosition": finish.astype(float)}))
    assert 1.4 < pb.fit_temperature(races) < 2.9


def test_rolling_probabilities_skips_warmup_and_fits_on_recent_window(monkeypatch):
    seen = []
    monkeypatch.setattr(pb, "fit_temperature", lambda races, *a, **k: seen.append(len(races)) or 1.0)
    races = [pd.DataFrame({"Score": [1.0, 0.0], "FinishPosition": [1.0, 2.0], "RaceIdx": [i, i]})
             for i in range(pb.CALIBRATION_WINDOW + 3)]
    out = pb.rolling_probabilities(races, n_sims=100, warmup=3)
    assert [int(r["RaceIdx"].iloc[0]) for r in out] == list(range(3, len(races)))
    assert seen[-1] == pb.CALIBRATION_WINDOW


def test_grid_prior_follows_history_and_sums():
    history = pd.DataFrame({
        "RaceIdx": [0, 0, 0, 1, 1, 1],
        "Grid": [1, 2, 3, 1, 2, 3],
        "FinishPosition": [1, 2, 3, 2, 1, 3],
    })
    prior = pb.grid_prior(history, pd.Series([1, 2, 3, 4], index=list("abcd")))
    assert prior["WinPct"].sum() == pytest.approx(100)
    assert prior["PodiumPct"].sum() == pytest.approx(300)
    assert prior.loc["a", "WinPct"] == pytest.approx(prior.loc["b", "WinPct"])
    assert prior.loc["c", "WinPct"] < prior.loc["a", "WinPct"]


def test_blend_grid_prior_mixes_only_prior_columns():
    probs = pd.DataFrame({"WinPct": [80.0, 20.0], "PointsPct": [99.0, 90.0]})
    prior = pd.DataFrame({"WinPct": [50.0, 50.0]})
    out = pb.blend_grid_prior(probs, prior, weight=0.5)
    assert out["WinPct"].tolist() == [65.0, 35.0]
    assert out["PointsPct"].tolist() == [99.0, 90.0]


def test_paired_bootstrap_brackets_mean_and_counts_wins():
    diff = np.array([-0.2, -0.1, 0.05, -0.3, 0.1, -0.05])
    out = pb.paired_bootstrap(diff, n_resamples=2000)
    assert out["Mean"] == pytest.approx(diff.mean())
    assert out["Low"] < out["Mean"] < out["High"]
    assert out["ShareBetter"] == pytest.approx(4 / 6)
    assert pb.paired_bootstrap(diff, n_resamples=2000) == out


def test_calibration_report_is_mean_of_race_metrics():
    race = pd.DataFrame({"FinishPosition": [1, 2, 3, 4], "WinPct": [50.0, 30, 15, 5],
                         "PodiumPct": [90.0, 80, 70, 60], "PointsPct": [100.0] * 4})
    rows = pb.race_metrics([race, race.assign(FinishPosition=[2, 1, 3, 4])])
    assert len(rows) == 2
    assert pb.calibration_report([race, race.assign(FinishPosition=[2, 1, 3, 4])]) == rows.mean().to_dict()
