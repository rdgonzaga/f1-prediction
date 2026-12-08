"""Score saved pre-race predictions against actual results."""
from __future__ import annotations

import numpy as np
import pandas as pd

from f1pred import build, config, evaluate, fetch, market

NON_FINISH_LABELS = {"R": "DNF", "D": "DSQ", "W": "DNS"}


def load_predictions(season: int | None = None) -> list[tuple[int, int, pd.DataFrame]]:
    out = []
    for path in sorted(config.PREDICTIONS_DIR.glob("*/round_*/*_R*.csv")):
        season_str, rnd_str = path.stem.split("_R")
        if season is None or int(season_str) == season:
            out.append((int(season_str), int(rnd_str), pd.read_csv(path)))
    return out


def has_full_result(actual: pd.DataFrame) -> bool:
    return not actual.empty and not actual["Classified"].astype("string").fillna("").eq("").all()


def race_result(actual: pd.DataFrame) -> pd.Series | None:
    """Finish label per driver ("1".."22", or "DNF"), or None until the full result is in."""
    if not has_full_result(actual):
        return None
    classified = actual["Classified"].astype("string").fillna("")
    labels = classified.where(classified.str.isdigit(), classified.map(NON_FINISH_LABELS).fillna("DNF"))
    return pd.Series(labels.to_numpy(), index=actual["Abbreviation"].to_numpy())


def merge_actual(pred: pd.DataFrame, actual: pd.DataFrame) -> pd.DataFrame | None:
    """Prediction rows joined to the result, or None while the result is missing or partial."""
    if not has_full_result(actual):
        return None
    merged = pred.merge(actual[["Abbreviation", "FinishPosition", "Classified"]], on="Abbreviation", how="inner")
    merged = merged[merged["FinishPosition"].notna() & merged["Classified"].astype("string").ne("W")]
    return None if merged.empty else merged


def winner_log_loss(win_pct: float) -> float:
    return float(-np.log(max(win_pct / 100, 1e-4)))


def score_race(pred: pd.DataFrame, actual: pd.DataFrame, market: pd.DataFrame | None = None) -> dict[str, float] | None:
    merged = merge_actual(pred, actual)
    if merged is None:
        return None
    actual_rank = merged["FinishPosition"].rank(method="first")
    row = evaluate.race_metrics(merged["FinishPosition"], merged["PredictedPosition"])
    row |= {f"Grid{k}": v for k, v in evaluate.race_metrics(merged["FinishPosition"], merged["Grid"]).items()}
    if "WinPct" in merged:
        winner = merged.loc[actual_rank.idxmin()]
        row["WinnerWinPct"] = float(winner["WinPct"])
        row["WinnerLogLoss"] = winner_log_loss(winner["WinPct"])
        row["PodiumBrier"] = float(((merged["PodiumPct"] / 100 - (actual_rank <= 3)) ** 2).mean())
        odds = market.set_index("Abbreviation")["MarketWinPct"] if market is not None else {}
        if winner["Abbreviation"] in odds:
            row["MarketWinnerWinPct"] = float(odds[winner["Abbreviation"]])
            row["MarketWinnerLogLoss"] = winner_log_loss(odds[winner["Abbreviation"]])
    return row


def is_pre_race(pred: pd.DataFrame) -> bool:
    return "PreRace" in pred and bool(pred["PreRace"].all())


def run(season: int | None = None, refresh: bool = False, include_backfilled: bool = False,
        rounds: list[int] | None = None) -> pd.DataFrame:
    predictions = load_predictions(season)
    if not predictions:
        raise SystemExit(f"No saved predictions in {config.PREDICTIONS_DIR}")
    if refresh:
        for s in sorted({s for s, _, _ in predictions}):
            todo = rounds or sorted({r for s2, r, _ in predictions if s2 == s})
            fetch.run([s], rounds=todo)
            missing = [r for r in todo if market.load_market(s, r) is None]
            if missing:
                try:
                    market.run(s, missing)
                except Exception as exc:
                    print(f"Polymarket odds not saved: {type(exc).__name__}: {exc}")
        build.run()

    entries = build.load_processed()[0]
    rows, skipped = [], []
    for s, rnd, pred in predictions:
        label = f"{s} R{rnd:02d}"
        if not include_backfilled and not is_pre_race(pred):
            skipped.append(f"{label}: made after the race (use --include-backfilled)")
            continue
        actual = entries[(entries["Season"] == s) & (entries["RoundNumber"] == rnd)]
        row = score_race(pred, actual, market.load_market(s, rnd))
        if row is None:
            skipped.append(f"{label}: no full race result yet")
            continue
        rows.append({"Season": s, "RoundNumber": rnd, "EventName": actual["EventName"].iloc[0], **row})

    for line in skipped:
        print(f"Skipped {line}")
    if not rows:
        print("Nothing to score yet.")
        return pd.DataFrame()

    card = pd.DataFrame(rows)
    if not include_backfilled:
        card.to_csv(config.PREDICTIONS_DIR / "scorecard.csv", index=False)
    print(card.round(3).to_string(index=False))
    print(f"\n{len(card)} race(s) scored")
    print(evaluate.summarize(card).to_string())
    if "WinnerWinPct" in card:
        print(f"\nAvg win chance given to the actual winner: {card['WinnerWinPct'].mean():.1f}%")
        print(f"Podium Brier: {card['PodiumBrier'].mean():.3f}")
    if "MarketWinnerLogLoss" in card:
        both = card.dropna(subset=["MarketWinnerLogLoss"])
        print(f"Winner log loss on the {len(both)} race(s) with market odds: "
              f"model {both['WinnerLogLoss'].mean():.3f}, Polymarket {both['MarketWinnerLogLoss'].mean():.3f}")
    return card
