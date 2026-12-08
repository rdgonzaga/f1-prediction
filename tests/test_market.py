import pandas as pd
import pytest

from f1pred import market


def test_name_key_matches_market_names_to_driver_ids():
    assert market.name_key("Kimi Antonelli") == market.name_key("antonelli")
    assert market.name_key("Max Verstappen") == market.name_key("max_verstappen")
    assert market.name_key("Nico Hülkenberg") == market.name_key("hulkenberg")


def test_match_drivers_drops_non_entrants_and_removes_vig():
    entries = pd.DataFrame({"Abbreviation": ["VER", "HAM", "STR"], "DriverId": ["max_verstappen", "hamilton", "stroll"]})
    prices = pd.DataFrame({"Name": ["Max Verstappen", "Lewis Hamilton", "Felipe Drugovich"],
                           "Price": [0.66, 0.44, 0.02]})
    out = market.match_drivers(prices, entries).set_index("Abbreviation")
    assert out["MarketWinPct"].sum() == pytest.approx(100)
    assert out.loc["VER", "MarketWinPct"] > out.loc["HAM", "MarketWinPct"] > out.loc["STR", "MarketWinPct"] > 0


def test_event_for_takes_nearest_slug_date():
    events = {pd.Timestamp("2026-03-07"): "aus", pd.Timestamp("2026-03-15"): "chn"}
    assert market.event_for(events, pd.Timestamp("2026-03-08")) == "aus"
    assert market.event_for(events, pd.Timestamp("2026-03-11")) is None


def test_price_at_ignores_prices_after_the_cutoff(monkeypatch):
    at = pd.Timestamp("2026-12-06 12:00", tz="UTC")
    end = int(at.timestamp())
    history = [{"t": end - 600, "p": 0.305}, {"t": end + 3 * 3600, "p": 0.999}]

    class Reply:
        def json(self):
            return {"history": history}
    monkeypatch.setattr(market.requests, "get", lambda *a, **k: Reply())
    assert market.price_at("token", at) == 0.305
    history[:] = [{"t": end + 60, "p": 0.999}]
    assert market.price_at("token", at) is None
