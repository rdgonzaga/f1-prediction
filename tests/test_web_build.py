import json
import re

import pandas as pd
import pytest

from f1pred import score
from f1pred.web import build as web
from test_score import actual_frame, pred_frame

IDS = ["alpha", "bravo", "charlie", "delta"]


@pytest.fixture
def built(tmp_path, monkeypatch):
    monkeypatch.setattr(score.config, "PREDICTIONS_DIR", tmp_path / "predictions")
    for rnd, pre_race in [(1, False), (2, True), (3, True)]:
        path = score.config.prediction_path(2026, rnd, ".csv")
        path.parent.mkdir(parents=True)
        pred_frame(pre_race=pre_race).assign(
            EventName=f"Race {rnd} & Co Grand Prix", TeamName="Ferrari", PointsPct=50.0, DnfPct=10.0,
            DriverId=IDS, GridSource="official" if rnd == 2 else "").to_csv(path, index=False)
    entries = pd.concat([actual_frame(rnd=1), actual_frame(rnd=2), actual_frame(rnd=3).assign(Classified="")],
                        ignore_index=True).assign(DriverId=IDS * 3)
    monkeypatch.setattr(score.build, "load_processed", lambda: (entries, None, None))
    out = tmp_path / "site"
    (out / "2026").mkdir(parents=True)
    (out / "2026" / "round-01.html").write_text("old", encoding="utf-8")
    return web.build_site(out, schedule=lambda year: pd.DataFrame(
        {"RoundNumber": [4], "EventName": ["Next Grand Prix"]}))


def read(root, rel):
    return (root / rel / "index.html").read_text(encoding="utf-8")


def test_every_page_is_written_and_old_pages_are_gone(built):
    pages = sorted(p.relative_to(built).as_posix() for p in built.rglob("*.html"))
    assert pages == [
        "2026/index.html", "2026/review/index.html", "2026/round-01/index.html", "2026/round-02/index.html",
        "2026/round-03/index.html", "2026/scorecard/index.html", "drivers/alpha/index.html", "drivers/bravo/index.html",
        "drivers/charlie/index.html", "drivers/delta/index.html", "drivers/index.html",
        "how-it-works/index.html", "index.html", "races/index.html"]
    assert (built / "static" / "site.css").exists() and (built / "static" / "site.js").exists()


def test_every_internal_link_resolves(built):
    for page in built.rglob("*.html"):
        for ref in re.findall(r'(?:href|src)="([^"]*)"', page.read_text(encoding="utf-8")):
            if ref.startswith(("http", "#")):
                continue
            ref = ref.split("#")[0]
            target = page.parent / ref
            if ref.endswith("/") or ref in ("", "."):
                target = target / "index.html"
            assert target.resolve().exists(), f"{page.relative_to(built)} -> {ref}"


def rows_of(page):
    body = page[page.index("<tbody>"):page.index("</tbody>")]
    return re.findall(r'drivers/(\w+)/', body)


def test_scored_race_has_one_merged_table(built):
    scored = read(built, "2026/round-02")
    assert 'role="tab"' not in scored and scored.count("<table") == 1
    for head in (">Our call<", ">+/−<", ">Win %<", ">DNF %<", ">Pos<"):
        assert head in scored, head
    assert rows_of(scored) == ["alpha", "bravo", "delta", "charlie"]
    assert scored.count('class="card"') == 3
    for gone in ("Probability spread", "Data check", "not</strong> been shown", "market-line"):
        assert gone not in scored
    assert "Grid: official (formula1.com)" in scored and "how-it-works/" in scored
    assert "Alpha won as our favourite." in scored


def test_pending_race_sorts_by_our_call(built):
    pending = read(built, "2026/round-03")
    assert ">Pos<" not in pending and ">+/−<" not in pending
    assert rows_of(pending) == ["alpha", "bravo", "charlie", "delta"]
    assert "We make A favourite at 50%" in pending and "Finished" not in pending


def test_race_without_outline_has_no_track(built):
    page = read(built, "2026/round-02")
    assert 'class="track"' not in page and "hero-art" not in page


def render_race(race):
    env = web.environment()
    return web.render_page(env, "race.html", "../../", race=race, share_race=race,
                           prev_race=None, next_race=None, active="races", site=None)


def test_polymarket_only_when_there_are_odds():
    from f1pred.web import data
    plain = data.race(2026, 1, pred_frame(pre_race=True), actual_frame(), location="yas marina")
    assert "Polymarket" not in render_race(plain)
    assert 'class="track"' in render_race(plain)
    odds = pd.DataFrame({"Abbreviation": ["A"], "MarketWinPct": [62.4]})
    page = render_race(data.race(2026, 1, pred_frame(pre_race=True), actual_frame(), odds=odds))
    hero = page[page.index('class="hero"'):page.index("</section>")]
    assert "Polymarket" in hero and "62%" in hero


def test_races_carry_no_live_label(built):
    for path in ("2026/round-01", "2026/round-02", "", "2026"):
        page = read(built, path)
        assert "Made after the race" not in page and ">LIVE<" not in page


def test_home_leads_with_the_latest_race_and_escapes_names(built):
    home = read(built, "")
    assert "Race 3 &amp; Co Grand Prix" in home and "Race 3 & Co" not in home
    assert home.index("Race 3 &amp; Co") < home.index("Race 1 &amp; Co")
    order = [home.index(m) for m in ('class="hero"', 'class="cards"', 'class="next"', 'class="tbl"',
                                     'class="season-line"')]
    assert order == sorted(order)
    assert 'class="surprise"' not in home
    assert ">Latest<" in home and "Next Grand Prix" in home
    assert 'href="./races/">All 3 →</a>' in home and 'href="./2026/"' in home
    table = home[home.index('class="tbl"'):]
    assert table[:table.index("</table>")].count("<tr") == 4
    assert ">Called<" in home and "Pending" in home
    for path in ("", "races", "drivers/alpha"):
        page = read(built, path)
        assert "✓" not in page and "✗" not in page, path
    for gone in ('class="record"', "season-done", "Odds, locked after qualifying. Every race"):
        assert gone not in home


def test_home_keeps_at_most_five_recent_races(tmp_path, monkeypatch):
    out = build_rounds(tmp_path, monkeypatch, range(1, 8), schedule=lambda year: pd.DataFrame(
        {"RoundNumber": [8], "EventName": ["Next Grand Prix"]}))
    home = read(out, "")
    table = home[home.index('class="tbl"'):]
    assert table[:table.index("</table>")].count("<tr") == 6 and "All 7 →" in home


def test_offseason_home_points_at_next_year(tmp_path, monkeypatch):
    out = build_rounds(tmp_path, monkeypatch, (1, 2))
    home = read(out, "")
    assert "2027 season opener" in home and "data-countdown" not in home
    hero = home[home.index('class="hero"'):home.index("</section>")]
    assert "2026 season" in hero and "winners called" in hero
    stats = hero[hero.index('class="stats'):hero.index("</ul>")]
    assert stats.count("<li>") == stats.count("<em>grid ")
    order = [home.index(m) for m in ("Calls of the season", "Final race", "2027 season opener")]
    assert order == sorted(order)
    assert "Best call" in home and "Worst miss" in home and 'class="surprise"' not in home
    called = read(out, "races").count('class="hit">Called<')
    assert f"<b>{called}/2</b>winners called" in hero
    assert f"<b>{called}/2</b><span>winners called" in read(out, "2026")


def test_driver_page_has_stats_and_log(built):
    page = read(built, "drivers/alpha")
    assert "Alpha" in page and "as favourite" in page and 'class="stat"' not in page
    start = page.index('class="driver-head"')
    head = page[start:page.index("</header>", start)]
    assert 'class="card' in head and "--team:" in head and 'class="stats"' in head
    assert '<svg class="chart' in page
    assert page.count('href="../../2026/round-') >= 3


def test_races_page_is_one_table_per_season(built):
    page = read(built, "races")
    assert page.count("<table") == 1 and "card" not in page
    body = page[page.index("<tbody>"):page.index("</tbody>")]
    assert body.index("Next") < body.index("Race 3 &amp; Co") < body.index("Race 1 &amp; Co")
    assert body.count("<tr") == 4


def test_drivers_page_is_a_standings_table(built):
    page = read(built, "drivers")
    heads = re.findall(r"<th[^>]*>([^<]*)</th>", page)
    assert heads == ["Driver", "Team", "Wins", "Podiums", "Favourite", "Right", "Places off", ""]
    assert rows_of(page) == ["alpha", "bravo", "delta", "charlie"]


def test_how_it_works_holds_the_caveats(built):
    page = read(built, "how-it-works")
    assert "any better than assuming everyone finishes where they started" in page
    assert "Penalties never appear in the timing data" in page
    assert "the model" not in page.lower().replace("ranking model", "")


def test_failed_build_leaves_the_old_site_alone(built, monkeypatch):
    real = web.render_page

    def flaky(env, template, root, **context):
        if template == "driver.html":
            raise RuntimeError("boom")
        return real(env, template, root, **context)
    monkeypatch.setattr(web, "render_page", flaky)
    before = read(built, "")
    with pytest.raises(RuntimeError):
        web.build_site(built, schedule=lambda year: pd.DataFrame())
    assert read(built, "") == before
    assert not any(p.name.startswith("site.") for p in built.parent.iterdir())


def test_each_race_gets_a_share_image_and_preview_tags(built):
    from PIL import Image
    for rnd in (1, 2, 3):
        with Image.open(built / "2026" / f"round-{rnd:02d}" / "share.png") as img:
            assert img.size == (1200, 630)
    page = read(built, "2026/round-02")
    assert f'content="{web.SITE_URL}2026/round-02/share.png"' in page
    assert 'content="Predicted podium: A 50%, B 30%, C 15%. Alpha won as our favourite."' in page
    assert f'og:image" content="{web.SITE_URL}2026/round-03/share.png"' in read(built, "")
    assert "og:image" not in read(built, "drivers/alpha")


def test_pages_carry_the_brand(built):
    home = read(built, "")
    assert "· Parc Fermé</title>" in home and 'og:site_name" content="Parc Fermé"' in home
    assert "F1 Pred" not in home and "Titillium" not in home
    from PIL import Image
    with Image.open(built / "static" / "apple-touch-icon.png") as img:
        assert img.size == (180, 180)


def test_rebuild_keeps_share_image_bytes_when_inputs_match(built):
    path = built / "2026" / "round-02" / "share.png"
    before = path.read_bytes()
    web.build_site(built, schedule=lambda year: pd.DataFrame())
    assert path.read_bytes() == before


def test_latest_feed_describes_the_newest_race(built):
    feed = json.loads((built / "latest.json").read_text(encoding="utf-8"))
    assert feed["round"] == 3 and feed["pending"] is True and feed["winner"] is None
    assert feed["url"] == web.SITE_URL + "2026/round-03/" and len(feed["podium"]) == 3
    assert feed["favourite"]["win"] > 0


def test_live_record_averages_only_live_races():
    races = pd.DataFrame({
        "RoundNumber": [2, 1, 3], "EventName": ["Baku Grand Prix", "Old Grand Prix", "Monza Grand Prix"],
        "Live": [True, False, True], "PodiumHitRate": [1.0, 0.0, 0.5], "GridPodiumHitRate": [0.5, 1.0, 0.5],
        "Spearman": [0.8, 0.1, 0.6], "GridSpearman": [0.7, 0.9, 0.5], "WinnerHit": [1.0, 0.0, 0.0],
        "GridWinnerHit": [1.0, 1.0, 1.0],
    })
    rec = web.live_record(type("Card", (), {"races": races})())
    assert rec["races"] == 2 and rec["since"] == "Baku"
    assert rec["podium"] == {"model": 75, "grid": 50} and rec["spearman"] == {"model": 0.7, "grid": 0.6}
    assert rec["winner"] == {"model": 50, "grid": 100}


def build_rounds(tmp_path, monkeypatch, rounds, schedule=None, pending=()):
    monkeypatch.setattr(score.config, "PREDICTIONS_DIR", tmp_path / "predictions")
    rounds = list(rounds)
    for rnd in rounds:
        path = score.config.prediction_path(2026, rnd, ".csv")
        path.parent.mkdir(parents=True)
        pred_frame(pre_race=rnd > 1).assign(
            EventName=f"Race {rnd} Grand Prix", TeamName="Ferrari", PointsPct=50.0, DnfPct=10.0,
            DriverId=IDS).to_csv(path, index=False)
    entries = pd.concat([actual_frame(rnd=r).assign(Classified="") if r in pending else actual_frame(rnd=r)
                         for r in rounds], ignore_index=True).assign(DriverId=IDS * len(rounds))
    monkeypatch.setattr(score.build, "load_processed", lambda: (entries, None, None))
    return web.build_site(tmp_path / "site", schedule=schedule or (lambda year: pd.DataFrame(
        {"RoundNumber": pd.Series([], dtype=int), "EventName": pd.Series([], dtype=str)})))


def test_finished_season_gets_a_review_page(tmp_path, monkeypatch):
    out = build_rounds(tmp_path, monkeypatch, (1, 2))
    page = read(out, "2026")
    assert "What I learned" in page and "Best call" in page and "Worst miss" in page
    assert "live" not in page.lower()
    assert (out / "2026" / "share.png").exists()
    assert 'href="./2026/"' in read(out, "") and "2026/share.png" in read(out, "")


def test_season_page_merges_scorecard_and_review(built):
    page = read(built, "2026")
    board = page[page.index('class="scoreboard"'):]
    board = board[:board.index("</section>")]
    assert board.count("<b>") == 4 and board.count("grid order") == 4
    assert "Best call" in page and "Worst miss" in page
    assert page.count('<svg class="chart') == 2
    assert "What I learned" not in page and '<td class="l">R1 ' not in page
    assert 'aria-current="page">Season<' in page


def test_old_season_urls_redirect(built):
    for old in ("2026/scorecard", "2026/review"):
        stub = read(built, old)
        assert 'http-equiv="refresh"' in stub and 'url=../"' in stub and 'href="../"' in stub


def test_season_in_progress_has_no_review(built):
    assert "What I learned" not in read(built, "2026")
    assert not (built / "2026" / "share.png").exists()


def test_standalone_scorecard_still_renders(built):
    page = web.standalone_scorecard(2026)
    assert 'class="scoreboard"' in page and "<style>" in page


def test_old_review_link_keeps_its_share_preview(tmp_path, monkeypatch):
    out = build_rounds(tmp_path, monkeypatch, (1, 2))
    stub = read(out, "2026/review")
    assert f'og:image" content="{web.SITE_URL}2026/share.png"' in stub
    assert 'og:title" content="2026 season' in stub and f'rel="canonical" href="{web.SITE_URL}2026/"' in stub
    assert "og:image" not in read(out, "2026/scorecard") or "share.png" in read(out, "2026/scorecard")


def test_home_counts_down_to_a_pending_race(tmp_path, monkeypatch):
    monkeypatch.setattr(score.config, "RAW_DIR", tmp_path)
    start = (pd.Timestamp.now("UTC") + pd.Timedelta(hours=5)).tz_localize(None).floor("min")
    pd.DataFrame({"RoundNumber": [2], "EventName": ["Race 2 Grand Prix"], "QualiUTC": [start - pd.Timedelta(days=1)],
                  "RaceUTC": [start]}).to_csv(tmp_path / "sessions_2026.csv", index=False)
    out = build_rounds(tmp_path, monkeypatch, (1, 2), pending=(2,))
    home = read(out, "")
    hero = home[home.index('class="hero"'):home.index("</section>")]
    assert ">Race day<" in hero and f'data-countdown="{start:%Y-%m-%dT%H:%M:%S}Z"' in hero
    assert "to lights out" in hero


def test_past_race_start_has_no_countdown(built):
    home = read(built, "")
    assert "data-countdown" not in home[:home.index("</section>")]


def test_sprints_get_a_tab_their_own_round_and_resolving_links(built, tmp_path, monkeypatch):
    from f1pred import sprint
    for rnd, pre_race in [(2, False), (4, True)]:
        path = sprint.prediction_path(2026, rnd)
        path.parent.mkdir(parents=True, exist_ok=True)
        pred_frame(pre_race=pre_race).assign(EventName=f"Race {rnd} Grand Prix", TeamName="Ferrari",
                                             PointsPct=50.0, DriverId=IDS).to_csv(path, index=False)
    out = web.build_site(tmp_path / "site2", schedule=lambda year: pd.DataFrame())
    gp = read(out, "2026/round-02")
    assert 'id="show-sprint"' in gp and gp.count("<tbody>") == 2 and gp.count("DNF %") == 1
    alone = read(out, "2026/round-04")
    assert 'id="show-sprint"' not in alone and "<em>Sprint</em>" in alone
    assert 'class="tag">Sprint' in read(out, "races")
    test_every_internal_link_resolves(out)


def test_sprints_get_share_images(built, tmp_path, monkeypatch):
    from PIL import Image
    from f1pred import sprint
    from f1pred.web import share
    for rnd in (2, 4):
        path = sprint.prediction_path(2026, rnd)
        path.parent.mkdir(parents=True, exist_ok=True)
        pred_frame(pre_race=True).assign(EventName=f"Race {rnd} Grand Prix", TeamName="Ferrari",
                                         PointsPct=50.0, DriverId=IDS).to_csv(path, index=False)
    names = []
    monkeypatch.setattr(share, "render", lambda race: names.append(race.is_sprint) or Image.new("RGB", share.SIZE))
    out = web.build_site(tmp_path / "site2", schedule=lambda year: pd.DataFrame())
    assert (out / "2026" / "round-02" / "sprint.png").exists()
    assert (out / "2026" / "round-04" / "share.png").exists()
    assert names.count(True) == 2
