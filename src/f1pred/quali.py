"""Qualifying predictions after the last practice session: practice pace plus recent qualifying form."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pandas as pd

from f1pred import config, evaluate, probabilities
from f1pred import model as ranker
from f1pred.build import normalize_location
from f1pred.features import RACE_KEYS, _prior_rolling

FEATURES = ["PracticeGapPct", "PracticeRank", "PracticeTeammatePct", "DrvQPosLast3", "TeamQPosLast3", "FormRank"]
MODES = ["model", "practice"]
Q3_TOP = 10
PRACTICE_CODES = ["FP3", "FP2", "FP1"]
ROSTER_COLS = ["DriverId", "Abbreviation", "TeamId", "TeamName"]


def quali_rows(feats: pd.DataFrame) -> pd.DataFrame:
    """One row per driver per weekend, qualifying order as the target and practice order as the baseline."""
    df = feats.sort_values(["RaceIdx", "QPosition"]).reset_index(drop=True)
    df["DrvQPosLast3"] = _prior_rolling(df, ["Season", "DriverId"], "QPosition", 3).fillna(df["TeamQPosLast3"])
    df["FormRank"] = df.groupby(RACE_KEYS)["DrvQPosLast3"].rank()
    # "Grid" is the baseline the site and scorer compare against: practice order, no time last.
    df["Grid"] = df["PracticeRank"].fillna(df["NStarters"])
    df["FinishPosition"] = df["QPosition"]
    df["Classified"] = df["QPosition"].map(lambda p: "" if pd.isna(p) else str(int(p)))
    df["Dnf"] = 0.0
    return df


def with_roster(entries: pd.DataFrame, season: int, rnd: int, raw_dir: Path | None = None) -> pd.DataFrame:
    """Add the drivers of the round's latest practice session when qualifying hasn't been run yet."""
    if ((entries["Season"] == season) & (entries["RoundNumber"] == rnd)).any():
        return entries
    raw_dir = raw_dir or config.RAW_DIR
    path = next((p for code in PRACTICE_CODES
                 if (p := raw_dir / str(season) / f"R{rnd:02d}_{code}_results.parquet").exists()), None)
    if path is None:
        raise SystemExit(f"No practice results for {season} round {rnd} yet.")
    fp = pd.read_parquet(path).replace({c: {"": pd.NA, "nan": pd.NA} for c in ROSTER_COLS})
    fp = fp.dropna(subset=["Abbreviation"])
    roster = fp[RACE_KEYS + ["EventName", "EventFormat", "Location"] + ROSTER_COLS].copy()
    roster["Location"] = roster["Location"].map(normalize_location)
    return pd.concat([entries, roster], ignore_index=True)


def quali_indices(rows: pd.DataFrame, seasons: list[int]) -> list[int]:
    done = rows[rows["Season"].isin(seasons) & rows["FinishPosition"].notna()]
    return [int(i) for i in sorted(done["RaceIdx"].unique())]


def predict_quali(rows: pd.DataFrame, idx: int, mode: str = "model") -> pd.DataFrame:
    target = rows[rows["RaceIdx"] == idx]
    train = ranker.training_rows(rows[rows["RaceIdx"] < idx])
    if mode == "practice" or train.empty:
        out = target.assign(Score=-target["Grid"])
        out["PredictedPosition"] = out["Score"].rank(ascending=False, method="first").astype(int)
        return out.sort_values("PredictedPosition")
    model = ranker.fit(train, target_era=config.era_index(int(target["Season"].iloc[0])), features=FEATURES)
    return ranker.predict_order(model, target)


def walk_forward(rows: pd.DataFrame, indices: list[int], mode: str = "model") -> Iterator[pd.DataFrame]:
    for idx in indices:
        yield ranker.training_rows(predict_quali(rows, idx, mode))


def with_probabilities(race: pd.DataFrame, prior: list[pd.DataFrame], n_sims: int = 10_000) -> pd.DataFrame:
    """Pole, top-3 and Q3 chances, the spread fit on earlier qualifying sessions only."""
    prior = prior[-probabilities.CALIBRATION_WINDOW:]
    temperature = (probabilities.fit_temperature(prior, config.CALIBRATION_TOP_K)
                   if len(prior) >= probabilities.MIN_CALIBRATION_RACES else probabilities.DEFAULT_TEMPERATURE)
    probs = probabilities.finish_probabilities(race["Score"], temperature, n_sims, points_top=Q3_TOP)
    return race.join(probs).assign(Temperature=temperature, CalibrationRaces=len(prior))


def backtest(rows: pd.DataFrame, seasons: list[int], modes: list[str] = MODES,
             warmup: int = probabilities.CALIBRATION_WINDOW) -> dict[str, pd.DataFrame]:
    indices = quali_indices(rows, seasons)
    before = [i for i in quali_indices(rows, sorted(rows["Season"].unique())) if i < indices[0]][-warmup:]
    out = {}
    for mode in modes:
        races = list(walk_forward(rows, before + indices, mode))
        metrics = []
        for i in range(len(before), len(races)):
            race = races[i]
            scored = with_probabilities(race, races[:i])
            row = {"Season": int(race["Season"].iloc[0]), "RoundNumber": int(race["RoundNumber"].iloc[0]),
                   "EventName": race["EventName"].iloc[0],
                   **evaluate.race_metrics(race["FinishPosition"], race["PredictedPosition"])}
            probs = probabilities.race_metrics([scored], points_top=Q3_TOP).iloc[0]
            metrics.append({**row, **probs[["WinnerLogLoss", "PodiumBrier", "PointsBrier"]].to_dict()})
        out[mode] = pd.DataFrame(metrics)
    return out


def summarize(results: dict[str, pd.DataFrame], base: str = "practice") -> tuple[pd.DataFrame, pd.DataFrame]:
    metrics = [c for c in results[base].columns if c not in ("Season", "RoundNumber", "EventName")]
    means = pd.DataFrame({mode: r[metrics].mean() for mode, r in results.items()})
    noise = {}
    for mode in results:
        if mode == base:
            continue
        for metric, sign in [("WinnerLogLoss", 1), ("PodiumBrier", 1), ("PointsBrier", 1), ("Spearman", -1)]:
            diff = sign * (results[mode][metric] - results[base][metric]).to_numpy()
            noise[(mode, metric)] = probabilities.paired_bootstrap(diff)
    return means, pd.DataFrame(noise).T


OUTPUT_COLS = ["PredictedPosition", "Abbreviation", "TeamName", "Grid",
               "WinPct", "PodiumPct", "PointsPct", "ExpectedPosition"]


def prediction_path(season: int, rnd: int) -> Path:
    # Own folder, so the race scorer's round_*/*_R*.csv glob never picks qualifying up.
    return config.prediction_path(season, rnd, "").parent / "quali" / f"{season}_R{rnd:02d}_quali.csv"


def quali_start_utc(season: int, rnd: int) -> str:
    try:
        import fastf1
        event = fastf1.get_event(season, rnd)
        slot = next(i for i in range(1, 6) if event[f"Session{i}"] == "Qualifying")
        start = pd.Timestamp(event[f"Session{slot}DateUtc"])
    except Exception:
        return ""
    return "" if pd.isna(start) else start.strftime("%Y-%m-%d %H:%M:%S")


def run(season: int, event: str, refresh: bool = True, backfill: bool = False) -> pd.DataFrame:
    from f1pred import build, fetch, predict
    from f1pred.features import build_features

    rnd = predict.resolve_round(season, event)
    if refresh:
        fetch.run([season], rounds=[rnd])
        build.run()
    entries, laps, conditions = build.load_processed()
    feats = build_features(with_roster(entries, season, rnd), laps, conditions)
    rows = quali_rows(feats)
    race = rows[(rows["Season"] == season) & (rows["RoundNumber"] == rnd)]
    if race["PracticeGapPct"].isna().all():
        raise SystemExit(f"No practice laps for {season} round {rnd} yet.")
    already_run = bool(race["FinishPosition"].notna().any())
    if already_run and not backfill:
        raise SystemExit(f"{season} round {rnd} qualifying has already been run. Pass --backfill to save one anyway.")
    path = prediction_path(season, rnd)
    predict.guard_saved_prediction(path, already_run)

    idx = int(race["RaceIdx"].iloc[0])
    prior = [i for i in quali_indices(rows, sorted(rows["Season"].unique())) if i < idx]
    prior_races = list(walk_forward(rows, prior[-probabilities.CALIBRATION_WINDOW:]))
    pred = with_probabilities(predict_quali(rows, idx), prior_races, n_sims=20_000)
    out = pred[OUTPUT_COLS].round(1)

    missing = int(race["PracticeGapPct"].isna().sum())
    path.parent.mkdir(parents=True, exist_ok=True)
    out.assign(
        DriverId=pred["DriverId"],
        EventName=race["EventName"].iloc[0],
        Session="Qualifying",
        PreRace=not already_run,
        PredictedAtUTC=pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M:%S"),
        RaceStartUTC=quali_start_utc(season, rnd),
        GridOverrides="",
        GridSource="",
        Temperature=pred["Temperature"].iloc[0],
        CalibrationRaces=int(pred["CalibrationRaces"].iloc[0]),
        Warnings=f"{missing} driver(s) without a practice lap" if missing else "",
    ).to_csv(path, index=False)
    print(f"\n{race['EventName'].iloc[0]} {season} qualifying: predicted order "
          f"(temperature {pred['Temperature'].iloc[0]:.2f}, calibrated on {len(prior_races)} sessions)")
    print(out.to_string(index=False))
    print(f"\nSaved {path}")
    return out
