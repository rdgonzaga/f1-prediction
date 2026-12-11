"""Plain data for the site pages, built from saved predictions and race results."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd

from f1pred import config, grid, market, report, score
from f1pred.web import tracks
from f1pred import season as season_scores

MANILA_OFFSET = pd.Timedelta(hours=8)
PODIUM = {"1", "2", "3"}
FINISH_LABELS = {"DNF": "Retired", "DSQ": "Disqualified", "DNS": "Did not start"}
NON_FINISH_WORDS = {"DNF": "retired", "DSQ": "was disqualified", "DNS": "did not start"}


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _num(value) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def chance(pct: float) -> str:
    return "under 1%" if pct < 0.5 else f"{pct:.0f}%"


def _text(value) -> str:
    return "" if value is None or pd.isna(value) else str(value)


@dataclass
class Row:
    pos: int
    code: str
    driver_id: str
    team: str
    color: str
    grid: float | None
    win: float
    podium: float
    points: float | None
    dnf: float | None
    finish: str | None = None
    first_name: str = ""
    last_name: str = ""

    @property
    def surname(self) -> str:
        return self.last_name or display_name(self.driver_id).split()[-1]

    @property
    def start_phrase(self) -> str:
        if self.grid is None:
            return ""
        return " from the pit lane" if self.grid == 0 else f" from {ordinal(int(self.grid))} on the grid"

    @property
    def grid_label(self) -> str:
        if self.grid is None:
            return "—"
        return "PIT" if self.grid == 0 else str(int(self.grid))

    @property
    def move(self) -> int:
        """Places the prediction gains on the starting slot."""
        return int(self.grid) - self.pos if self.grid else 0

    @property
    def classified(self) -> bool:
        return self.finish is not None and self.finish.isdigit()

    @property
    def gain(self) -> int | None:
        """Places finished ahead of the predicted position."""
        return self.pos - int(self.finish) if self.classified else None

    @property
    def on_color(self) -> str:
        return report.on_color(self.color)

    @property
    def finish_text(self) -> str:
        if self.finish is None:
            return ""
        if self.classified:
            return f"Finished {ordinal(int(self.finish))}"
        return FINISH_LABELS.get(self.finish, self.finish)


@dataclass
class Verdict:
    favourite: Row
    podium_called: int
    surprise: Row | None

    @property
    def lines(self) -> list[str]:
        fav = self.favourite
        if fav.finish == "1":
            first = f"{fav.code} won as favourite at {fav.win:.0f}%"
        else:
            how = (f"finished {ordinal(int(fav.finish))}" if fav.classified
                   else NON_FINISH_WORDS.get(fav.finish, "was not classified"))
            first = f"Favourite {fav.code} ({fav.win:.0f}%) {how}"
        lines = [first, f"{self.podium_called} of 3 podium spots called"]
        if self.surprise is not None:
            s = self.surprise
            lines.append(f"Biggest surprise: {s.code}, {ordinal(s.pos)} to {ordinal(int(s.finish))}")
        return lines


@dataclass
class Race:
    season: int
    rnd: int
    name: str
    live: bool
    rows: list[Row]
    verdict: Verdict | None = None
    winner: str | None = None
    winner_color: str | None = None
    market_winner: float | None = None
    made: str = ""
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    location: str = ""
    grid_note: str = ""
    race_utc: pd.Timestamp | None = None
    is_sprint: bool = False
    sprint: Race | None = None
    scores: dict[str, float] | None = None

    @property
    def points_cut(self) -> str:
        return "8" if self.is_sprint else "10"

    @property
    def countdown(self) -> str:
        """UTC start for the home countdown, only while the race is still to come."""
        if not self.pending or self.race_utc is None or self.race_utc <= pd.Timestamp.now("UTC").tz_localize(None):
            return ""
        return f"{self.race_utc:%Y-%m-%dT%H:%M:%S}Z"

    @property
    def start_text(self) -> str:
        if self.race_utc is None:
            return ""
        return f"{self.race_utc:%a %H:%M} UTC · {self.race_utc + MANILA_OFFSET:%H:%M} Manila"

    @property
    def track(self) -> str:
        return tracks.track_svg(self.location)

    @property
    def summary(self) -> str:
        fav = self.favourite
        if self.pending:
            if fav.grid:
                return f"{fav.surname} starts {ordinal(int(fav.grid))}. We make {fav.code} favourite at {fav.win:.0f}%."
            return f"{fav.surname} is our favourite at {fav.win:.0f}%."
        if self.pick_hit:
            return f"{fav.surname} won as our favourite."
        won = next((r for r in self.rows if r.code == self.winner), None)
        tail = f" {won.surname} won{won.start_phrase}." if won else ""
        return f"{fav.surname} was our favourite.{tail}"

    @property
    def surprise(self) -> Row | None:
        return None if self.verdict is None else self.verdict.surprise

    @property
    def market_pair(self) -> tuple[float, float] | None:
        """Polymarket's and our win chance on the winner."""
        ours = next((r.win for r in self.rows if r.code == self.winner), None)
        if self.market_winner is None or ours is None:
            return None
        return self.market_winner, ours

    @property
    def short_name(self) -> str:
        return self.name.removesuffix(" Grand Prix")

    @property
    def path(self) -> str:
        return f"{self.season}/round-{self.rnd:02d}/"

    @property
    def href(self) -> str:
        """Link that opens the sprint tab when this is a sprint shown under its Grand Prix."""
        return self.path + ("#sprint" if self.is_sprint else "")

    @property
    def pending(self) -> bool:
        return self.verdict is None

    @property
    def result_rows(self) -> list[Row]:
        """Finishing order, unclassified drivers last in predicted order."""
        return sorted(self.rows, key=lambda r: (0, int(r.finish)) if r.classified else (1, r.pos))

    @property
    def favourite(self) -> Row:
        return max(self.rows, key=lambda r: r.win)

    @property
    def podium(self) -> list[Row]:
        return self.rows[:3]

    @property
    def podium_digits(self) -> int:
        shown = [f"{r.win:.0f}" for r in self.podium]
        return 1 if len(set(shown)) < len(shown) else 0

    @property
    def pick_hit(self) -> bool:
        return self.winner is not None and self.winner == self.favourite.code

    @property
    def market_line(self) -> str:
        """Win chance the model and Polymarket gave the winner, once both are known."""
        model = next((r.win for r in self.rows if r.code == self.winner), None)
        if self.market_winner is None or model is None:
            return ""
        return f"Polymarket had {self.winner} at {chance(self.market_winner)}, the model {chance(model)}"

    @property
    def card_color(self) -> str:
        return self.winner_color or self.favourite.color


def _verdict(rows: list[Row], result: pd.Series) -> Verdict:
    on_podium = set(result[result.isin(PODIUM)].index)
    gainers = [r for r in rows if (r.gain or 0) > 0]
    surprise = max(gainers, key=lambda r: (r.gain, -int(r.finish)), default=None)
    return Verdict(max(rows, key=lambda r: r.win), sum(r.code in on_podium for r in rows[:3]), surprise)


def driver_ids(season_entries: pd.DataFrame) -> dict[str, str]:
    if "DriverId" not in season_entries:
        return {}
    known = season_entries.dropna(subset=["DriverId"])
    return dict(zip(known["Abbreviation"].astype(str), known["DriverId"].astype(str)))


def race(season: int, rnd: int, pred: pd.DataFrame, actual: pd.DataFrame,
         ids: dict[str, str] | None = None, odds: pd.DataFrame | None = None,
         names: dict[str, tuple[str, str]] | None = None, location: str = "") -> Race:
    ids, names = ids or {}, names or {}
    result = score.race_result(actual)
    rows = []
    for r in pred.sort_values("PredictedPosition").to_dict("records"):
        code, team = str(r["Abbreviation"]), _text(r.get("TeamName"))
        rows.append(Row(
            pos=int(r["PredictedPosition"]), code=code,
            driver_id=_text(r.get("DriverId")) or ids.get(code, f"{code.lower()}-{season}"),
            team=team, color=report.team_colors(team)[1], grid=_num(r.get("Grid")),
            win=float(r["WinPct"]), podium=float(r["PodiumPct"]),
            points=_num(r.get("PointsPct")), dnf=_num(r.get("DnfPct")),
            finish=None if result is None else result.get(code),
            first_name=names.get(code, ("", ""))[0], last_name=names.get(code, ("", ""))[1]))

    first = pred.iloc[0]
    name = (_text(first.get("EventName"))
            or (_text(actual["EventName"].iloc[0]) if not actual.empty else "") or f"Round {rnd}")
    out = Race(season, rnd, name, score.is_pre_race(pred), rows, location=location)

    if result is not None:
        out.verdict = _verdict(rows, result)
        firsts = result[result == "1"]
        if not firsts.empty:
            out.winner = str(firsts.index[0])
            teams = actual.set_index("Abbreviation")["TeamName"] if "TeamName" in actual else pd.Series(dtype=str)
            team = next((r.team for r in rows if r.code == out.winner), None) or _text(teams.get(out.winner))
            out.winner_color = report.team_colors(team)[1]
            if odds is not None:
                pct = odds.set_index("Abbreviation")["MarketWinPct"].get(out.winner)
                out.market_winner = _num(pct)

    stamp = pd.to_datetime(first.get("PredictedAtUTC"), errors="coerce")
    if not pd.isna(stamp):
        out.made = f"{stamp:%a %d %b %Y, %H:%M} UTC · {stamp + MANILA_OFFSET:%H:%M} Manila"
    source = _text(first.get("GridSource")).strip()
    if source in grid.LABELS:
        out.notes.append(grid.LABELS[source])
        out.grid_note = grid.LABELS[source].replace("Starting grid:", "Grid:")
    overrides = _text(first.get("GridOverrides")).strip()
    if overrides:
        out.notes.append(overrides)
        out.grid_note = f"{out.grid_note or 'Grid overrides'} ({overrides.removeprefix('Grid overrides:').strip()})"
    temperature = _num(first.get("Temperature"))
    if temperature is not None:
        races = _num(first.get("CalibrationRaces"))
        tail = f", calibrated on {int(races)} earlier races" if races is not None else ""
        out.notes.append(f"Probability spread {temperature:.2f}{tail}.")
    out.warnings = [w for w in _text(first.get("Warnings")).split("; ") if w.strip()]
    return out


SUMMARY_ROWS = [
    ("Spearman", "Order match", "{:.2f}"),
    ("WinnerHit", "Winner right", "{:.0%}"),
    ("PodiumHitRate", "Podium spots right", "{:.0%}"),
    ("MAE", "Places off, average", "{:.1f}"),
]


@dataclass
class NextRace:
    rnd: int
    name: str
    quali_utc: pd.Timestamp | None = None
    location: str = ""

    @property
    def track(self) -> str:
        return tracks.track_svg(self.location)

    @property
    def short_name(self) -> str:
        return self.name.removesuffix(" Grand Prix")

    @property
    def quali_text(self) -> str:
        if self.quali_utc is None:
            return ""
        return f"{self.quali_utc:%a %d %b, %H:%M} UTC · {self.quali_utc + MANILA_OFFSET:%H:%M} Manila"


SCHEDULE_MAX_AGE = pd.Timedelta(days=7)


def _fastf1_schedule(year: int) -> pd.DataFrame:
    import fastf1

    from f1pred import fetch
    fetch.enable_cache()
    return fastf1.get_event_schedule(year, include_testing=False)


def fetch_schedule(year: int, loader: Callable[[int], pd.DataFrame] = _fastf1_schedule) -> pd.DataFrame:
    """The season's rounds, from a copy on disk refreshed weekly, falling back to the copy when offline."""
    path = config.RAW_DIR / f"schedule_{year}.csv"
    if path.exists():
        age = pd.Timestamp.now() - pd.Timestamp.fromtimestamp(path.stat().st_mtime)
        if age < SCHEDULE_MAX_AGE:
            return pd.read_csv(path)
    try:
        events = loader(year)
        events = events[[c for c in ("RoundNumber", "EventName", "Location") if c in events]]
    except Exception:
        if path.exists():
            return pd.read_csv(path)
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    events.to_csv(path, index=False)
    return events


def next_race(year: int, last_round: int, schedule: Callable[[int], pd.DataFrame] = fetch_schedule) -> NextRace | None:
    """The first scheduled round after the last prediction, or None when the lookup fails."""
    try:
        events = schedule(year)
        upcoming = events[events["RoundNumber"] > last_round].sort_values("RoundNumber")
    except Exception:
        return None
    if upcoming.empty:
        return None
    first = upcoming.iloc[0]
    rnd = int(first["RoundNumber"])
    return NextRace(rnd, str(first["EventName"]), _quali_utc(year, rnd), _text(first.get("Location")))


def _quali_utc(year: int, rnd: int, col: str = "QualiUTC") -> pd.Timestamp | None:
    path = config.RAW_DIR / f"sessions_{year}.csv"
    if not path.exists():
        return None
    sessions = pd.read_csv(path)
    if col not in sessions:
        return None
    match = sessions.loc[sessions["RoundNumber"] == rnd, col]
    stamp = pd.to_datetime(match.iloc[0], errors="coerce") if not match.empty else pd.NaT
    return None if pd.isna(stamp) else stamp


def summary(races: pd.DataFrame) -> tuple[list[str], list[dict]]:
    groups = [("All races", races)]
    rows = []
    for metric, label, fmt in SUMMARY_ROWS:
        cells = []
        for _, g in groups:
            if g.empty:
                cells.append({"model": "—", "grid": "—", "better": False})
                continue
            model, grid = g[metric].mean(), g[f"Grid{metric}"].mean()
            better = model < grid if metric == "MAE" else model > grid
            cells.append({"model": fmt.format(model), "grid": fmt.format(grid), "better": bool(better)})
        rows.append({"label": label, "cells": cells})
    rows.append({"label": "Win chance given to the winner", "cells": [
        {"model": "—" if g.empty else f"{g['WinnerWinPct'].mean():.0f}%", "grid": "—", "better": False}
        for _, g in groups]})
    return [f"{name} ({len(g)})" for name, g in groups], rows


@dataclass
class MarketSummary:
    races: int
    model_more: int
    model_loss: float
    market_loss: float
    model_pct: float
    market_pct: float
    rows: list[dict]

    @property
    def model_better(self) -> bool:
        return self.model_loss < self.market_loss


def market_summary(races: pd.DataFrame) -> MarketSummary | None:
    """Model against Polymarket on the races that have saved odds."""
    if "MarketWinnerLogLoss" not in races:
        return None
    both = races.dropna(subset=["MarketWinnerLogLoss"])
    if both.empty:
        return None
    rows = [{"rnd": int(r["RoundNumber"]), "name": str(r["EventName"]).removesuffix(" Grand Prix"),
             "model": chance(r["WinnerWinPct"]), "market": chance(r["MarketWinnerWinPct"]),
             "better": bool(r["WinnerWinPct"] > r["MarketWinnerWinPct"])} for _, r in both.iterrows()]
    return MarketSummary(len(both), int((both["WinnerWinPct"] > both["MarketWinnerWinPct"]).sum()),
                         float(both["WinnerLogLoss"].mean()), float(both["MarketWinnerLogLoss"].mean()),
                         float(both["WinnerWinPct"].mean()), float(both["MarketWinnerWinPct"].mean()), rows)


@dataclass
class Scorecard:
    races: pd.DataFrame
    calibration: pd.DataFrame
    heads: list[str]
    rows: list[dict]
    beat: int
    market: MarketSummary | None = None


def scorecard(year: int) -> Scorecard | None:
    try:
        races, drivers_ = season_scores.season_data(year)
    except SystemExit:
        return None
    heads, rows = summary(races)
    return Scorecard(races, season_scores.podium_calibration(drivers_), heads, rows,
                     beat=int((races["Spearman"] > races["GridSpearman"]).sum()),
                     market=market_summary(races))


@dataclass
class Season:
    year: int
    races: list[Race]
    next_race: NextRace | None = None
    scorecard: Scorecard | None = None

    @property
    def newest_first(self) -> list[Race]:
        return self.races[::-1]

    @property
    def latest(self) -> Race:
        return self.races[-1]

    @property
    def scored(self) -> list[Race]:
        return [r for r in self.races if not r.pending and not r.is_sprint]

    @property
    def picks_right(self) -> int:
        return sum(r.pick_hit for r in self.scored)

    @property
    def path(self) -> str:
        return f"{self.year}/"

    @property
    def scorecard_path(self) -> str:
        return self.path

    @property
    def sprints(self) -> list[Race]:
        return [r.sprint or r for r in self.races if r.sprint is not None or r.is_sprint]

    @property
    def sprint_record(self) -> Record | None:
        """Sprint calls against the sprint grid; `live` counts those made before the sprint."""
        scored = [r for r in self.sprints if r.scores]
        if not scored:
            return None
        return record(pd.DataFrame([{"RoundNumber": r.rnd, "EventName": r.name, **r.scores} for r in scored]))

    @property
    def live_sprints(self) -> int:
        return sum(r.live for r in self.sprints if r.scores)

    @property
    def complete(self) -> bool:
        return self.next_race is None and self.scorecard is not None and bool(self.races) \
            and not any(r.pending for r in self.races)

    @property
    def review(self) -> Review | None:
        return review(self) if self.complete else None

    @property
    def highlights(self) -> Review | None:
        """Season totals and best and worst calls, mid-season too."""
        return review(self) if self.scorecard is not None else None


@dataclass
class Record:
    races: int
    since: str
    spearman: tuple[float, float]
    podium: tuple[float, float]
    winner: tuple[float, float]
    mae: tuple[float, float]


def record(races: pd.DataFrame) -> Record | None:
    """Model against the starting grid, averaged over the given races."""
    if races.empty:
        return None
    races = races.sort_values("RoundNumber")
    def pair(metric: str, scale: float = 1) -> tuple[float, float]:
        return float(races[metric].mean()) * scale, float(races[f"Grid{metric}"].mean()) * scale
    return Record(len(races), str(races.iloc[0]["EventName"]).removesuffix(" Grand Prix"),
                  pair("Spearman"), pair("PodiumHitRate", 100), pair("WinnerHit", 100), pair("MAE"))


@dataclass
class Call:
    race: Race
    winner: Row


@dataclass
class Review:
    year: int
    races: int
    picks: int
    full: Record
    market: MarketSummary | None
    best: list[Call]
    worst: list[Call]

    @property
    def path(self) -> str:
        return f"{self.year}/"

    @property
    def grid_picks(self) -> int:
        return round(self.full.winner[1] * self.full.races / 100)


def review(season_: Season) -> Review | None:
    card = season_.scorecard
    full = record(card.races)
    if full is None:
        return None
    calls = [Call(r, w) for r in season_.races for w in r.rows if w.finish == "1"]
    calls.sort(key=lambda c: c.winner.win, reverse=True)
    picks = season_.picks_right if season_.races else round(full.winner[0] * full.races / 100)
    return Review(season_.year, len(season_.races), picks, full, card.market,
                  calls[:3], calls[::-1][:3])


def driver_names(year: int) -> dict[str, tuple[str, str]]:
    """First and last name by code, from the season's qualifying results; later rounds win."""
    names: dict[str, tuple[str, str]] = {}
    for path in sorted((config.RAW_DIR / str(year)).glob("R*_Q_results.parquet")):
        df = pd.read_parquet(path, columns=["Abbreviation", "FirstName", "LastName"]).dropna()
        names.update({str(a): (str(f), str(l)) for a, f, l in df.itertuples(index=False)})
    return names


def display_name(driver_id: str) -> str:
    return driver_id.replace("_", " ").title()


@dataclass
class Entry:
    race: Race
    row: Row


@dataclass
class Driver:
    driver_id: str
    code: str
    team: str
    color: str
    entries: list[Entry] = field(default_factory=list)
    first_name: str = ""
    last_name: str = ""

    @property
    def name(self) -> str:
        if self.first_name and self.last_name:
            return f"{self.first_name} {self.last_name}"
        return display_name(self.driver_id)

    @property
    def path(self) -> str:
        return f"drivers/{self.driver_id}/"

    @property
    def wins(self) -> int:
        return sum(e.row.finish == "1" for e in self.entries)

    @property
    def podiums(self) -> int:
        return sum(e.row.finish in PODIUM for e in self.entries)

    def _favourite(self, e: Entry) -> bool:
        return e.race.favourite.driver_id == self.driver_id

    @property
    def favourite_races(self) -> int:
        return sum(self._favourite(e) for e in self.entries)

    @property
    def favourite_scored(self) -> int:
        return sum(self._favourite(e) and not e.race.pending for e in self.entries)

    @property
    def favourite_right(self) -> int:
        return sum(self._favourite(e) and e.race.winner == e.row.code for e in self.entries)

    @property
    def places_off(self) -> float | None:
        gaps = [abs(e.row.gain) for e in self.entries if e.row.classified]
        return sum(gaps) / len(gaps) if gaps else None

    @property
    def chart_entries(self) -> list[Entry]:
        latest = self.entries[-1].race.season
        return [e for e in self.entries if e.race.season == latest]


def drivers(seasons: list[Season]) -> list[Driver]:
    by_id: dict[str, Driver] = {}
    for season_ in sorted(seasons, key=lambda s: s.year):
        for race_ in season_.races:
            for row in race_.rows:
                d = by_id.setdefault(row.driver_id, Driver(row.driver_id, row.code, row.team, row.color))
                d.code, d.team, d.color = row.code, row.team, row.color
                if row.last_name:
                    d.first_name, d.last_name = row.first_name, row.last_name
                d.entries.append(Entry(race_, row))
    return sorted(by_id.values(), key=lambda d: (-d.wins, -d.podiums, d.name))


@dataclass
class Site:
    seasons: list[Season]
    drivers: list[Driver]

    @property
    def current(self) -> Season:
        return self.seasons[0]

    @property
    def offseason(self) -> bool:
        return self.current.complete and self.current.next_race is None

    @property
    def scorecard_season(self) -> Season | None:
        return next((s for s in self.seasons if s.scorecard), None)


def sprint_race(season: int, rnd: int, actual: pd.DataFrame, ids: dict[str, str],
                names: dict[str, tuple[str, str]], location: str) -> Race | None:
    from f1pred import sprint
    path = sprint.prediction_path(season, rnd)
    if not path.exists():
        return None
    if "SprintClassified" in actual:
        actual = actual.assign(Classified=actual["SprintClassified"], FinishPosition=actual["SprintPosition"])
    else:
        actual = actual.iloc[0:0]
    pred = pd.read_csv(path)
    out = race(season, rnd, pred, actual, ids, None, names, location)
    out.is_sprint = True
    out.scores = score.score_race(pred, actual)
    out.notes = [n.replace("earlier races", "earlier sprints") for n in out.notes]
    return out


def load(predictions: list[tuple[int, int, pd.DataFrame]], entries: pd.DataFrame,
         schedule: Callable[[int], pd.DataFrame] = fetch_schedule) -> Site:
    seasons = []
    sprint_rounds = {(int(p.parts[-4]), int(p.parts[-3].removeprefix("round_")))
                     for p in config.PREDICTIONS_DIR.glob("*/round_*/sprint/*_sprint.csv")}
    by_round = {(s, rnd): pred for s, rnd, pred in predictions}
    for year in sorted({s for s, _, _ in predictions} | {s for s, _ in sprint_rounds}, reverse=True):
        season_entries = entries[entries["Season"] == year]
        ids, names = driver_ids(season_entries), driver_names(year)
        races = []
        for rnd in sorted({r for s, r in by_round if s == year} | {r for s, r in sprint_rounds if s == year}):
            actual = season_entries[season_entries["RoundNumber"] == rnd]
            location = _text(actual["Location"].iloc[0]) if "Location" in actual and not actual.empty else ""
            sprint = sprint_race(year, rnd, actual, ids, names, location)
            pred = by_round.get((year, rnd))
            if pred is None:
                # Between sprint qualifying and qualifying the sprint is the only call for the round.
                sprint.race_utc = _quali_utc(year, rnd, "SprintUTC")
                races.append(sprint)
                continue
            races.append(race(year, rnd, pred, actual, ids, market.load_market(year, rnd), names, location))
            races[-1].race_utc = _quali_utc(year, rnd, "RaceUTC")
            races[-1].sprint = sprint
        seasons.append(Season(year, races, scorecard=scorecard(year)))
    seasons[0].next_race = next_race(seasons[0].year, seasons[0].latest.rnd, schedule)
    return Site(seasons, drivers(seasons))
