"""Speed-trap readings per driver and session from OpenF1 (2023 onwards)."""
from __future__ import annotations

import time

import pandas as pd
import requests

from f1pred import build, config, openf1

# Under data/raw so the data branch carries it to CI runs.
SPEEDS_PATH = config.RAW_DIR / "speeds.parquet"
SESSIONS = ["FP1", "FP2", "FP3", "SQ", "Q"]
FIRST_SEASON = 2023
SPEED_COLS = {"st_speed": "SpeedST", "i1_speed": "SpeedI1", "i2_speed": "SpeedI2"}


def _meeting(season: int, location: str) -> dict | None:
    for m in openf1.meetings(season):
        if "test" in m["meeting_name"].lower():
            continue
        names = {build.normalize_location(m["location"]), build.normalize_location(m["circuit_short_name"])}
        if build.normalize_location(location) in names:
            return m
    return None


def _safe_get(path: str, **params) -> list[dict]:
    """OpenF1 answers 404 when a query matches nothing."""
    try:
        return openf1._get(path, **params)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return []
        raise


def session_speeds(session_key: int) -> pd.DataFrame:
    laps = pd.DataFrame(_safe_get("laps", session_key=session_key))
    drivers = pd.DataFrame(_safe_get("drivers", session_key=session_key))
    if laps.empty or drivers.empty:
        return pd.DataFrame()
    who = drivers.drop_duplicates("driver_number").set_index("driver_number")["name_acronym"]
    laps["Abbreviation"] = laps["driver_number"].map(who)
    cols = [c for c in SPEED_COLS if c in laps]
    return laps.groupby("Abbreviation")[cols].max().rename(columns=SPEED_COLS).reset_index()


def fetch(entries: pd.DataFrame, refresh: bool = False, force: set[tuple[int, int]] | None = None) -> pd.DataFrame:
    """Fill in missing weekends; `force` re-reads weekends that may have been saved before quali."""
    force = force or set()
    done = pd.read_parquet(SPEEDS_PATH) if SPEEDS_PATH.exists() and not refresh else pd.DataFrame()
    if not done.empty and force:
        done = done[~pd.Series(list(zip(done["Season"], done["RoundNumber"])), index=done.index).isin(force)]
    have = set() if done.empty else set(zip(done["Season"], done["RoundNumber"]))
    events = (entries[entries["Season"] >= FIRST_SEASON]
              .drop_duplicates(["Season", "RoundNumber"])[["Season", "RoundNumber", "Location"]])
    frames = [done]
    for ev in events.itertuples(index=False):
        if (ev.Season, ev.RoundNumber) in have:
            continue
        meeting = _meeting(ev.Season, ev.Location)
        if meeting is None:
            print(f"  no OpenF1 meeting for {ev.Season} R{ev.RoundNumber} {ev.Location}")
            continue
        by_name = {x["session_name"]: x["session_key"] for x in _safe_get("sessions", meeting_key=meeting["meeting_key"])}
        for code in SESSIONS:
            key = by_name.get(openf1.SESSION_NAMES[code]) or (by_name.get("Sprint Shootout") if code == "SQ" else None)
            if key is None:
                continue
            df = session_speeds(key)
            if not df.empty:
                frames.append(df.assign(Season=ev.Season, RoundNumber=ev.RoundNumber, SessionCode=code))
            time.sleep(0.5)
        print(f"  {ev.Season} R{ev.RoundNumber:02d} {ev.Location}")
        pd.concat(frames, ignore_index=True).to_parquet(SPEEDS_PATH, index=False)
    out = pd.concat(frames, ignore_index=True)
    if not out.empty:
        out.to_parquet(SPEEDS_PATH, index=False)
    return out


def load() -> pd.DataFrame:
    return pd.read_parquet(SPEEDS_PATH) if SPEEDS_PATH.exists() else pd.DataFrame(
        columns=["Season", "RoundNumber", "SessionCode", "Abbreviation", *SPEED_COLS.values()])
