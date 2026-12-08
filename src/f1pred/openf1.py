from __future__ import annotations

import time
import unicodedata
from functools import lru_cache

import pandas as pd
import requests

API = "https://api.openf1.org/v1"
SESSION_NAMES = {"FP1": "Practice 1", "FP2": "Practice 2", "FP3": "Practice 3", "SQ": "Sprint Qualifying",
                 "S": "Sprint", "Q": "Qualifying", "R": "Race"}


def _get(path: str, **params) -> list[dict]:
    for wait in (2, 5, 15, 30, 0):
        resp = requests.get(f"{API}/{path}", params=params, timeout=30)
        if resp.status_code != 429 or not wait:
            break
        time.sleep(wait)
    resp.raise_for_status()
    return resp.json()


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return "".join(ch for ch in text if ch.isalnum())


@lru_cache(maxsize=None)
def meetings(season: int) -> tuple[dict, ...]:
    return tuple(_get("meetings", year=season))


def meeting_key(season: int, country: str, location: str, event_name: str) -> int:
    # Location first: several countries host more than one race (USA has three).
    for m in meetings(season):
        if _norm(location) in {_norm(m["location"]), _norm(m["circuit_short_name"])}:
            return m["meeting_key"]
    hosts = [m for m in meetings(season) if _norm(m["country_name"]) == _norm(country)]
    if len(hosts) == 1:
        return hosts[0]["meeting_key"]
    raise LookupError(f"OpenF1 meeting not found for {season} {event_name}")


def session_weather(season: int, code: str, country: str, location: str, event_name: str) -> pd.DataFrame:
    key = meeting_key(season, country, location, event_name)
    sessions = _get("sessions", meeting_key=key, session_name=SESSION_NAMES[code])
    if not sessions:
        raise LookupError(f"OpenF1 session {code} not found for {event_name}")
    rows = _get("weather", session_key=sessions[0]["session_key"])
    if not rows:
        raise LookupError(f"OpenF1 has no weather for {event_name} {code}")
    df = pd.DataFrame(rows)
    start = pd.to_datetime(sessions[0]["date_start"], format="ISO8601")
    return pd.DataFrame({
        "AirTemp": df["air_temperature"].astype(float),
        "Humidity": df["humidity"].astype(float),
        "Pressure": df["pressure"].astype(float),
        "Rainfall": df["rainfall"].astype(float) > 0,
        "TrackTemp": df["track_temperature"].astype(float),
        "WindDirection": df["wind_direction"].astype("int64"),
        "WindSpeed": df["wind_speed"].astype(float),
        "TimeSeconds": (pd.to_datetime(df["date"], format="ISO8601") - start).dt.total_seconds(),
    })


def laps_frame(laps: list[dict], stints: list[dict], drivers: list[dict]) -> pd.DataFrame:
    """OpenF1 laps in FastF1's column names; slow laps (>110% of the driver's median) count as non-green."""
    df = pd.DataFrame(laps)
    if df.empty:
        return df
    who = pd.DataFrame(drivers).drop_duplicates("driver_number").set_index("driver_number")
    df["Driver"] = df["driver_number"].map(who["name_acronym"])
    df["Team"] = df["driver_number"].map(who["team_name"])
    df["LapNumber"] = df["lap_number"].astype(float)
    df["LapTimeSeconds"] = pd.to_numeric(df["lap_duration"], errors="coerce")
    df["Stint"], df["Compound"], df["TyreLife"] = float("nan"), None, float("nan")
    df["PitInTimeSeconds"] = float("nan")
    for s in stints:
        on = df["driver_number"].eq(s["driver_number"]) & df["lap_number"].between(s["lap_start"], s["lap_end"])
        df.loc[on, "Stint"] = float(s["stint_number"])
        df.loc[on, "Compound"] = s.get("compound")
        df.loc[on, "TyreLife"] = df.loc[on, "lap_number"] - s["lap_start"] + 1 + (s.get("tyre_age_at_start") or 0)
        last = df["driver_number"].eq(s["driver_number"]) & df["lap_number"].eq(s["lap_end"])
        later = any(t["driver_number"] == s["driver_number"] and t["stint_number"] > s["stint_number"] for t in stints)
        if later:
            df.loc[last, "PitInTimeSeconds"] = 0.0
    df["PitOutTimeSeconds"] = df["is_pit_out_lap"].map({True: 0.0}).astype(float)
    median = df.groupby("driver_number")["LapTimeSeconds"].transform("median")
    df["TrackStatus"] = (df["LapTimeSeconds"] <= median * 1.1).map({True: "1", False: "4"})
    df["IsAccurate"] = df["LapTimeSeconds"].notna()
    df["Deleted"] = False
    return df[["Driver", "Team", "LapNumber", "Stint", "Compound", "TyreLife", "LapTimeSeconds",
               "PitInTimeSeconds", "PitOutTimeSeconds", "TrackStatus", "IsAccurate", "Deleted"]]


def session_laps(season: int, code: str, country: str, location: str, event_name: str) -> pd.DataFrame:
    key = meeting_key(season, country, location, event_name)
    sessions = _get("sessions", meeting_key=key, session_name=SESSION_NAMES[code])
    if not sessions:
        raise LookupError(f"OpenF1 session {code} not found for {event_name}")
    session = sessions[0]["session_key"]
    out = laps_frame(_get("laps", session_key=session), _get("stints", session_key=session),
                     _get("drivers", session_key=session))
    if out.empty:
        raise LookupError(f"OpenF1 has no laps for {event_name} {code}")
    return out
