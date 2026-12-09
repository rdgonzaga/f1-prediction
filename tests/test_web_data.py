import pandas as pd
import pytest

from f1pred import report, score
from f1pred.web import data
from test_score import actual_frame, pred_frame


def make_race(pred=None, actual=None, **kw):
    return data.race(2026, 1, pred if pred is not None else pred_frame(pre_race=True),
                     actual if actual is not None else actual_frame(), **kw)


def test_ordinal():
    assert [data.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd"]


def test_verdict_when_the_favourite_wins():
    race = make_race()
    assert race.winner == "A" and race.pick_hit
    assert race.verdict.lines == ["A won as favourite at 50%", "2 of 3 podium spots called",
                                  "Biggest surprise: D, 4th to 3rd"]


def test_verdict_when_the_favourite_retires():
    race = make_race(actual=actual_frame().assign(Classified=["R", "1", "2", "3"]))
    assert not race.pick_hit
    assert race.verdict.lines == ["Favourite A (50%) retired", "2 of 3 podium spots called",
                                  "Biggest surprise: B, 2nd to 1st"]


def test_verdict_when_the_favourite_is_beaten():
    race = make_race(actual=actual_frame().assign(Classified=["3", "1", "2", "R"]))
    assert race.verdict.lines[0] == "Favourite A (50%) finished 3rd"
    assert race.verdict.lines[1] == "3 of 3 podium spots called"


def test_exact_order_has_no_surprise():
    race = make_race(actual=actual_frame().assign(Classified=["1", "2", "3", "4"]))
    assert race.verdict.surprise is None
    assert len(race.verdict.lines) == 2


def test_pending_race_has_no_verdict_or_winner():
    race = make_race(actual=actual_frame().assign(Classified=""))
    assert race.pending and race.verdict is None and race.winner is None
    assert all(r.finish is None for r in race.rows)
    assert race.card_color == race.favourite.color


def test_old_csv_without_optional_columns_falls_back():
    race = make_race(ids={"A": "alpha"})
    a = race.rows[0]
    assert race.name == "Test Grand Prix"
    assert a.driver_id == "alpha" and race.rows[1].driver_id == "b-2026"
    assert a.team == "" and a.color == report.team_colors("")[1]
    assert a.points is None and a.dnf is None
    assert race.made == "" and race.notes == [] and race.warnings == []
    assert data.race(2026, 7, pred_frame(), actual_frame().iloc[0:0]).name == "Round 7"


def test_winner_missing_from_the_prediction_still_counts():
    race = make_race(actual=actual_frame().assign(Abbreviation=["Z", "B", "C", "D"], TeamName="Ferrari"))
    assert race.winner == "Z" and not race.pick_hit
    assert race.card_color == report.team_colors("Ferrari")[1]
    assert race.rows[0].finish is None


def test_grid_labels_and_moves():
    rows = make_race(pred=pred_frame().assign(Grid=[0.0, 1.0, None, 4.0])).rows
    assert [r.grid_label for r in rows] == ["PIT", "1", "—", "4"]
    assert [r.move for r in rows] == [0, -1, 0, 0]


def test_notes_and_stamp_come_from_the_csv():
    pred = pred_frame(pre_race=True).assign(
        EventName="Azerbaijan Grand Prix", PredictedAtUTC="2026-09-25 16:16:37",
        GridOverrides="Grid overrides: ALO +30", GridSource="manual", Temperature=0.42, CalibrationRaces=12,
        Warnings="no weather; no track status")
    race = make_race(pred=pred)
    assert race.live and race.short_name == "Azerbaijan" and race.path == "2026/round-01/"
    assert race.made == "Fri 25 Sep 2026, 16:16 UTC · 00:16 Manila"
    assert race.notes == ["Starting grid: quali order with manual overrides", "Grid overrides: ALO +30",
                          "Probability spread 0.42, calibrated on 12 earlier races."]
    assert race.warnings == ["no weather", "no track status"]
    assert race.grid_note == "Grid: quali order with manual overrides (ALO +30)"


IDS = ["alpha", "bravo", "charlie", "delta"]


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(score.config, "PREDICTIONS_DIR", tmp_path)
    for rnd, pre_race in [(1, False), (2, True), (3, True)]:
        path = score.config.prediction_path(2026, rnd, ".csv")
        path.parent.mkdir(parents=True)
        pred = pred_frame(pre_race=pre_race).assign(TeamName="Ferrari")
        if rnd == 3:
            pred = pred.assign(TeamName=["McLaren", "Ferrari", "Ferrari", "Ferrari"])
        if rnd > 1:
            pred = pred.assign(DriverId=IDS)
        pred.to_csv(path, index=False)
    entries = pd.concat([actual_frame(rnd=1), actual_frame(rnd=2), actual_frame(rnd=3).assign(Classified="")],
                        ignore_index=True).assign(DriverId=IDS * 3)
    monkeypatch.setattr(score.build, "load_processed", lambda: (entries, None, None))
    return entries


def no_schedule(year):
    return pd.DataFrame()


def test_next_race_uses_the_schedule_and_survives_failures():
    schedule = pd.DataFrame({"RoundNumber": [17, 18, 19], "EventName": [
        "Singapore Grand Prix", "United States Grand Prix", "Mexico City Grand Prix"]})
    nxt = data.next_race(2026, 17, lambda year: schedule)
    assert (nxt.rnd, nxt.name, nxt.short_name) == (18, "United States Grand Prix", "United States")
    assert data.next_race(2026, 19, lambda year: schedule) is None

    def offline(year):
        raise ConnectionError("offline")
    assert data.next_race(2026, 17, offline) is None
    assert data.next_race(2026, 17, no_schedule) is None


def test_summary_marks_where_the_model_beats_the_grid():
    races = pd.DataFrame({
        "Live": [True, False], "Spearman": [.8, .6], "GridSpearman": [.5, .7],
        "WinnerHit": [1.0, 0.0], "GridWinnerHit": [0.0, 0.0],
        "PodiumHitRate": [1.0, 2 / 3], "GridPodiumHitRate": [2 / 3, 2 / 3],
        "MAE": [1.0, 2.0], "GridMAE": [1.5, 1.5], "WinnerWinPct": [50.0, 30.0]})
    heads, rows = data.summary(races)
    assert heads == ["All races (2)"]
    assert rows[0]["label"] == "Order match"
    assert rows[0]["cells"][0] == {"model": "0.70", "grid": "0.60", "better": True}
    assert rows[3]["cells"][0]["better"] is False
    assert rows[-1]["cells"] == [{"model": "40%", "grid": "—", "better": False}]


def test_load_groups_races_and_counts_picks(saved):
    site = data.load(score.load_predictions(), saved,
                     lambda year: pd.DataFrame({"RoundNumber": [4], "EventName": ["Next Grand Prix"]}))
    season = site.current
    assert season.year == 2026 and [r.rnd for r in season.races] == [1, 2, 3]
    assert [r.rnd for r in season.newest_first] == [3, 2, 1]
    assert [r.live for r in season.races] == [False, True, True]
    assert season.latest.rnd == 3 and season.latest.pending
    assert len(season.scored) == 2 and season.picks_right == 2
    assert season.next_race.rnd == 4
    assert season.scorecard.beat == 2
    assert site.scorecard_season is season and season.scorecard_path == "2026/"
    assert season.races[0].rows[0].driver_id == "alpha"
    assert data.scorecard(2030) is None


def test_display_name():
    assert data.display_name("max_verstappen") == "Max Verstappen"
    assert data.display_name("antonelli") == "Antonelli"


def test_driver_stats_follow_the_results(saved):
    site = data.load(score.load_predictions(), saved, no_schedule)
    drivers = {d.driver_id: d for d in site.drivers}
    assert sorted(drivers) == IDS
    a, c, d = drivers["alpha"], drivers["charlie"], drivers["delta"]
    assert (a.wins, a.podiums, a.favourite_races, a.favourite_scored, a.favourite_right) == (2, 2, 3, 2, 2)
    assert a.places_off == 0.0
    assert a.team == "McLaren" and a.entries[0].row.team == "Ferrari"
    assert a.name == "Alpha" and a.path == "drivers/alpha/"
    assert [e.race.rnd for e in a.chart_entries] == [1, 2, 3]
    assert c.places_off is None and c.podiums == 0
    assert d.podiums == 2 and d.places_off == 1.0


def test_finish_text_reads_as_a_sentence():
    rows = make_race(actual=actual_frame().assign(Classified=["R", "1", "D", "W"])).rows
    assert [r.finish_text for r in rows] == ["Retired", "Finished 1st", "Disqualified", "Did not start"]
    assert make_race(actual=actual_frame().assign(Classified="")).rows[0].finish_text == ""


def schedule_loader(calls):
    def load(year):
        calls.append(year)
        return pd.DataFrame({"RoundNumber": [18], "EventName": ["United States Grand Prix"], "Other": [1]})
    return load


def test_schedule_is_cached_on_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(data.config, "RAW_DIR", tmp_path)
    calls = []
    for _ in range(2):
        events = data.fetch_schedule(2026, schedule_loader(calls))
        assert list(events["RoundNumber"]) == [18] and list(events["EventName"]) == ["United States Grand Prix"]
    assert calls == [2026]


def test_stale_schedule_is_used_when_the_lookup_fails(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(data.config, "RAW_DIR", tmp_path)
    data.fetch_schedule(2026, schedule_loader([]))
    path = next(tmp_path.glob("*2026*"))
    os.utime(path, (0, 0))

    def offline(year):
        raise ConnectionError("offline")
    assert list(data.fetch_schedule(2026, offline)["RoundNumber"]) == [18]
    calls = []
    data.fetch_schedule(2026, schedule_loader(calls))
    assert calls == [2026]


def test_market_line_compares_the_winners_chances():
    odds = pd.DataFrame({"Abbreviation": ["A", "B"], "MarketWinPct": [62.4, 0.2]})
    assert make_race(odds=odds).market_line == "Polymarket had A at 62%, the model 50%"
    assert make_race().market_line == ""
    assert make_race(actual=actual_frame().assign(Classified="")).market_line == ""
    assert data.chance(0.2) == "under 1%"


def test_market_summary_only_counts_races_with_odds():
    races = pd.DataFrame({
        "RoundNumber": [1, 2, 3], "EventName": ["A Grand Prix", "B Grand Prix", "C Grand Prix"],
        "WinnerWinPct": [50.0, 10.0, 40.0], "WinnerLogLoss": [0.69, 2.3, 0.92],
        "MarketWinnerWinPct": [40.0, 30.0, None], "MarketWinnerLogLoss": [0.92, 1.2, None]})
    m = data.market_summary(races)
    assert (m.races, m.model_more) == (2, 1)
    assert m.model_loss == pytest.approx(1.495) and not m.model_better
    assert [r["name"] for r in m.rows] == ["A", "B"] and m.rows[0]["better"]
    assert data.market_summary(races.drop(columns=["MarketWinnerWinPct", "MarketWinnerLogLoss"])) is None


def test_podium_gets_a_decimal_only_when_win_chances_round_level():
    assert make_race().podium_digits == 0
    close = pred_frame(pre_race=True).assign(WinPct=[30.4, 29.8, 9.2, 5.0])
    assert make_race(pred=close).podium_digits == 1


NAMES = {"A": ("Ann", "Alpha"), "B": ("Bo", "Bravo"), "C": ("Cy", "Charlie"), "D": ("Di", "Delta")}


def test_summary_when_favourite_beaten():
    actual = actual_frame().assign(Classified=["3", "1", "2", "R"])
    assert make_race(actual=actual, names=NAMES).summary == "Alpha was our favourite. Bravo won from 1st on the grid."


def test_summary_when_favourite_wins():
    assert make_race(names=NAMES).summary == "Alpha won as our favourite."


def test_summary_pending():
    assert make_race(actual=actual_frame().assign(Classified=""), names=NAMES).summary == \
        "Alpha starts 2nd. We make A favourite at 50%."
    no_grid = make_race(pred=pred_frame(pre_race=True).drop(columns="Grid"), actual=actual_frame().assign(Classified=""),
                        names=NAMES)
    assert no_grid.summary == "Alpha is our favourite at 50%."


def test_load_reads_race_start_times(saved, tmp_path, monkeypatch):
    monkeypatch.setattr(data.config, "RAW_DIR", tmp_path)
    pd.DataFrame({"RoundNumber": [3], "EventName": ["X"], "QualiUTC": ["2026-03-21 06:00:00"],
                  "RaceUTC": ["2026-03-22 05:00:00"]}).to_csv(tmp_path / "sessions_2026.csv", index=False)
    site = data.load(score.load_predictions(), saved, no_schedule)
    assert site.current.latest.race_utc == pd.Timestamp("2026-03-22 05:00:00")
    assert site.current.races[0].race_utc is None


def test_summary_when_winner_was_not_predicted():
    race = make_race(actual=actual_frame().assign(Abbreviation=["Z", "B", "C", "D"]), names=NAMES)
    assert race.summary == "Alpha was our favourite."


def test_rows_carry_names_and_surnames():
    rows = make_race(names=NAMES, ids={"B": "bo_bravo_jr"}).rows
    assert (rows[0].first_name, rows[0].last_name, rows[0].surname) == ("Ann", "Alpha", "Alpha")
    assert make_race(ids={"B": "max_verstappen"}).rows[1].surname == "Verstappen"


def test_surprise_is_none_while_pending():
    assert make_race(actual=actual_frame().assign(Classified="")).surprise is None
    assert make_race().surprise.code == "D"


def test_market_pair_on_the_winner():
    odds = pd.DataFrame({"Abbreviation": ["A", "B"], "MarketWinPct": [62.4, 0.2]})
    assert make_race(odds=odds).market_pair == (62.4, 50.0)
    assert make_race().market_pair is None


def write_q(tmp_path, rnd, first):
    path = tmp_path / "2026" / f"R{rnd:02d}_Q_results.parquet"
    path.parent.mkdir(exist_ok=True)
    pd.DataFrame({"Abbreviation": ["A", "B"], "FirstName": [first, "Bo"],
                  "LastName": ["Alpha", "Bravo"]}).to_parquet(path)


def test_driver_names_prefers_latest_round(tmp_path, monkeypatch):
    monkeypatch.setattr(data.config, "RAW_DIR", tmp_path)
    assert data.driver_names(2026) == {}
    write_q(tmp_path, 1, "Old")
    write_q(tmp_path, 12, "New")
    assert data.driver_names(2026) == {"A": ("New", "Alpha"), "B": ("Bo", "Bravo")}


def test_driver_name_uses_first_and_last_name(saved, tmp_path, monkeypatch):
    monkeypatch.setattr(data.config, "RAW_DIR", tmp_path)
    write_q(tmp_path, 1, "Ann")
    site = data.load(score.load_predictions(), saved, no_schedule)
    drivers = {d.driver_id: d for d in site.drivers}
    assert drivers["alpha"].name == "Ann Alpha" and drivers["charlie"].name == "Charlie"


def test_driver_name_falls_back_to_id():
    d = data.Driver("max_verstappen", "VER", "Red Bull", "#000")
    assert d.name == "Max Verstappen"


def test_next_race_reads_sessions_csv(tmp_path, monkeypatch):
    monkeypatch.setattr(data.config, "RAW_DIR", tmp_path)
    pd.DataFrame({"RoundNumber": [1, 2], "EventName": ["One Grand Prix", "Abu Dhabi Grand Prix"],
                  "QualiUTC": ["2026-03-07 05:00:00", "2026-12-05 14:00:00"]}).to_csv(
        tmp_path / "sessions_2026.csv", index=False)
    schedule = pd.DataFrame({"RoundNumber": [2], "EventName": ["Abu Dhabi Grand Prix"], "Location": ["Yas Marina"]})
    nxt = data.next_race(2026, 1, lambda year: schedule)
    assert nxt.rnd == 2 and nxt.quali_utc == pd.Timestamp("2026-12-05 14:00:00")
    assert nxt.location == "Yas Marina" and nxt.track.startswith("<svg")
    assert nxt.quali_text == "Sat 05 Dec, 14:00 UTC · 22:00 Manila"
    assert data.next_race(2026, 2, lambda year: schedule) is None


def test_next_race_without_sessions_has_no_time(tmp_path, monkeypatch):
    monkeypatch.setattr(data.config, "RAW_DIR", tmp_path)
    nxt = data.next_race(2026, 0, lambda year: pd.DataFrame({"RoundNumber": [1], "EventName": ["X Grand Prix"]}))
    assert nxt.quali_utc is None and nxt.track == ""


def test_offseason_when_complete_and_nothing_next(saved):
    site = data.load(score.load_predictions(), saved, no_schedule)
    assert not site.offseason
    for r in site.current.races:
        r.verdict = r.verdict or data.Verdict(r.rows[0], 0, None)
    assert site.current.complete and site.offseason


def test_season_page_paths():
    season = data.Season(2026, [])
    assert season.path == "2026/" and season.scorecard_path == "2026/"


def test_race_carries_track_for_known_location():
    assert make_race(location="yas marina").track.startswith("<svg")
    assert make_race(location="Yas Marina").location == "Yas Marina"
    assert make_race(location="nowhere").track == ""


def test_drivers_sort_by_wins_then_name(saved):
    site = data.load(score.load_predictions(), saved, no_schedule)
    assert [d.driver_id for d in site.drivers] == ["alpha", "bravo", "delta", "charlie"]
    assert site.drivers[0].wins == 2


def save_sprint(rnd, pre_race):
    from f1pred import sprint
    path = sprint.prediction_path(2026, rnd)
    path.parent.mkdir(parents=True, exist_ok=True)
    pred_frame(pre_race=pre_race).assign(DriverId=IDS, TeamName="Ferrari").to_csv(path, index=False)


def test_sprint_sits_under_its_grand_prix_and_is_scored(saved):
    save_sprint(2, False)
    sprint_result = saved["RoundNumber"].eq(2)
    saved.loc[sprint_result, "SprintClassified"] = saved.loc[sprint_result, "Classified"]
    saved.loc[sprint_result, "SprintPosition"] = saved.loc[sprint_result, "FinishPosition"]
    season = data.load(score.load_predictions(), saved, no_schedule).current
    gp = season.races[1]
    assert gp.sprint.is_sprint and not gp.is_sprint
    assert gp.sprint.href == "2026/round-02/#sprint" and gp.sprint.path == "2026/round-02/"
    assert season.sprints == [gp.sprint] and season.sprint_record.races == 1
    assert season.live_sprints == 0 and len(season.scored) == 2


def test_sprint_called_before_the_grand_prix_gets_its_own_round(saved):
    save_sprint(4, True)
    season = data.load(score.load_predictions(), saved, no_schedule).current
    latest = season.latest
    assert latest.rnd == 4 and latest.is_sprint and latest.pending and latest.sprint is None
    assert season.sprints == [latest] and season.sprint_record is None
    assert len(season.scored) == 2
