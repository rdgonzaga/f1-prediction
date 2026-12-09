"""Sprint predictions after sprint qualifying: the race model fed the sprint grid and SQ times."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd

from f1pred import config, evaluate, probabilities
from f1pred import model as ranker
from f1pred.features import DNF_CODES, FEATURES, RACE_KEYS, _teammate_gap, top_speed

POINTS_TOP = 8
MODES = ["race", "sprint_only", "grid"]


def sprint_rows(feats: pd.DataFrame, speeds: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per driver per sprint weekend, quali inputs swapped for SQ and the sprint grid."""
    if speeds is None:
        from f1pred import speeds as speed_data
        speeds = speed_data.load()
    weekend = feats.groupby(RACE_KEYS)
    is_sprint = weekend["SprintGrid"].transform(lambda s: s.notna().any()) | weekend["SQPosition"].transform(
        lambda s: s.notna().any())
    df = feats[is_sprint].copy()

    # 2022 had no sprint quali: Friday qualifying set the sprint grid.
    has_sq = df.groupby(RACE_KEYS)["SQPosition"].transform(lambda s: s.notna().any())
    df["QPosition"] = df["SQPosition"].where(has_sq, df["QPosition"])
    df["QBestSeconds"] = df["SQBestSeconds"].where(has_sq, df["QBestSeconds"])
    df["QGapPct"] = (df["QBestSeconds"] / df.groupby(RACE_KEYS)["QBestSeconds"].transform("min") - 1) * 100
    df["QGapTeammatePct"] = _teammate_gap(df, "QBestSeconds")

    df = with_grid(df, df["SprintGrid"].fillna(df["QPosition"]))

    clip = top_speed(speeds, feats, quali_session="SQ")[RACE_KEYS + ["TeamId", "QClipGap"]]
    df = df.drop(columns="QClipGap").merge(clip, on=RACE_KEYS + ["TeamId"], how="left")

    df["FinishPosition"] = df["SprintPosition"]
    df["Classified"] = df["SprintClassified"]
    classified = df["Classified"].astype("string")
    df["Dnf"] = classified.isin(DNF_CODES).astype(float).where(classified.notna())
    for col in ["Grid", "QPosition", "QGapPct", "QGapTeammatePct", "OutOfPosition", "QClipGap"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    return df.sort_values(["RaceIdx", "Grid"]).reset_index(drop=True)


def with_grid(df: pd.DataFrame, grid: pd.Series) -> pd.DataFrame:
    """Set the sprint grid; slot 0 is a pit lane start, placed last."""
    df = df.assign(Grid=grid.astype(float))
    df["GridPitlane"] = df["Grid"].eq(0).astype(float)
    df.loc[df["Grid"].eq(0), "Grid"] = df["NStarters"]
    df["OutOfPosition"] = df["Grid"] - df["ExpectedRank"]
    return df


def official_grid(race: pd.DataFrame, season: int, rnd: int) -> tuple[pd.Series | None, str]:
    """The published sprint grid, or None and "provisional" while only the SQ order is known."""
    import fastf1
    from f1pred import grid
    try:
        event = fastf1.get_event(season, rnd)
    except Exception:
        return None, "provisional"
    fetched, source = grid.fetch(season, event["Country"], event["Location"], event["EventName"], sprint=True)
    slots = race["Abbreviation"].map(fetched)
    if not fetched or slots.isna().any():
        return None, "provisional"
    return slots, source


def sprint_indices(sprints: pd.DataFrame, seasons: list[int]) -> list[int]:
    done = sprints[sprints["Season"].isin(seasons) & sprints["FinishPosition"].notna()]
    return [int(i) for i in sorted(done["RaceIdx"].unique())]


def predict_sprint(feats: pd.DataFrame, sprints: pd.DataFrame, idx: int, mode: str,
                   features: list[str] = FEATURES) -> pd.DataFrame:
    target = sprints[sprints["RaceIdx"] == idx]
    pool = feats if mode == "race" else sprints
    train = ranker.training_rows(pool[pool["RaceIdx"] < idx])
    # The first ever sprint has nothing for a sprint-only model to learn from.
    if mode == "grid" or train.empty:
        out = target.assign(Score=-target["Grid"])
        out["PredictedPosition"] = out["Score"].rank(ascending=False, method="first").astype(int)
        return out.sort_values("PredictedPosition")
    model = ranker.fit(train, target_era=config.era_index(int(target["Season"].iloc[0])), features=features)
    return ranker.predict_order(model, target)


def walk_forward(feats: pd.DataFrame, sprints: pd.DataFrame, indices: list[int], mode: str) -> Iterator[pd.DataFrame]:
    for idx in indices:
        yield ranker.training_rows(predict_sprint(feats, sprints, idx, mode))


def dnf_rate(history: pd.DataFrame) -> float:
    """Share of earlier sprint starters who retired: one flat chance, sprints are too few to split by driver."""
    started = history[history["FinishPosition"].notna() & history["Classified"].astype("string").ne("W")]
    return float(started["Dnf"].mean()) if started["Dnf"].notna().any() else 0.0


def with_probabilities(race: pd.DataFrame, prior_sprints: list[pd.DataFrame], history: pd.DataFrame,
                       n_sims: int = 10_000, dnf: bool = True) -> pd.DataFrame:
    """Temperature fit on earlier sprints only; with `dnf`, finishers only, as retirements are drawn separately."""
    prior = prior_sprints[-probabilities.CALIBRATION_WINDOW:]
    temperature = (probabilities.fit_temperature(prior, config.CALIBRATION_TOP_K, finishers_only=dnf)
                   if len(prior) >= probabilities.MIN_CALIBRATION_RACES else probabilities.DEFAULT_TEMPERATURE)
    dnf_prob = np.full(len(race), dnf_rate(history)) if dnf else None
    probs = probabilities.finish_probabilities(race["Score"], temperature, n_sims, dnf_prob=dnf_prob,
                                               points_top=POINTS_TOP)
    probs = probabilities.blend_grid_prior(probs, probabilities.grid_prior(history, race["Grid"]))
    return race.join(probs).assign(Temperature=temperature, CalibrationSprints=len(prior))


def backtest(feats: pd.DataFrame, sprints: pd.DataFrame, seasons: list[int], modes: list[str] = MODES,
             dnf: bool = True) -> dict[str, pd.DataFrame]:
    """Per-sprint order and probability metrics for each mode, all sprints before the first as warmup."""
    indices = sprint_indices(sprints, seasons)
    warmup = [i for i in sprint_indices(sprints, sorted(sprints["Season"].unique())) if i < indices[0]]
    out = {}
    for mode in modes:
        races = list(walk_forward(feats, sprints, warmup + indices, mode))
        rows = []
        for i in range(len(warmup), len(races)):
            race = races[i]
            history = sprints[sprints["RaceIdx"] < race["RaceIdx"].iloc[0]]
            scored = with_probabilities(race, races[:i], history, dnf=dnf)
            row = {"Season": int(race["Season"].iloc[0]), "RoundNumber": int(race["RoundNumber"].iloc[0]),
                   "EventName": race["EventName"].iloc[0],
                   **evaluate.race_metrics(race["FinishPosition"], race["PredictedPosition"])}
            probs = probabilities.race_metrics([scored], points_top=POINTS_TOP).iloc[0]
            rows.append({**row, **probs[["WinnerLogLoss", "PodiumBrier", "PointsBrier"]].to_dict()})
        out[mode] = pd.DataFrame(rows)
    return out


def summarize(results: dict[str, pd.DataFrame], base: str = "grid") -> tuple[pd.DataFrame, pd.DataFrame]:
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
    # Own folder, so the race scorer's round_*/*_R*.csv glob never picks sprints up.
    return config.prediction_path(season, rnd, "").parent / "sprint" / f"{season}_R{rnd:02d}_sprint.csv"


def sprint_start_utc(season: int, rnd: int) -> str:
    try:
        import fastf1
        event = fastf1.get_event(season, rnd)
        slot = next(i for i in range(1, 6) if event[f"Session{i}"] == "Sprint")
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
        predict.refresh_speeds(season, rnd)
    entries, laps, conditions = build.load_processed()
    feats = build_features(entries, laps, conditions)
    sprints = sprint_rows(feats)
    race = sprints[(sprints["Season"] == season) & (sprints["RoundNumber"] == rnd)]
    if race.empty or race["QPosition"].isna().all():
        raise SystemExit(f"No sprint qualifying for {season} round {rnd} (not a sprint weekend, or SQ not run yet).")
    already_run = bool(race["FinishPosition"].notna().any())
    if already_run and not backfill:
        raise SystemExit(f"The {season} round {rnd} sprint has already been run. Pass --backfill to save one anyway.")
    path = prediction_path(season, rnd)
    predict.guard_saved_prediction(path, already_run)
    grid_source = "official"
    if not race["SprintGrid"].notna().all():
        slots, grid_source = official_grid(race, season, rnd)
        if slots is not None:
            race = with_grid(race, slots)
            sprints = pd.concat([sprints[sprints.index.difference(race.index)], race]).sort_index()

    idx = int(race["RaceIdx"].iloc[0])
    prior = [i for i in sprint_indices(sprints, sorted(sprints["Season"].unique())) if i < idx]
    prior_races = list(walk_forward(feats, sprints, prior[-probabilities.CALIBRATION_WINDOW:], "race"))
    pred = with_probabilities(predict_sprint(feats, sprints, idx, "race"), prior_races,
                              sprints[sprints["RaceIdx"] < idx], n_sims=20_000)
    out = pred[OUTPUT_COLS].round(1)

    path.parent.mkdir(parents=True, exist_ok=True)
    missing = int(race["QPosition"].isna().sum())
    out.assign(
        DriverId=pred["DriverId"],
        EventName=race["EventName"].iloc[0],
        Session="Sprint",
        PreRace=not already_run,
        PredictedAtUTC=pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M:%S"),
        RaceStartUTC=sprint_start_utc(season, rnd),
        GridOverrides="",
        GridSource=grid_source,
        Temperature=pred["Temperature"].iloc[0],
        CalibrationRaces=int(pred["CalibrationSprints"].iloc[0]),
        Warnings=f"{missing} driver(s) without a sprint quali time" if missing else "",
    ).to_csv(path, index=False)
    print(f"\n{race['EventName'].iloc[0]} {season} sprint: predicted order "
          f"(temperature {pred['Temperature'].iloc[0]:.2f}, calibrated on {len(prior_races)} sprints)")
    print(out.to_string(index=False))
    print(f"\nSaved {path}")
    return out
