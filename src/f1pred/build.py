"""Combine raw session parquet into processed tables."""
from __future__ import annotations

import unicodedata

import pandas as pd

from f1pred import config

RACE_KEYS = ["Season", "RoundNumber"]
MIN_ENTRIES = 18
LAP_SESSIONS = ["FP1", "FP2", "FP3", "S"]
LAP_COLS = [
    "Season", "RoundNumber", "SessionCode", "Driver", "Team", "LapNumber", "Stint",
    "Compound", "TyreLife", "LapTimeSeconds", "PitInTimeSeconds", "PitOutTimeSeconds",
    "TrackStatus", "IsAccurate", "Deleted",
]


def _read(table: str) -> pd.DataFrame:
    files = sorted(config.RAW_DIR.glob(f"*/R*_{table}.parquet"))
    if not files:
        return pd.DataFrame()
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)


def normalize_location(name: str) -> str:
    key = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().strip().lower()
    return config.LOCATION_ALIASES.get(key, key)


def _lookup(entries: pd.DataFrame, keys: list[str], col: str) -> pd.Series:
    known = entries.dropna(subset=keys + [col]).sort_values(RACE_KEYS).drop_duplicates(keys, keep="last")
    return entries[keys].merge(known[keys + [col]], on=keys, how="left")[col].set_axis(entries.index)


def build_entries(results: pd.DataFrame) -> pd.DataFrame:
    event_cols = RACE_KEYS + ["EventName", "EventFormat", "Location"]
    driver_cols = ["DriverId", "Abbreviation", "TeamId", "TeamName"]

    # FastF1 stores missing Q identity as the string "nan" for drivers without a time.
    results = results.copy()
    results[driver_cols] = results[driver_cols].replace(["", "nan", "None"], pd.NA)
    identity = results.groupby(RACE_KEYS + ["DriverNumber"])[driver_cols]
    results[driver_cols] = identity.transform(lambda s: s.ffill().bfill())
    # Fresh results can lack TeamId and DriverId; fill before merging or NA keys cross-join.
    results["TeamId"] = results["TeamId"].fillna(_lookup(results, ["Season", "TeamName"], "TeamId"))
    results["DriverId"] = results["DriverId"].fillna(_lookup(results, ["Season", "Abbreviation"], "DriverId"))
    results["DriverId"] = results["DriverId"].fillna(_lookup(results, ["Abbreviation"], "DriverId"))

    def quali_session(code: str, prefix: str) -> pd.DataFrame:
        q = results[results["SessionCode"] == code]
        q = q[event_cols + driver_cols + ["Position", "Q1Seconds", "Q2Seconds", "Q3Seconds"]]
        q[f"{prefix}BestSeconds"] = q[["Q1Seconds", "Q2Seconds", "Q3Seconds"]].min(axis=1)
        return q.drop(columns=["Q1Seconds", "Q2Seconds", "Q3Seconds"]).rename(columns={"Position": f"{prefix}Position"})

    quali = quali_session("Q", "Q")
    sprint_quali = quali_session("SQ", "SQ")

    race = results[results["SessionCode"] == "R"]
    race = race[event_cols + driver_cols + [
        "GridPosition", "Position", "ClassifiedPosition", "Status", "Points", "Laps"]].rename(
        columns={"Position": "FinishPosition", "ClassifiedPosition": "Classified", "Laps": "RaceLaps"})

    sprint = results[results["SessionCode"] == "S"]
    sprint = sprint[RACE_KEYS + ["DriverId", "Position", "GridPosition", "ClassifiedPosition"]].rename(
        columns={"Position": "SprintPosition", "GridPosition": "SprintGrid", "ClassifiedPosition": "SprintClassified"})

    keys = RACE_KEYS + ["DriverId"]
    entries = quali
    # Outer joins: a sprint weekend has SQ before Q, and an upcoming race may have quali only.
    for other in [race, sprint_quali]:
        entries = entries.merge(other, on=keys, how="outer", suffixes=("", "_r"))
        for col in event_cols[2:] + driver_cols[1:]:
            entries[col] = entries[col].fillna(entries.pop(f"{col}_r"))
    entries = entries.merge(sprint, on=keys, how="left")
    entries["Location"] = entries["Location"].map(normalize_location)
    return entries.sort_values(RACE_KEYS + ["QPosition"]).reset_index(drop=True)


def build_conditions(weather: pd.DataFrame, track_status: pd.DataFrame) -> pd.DataFrame:
    pre_race = weather[weather["SessionCode"] != "R"]
    cond = pre_race.groupby(RACE_KEYS).agg(
        WeekendRain=("Rainfall", "max"), TrackTempMean=("TrackTemp", "mean")).reset_index()
    cond["WeekendRain"] = cond["WeekendRain"].astype(float)
    race_rain = weather[weather["SessionCode"] == "R"].groupby(RACE_KEYS)["Rainfall"].max().astype(float)
    cond = cond.merge(race_rain.rename("RaceRain").reset_index(), on=RACE_KEYS, how="left")

    race_ts = track_status[track_status["SessionCode"] == "R"].copy()
    race_ts["SC"] = race_ts["Status"].astype(str).eq("4")
    race_ts["VSC"] = race_ts["Status"].astype(str).eq("6")
    sc = race_ts.groupby(RACE_KEYS).agg(SCCount=("SC", "sum"), VSCCount=("VSC", "sum")).reset_index()
    return cond.merge(sc, on=RACE_KEYS, how="outer")


def build_race_pace(laps: pd.DataFrame) -> pd.DataFrame:
    """Race pace per driver as % slower than the teammate and than the fastest driver on clean laps."""
    cols = RACE_KEYS + ["Abbreviation", "RacePaceVsTm", "RacePacePct"]
    if laps.empty:
        return pd.DataFrame(columns=cols)
    race = laps[laps["SessionCode"] == "R"]
    clean = race[
        race["IsAccurate"].eq(True) & ~race["Deleted"].eq(True)
        & race["PitInTimeSeconds"].isna() & race["PitOutTimeSeconds"].isna()
        & race["TrackStatus"].astype(str).eq("1") & race["LapTimeSeconds"].notna() & race["LapNumber"].gt(1)
    ]
    keys = RACE_KEYS + ["Team", "Driver"]
    med = clean.groupby(keys)["LapTimeSeconds"].agg(["median", "size"]).reset_index()
    med = med[med["size"] >= 10]
    grp = med.groupby(RACE_KEYS + ["Team"])["median"]
    others = (grp.transform("sum") - med["median"]) / (grp.transform("count") - 1)
    med["RacePaceVsTm"] = ((med["median"] / others - 1) * 100).where(grp.transform("count") == 2)
    med["RacePacePct"] = (med["median"] / med.groupby(RACE_KEYS)["median"].transform("min") - 1) * 100
    return med.rename(columns={"Driver": "Abbreviation"})[cols]


def build_laps(laps: pd.DataFrame) -> pd.DataFrame:
    laps = laps[laps["SessionCode"].isin(LAP_SESSIONS)]
    return laps[[c for c in LAP_COLS if c in laps.columns]].reset_index(drop=True)


def quality_report(entries: pd.DataFrame) -> None:
    races = entries.groupby("Season")["RoundNumber"].nunique()
    print("Races per season:", races.to_dict())
    dups = entries.duplicated(RACE_KEYS + ["DriverId"]).sum()
    print("Duplicate driver-race rows:", int(dups))
    nulls = entries[["QPosition", "GridPosition", "FinishPosition", "TeamId"]].isna().mean().mul(100).round(1)
    print("Null %:", nulls.to_dict())


def load_power_units() -> pd.DataFrame:
    return pd.read_csv(config.POWER_UNITS_PATH)


def data_checks(entries: pd.DataFrame, conditions: pd.DataFrame, laps: pd.DataFrame,
                power_units: pd.DataFrame | None = None) -> list[str]:
    issues = []
    per_race = entries.groupby(RACE_KEYS).agg(
        EventName=("EventName", "first"),
        Entries=("DriverId", "size"),
        HasQuali=("QPosition", lambda s: s.notna().any()),
        HasResult=("FinishPosition", lambda s: s.notna().any()),
    )
    lap_races = set(map(tuple, laps[RACE_KEYS].drop_duplicates().to_numpy()))
    condition_races = set(map(tuple, conditions[RACE_KEYS].drop_duplicates().to_numpy()))
    latest = per_race.index.max()

    for (season, rnd), race in per_race.iterrows():
        label = f"{season} R{rnd:02d} {race['EventName']}"
        if race["Entries"] < MIN_ENTRIES:
            issues.append(f"{label}: only {race['Entries']} entries")
        if not race["HasQuali"]:
            issues.append(f"{label}: no qualifying results")
        # The latest race may simply not have happened yet.
        if not race["HasResult"] and (season, rnd) != latest:
            issues.append(f"{label}: no race results")
        if (season, rnd) not in lap_races:
            issues.append(f"{label}: no practice or sprint laps")
        if (season, rnd) not in condition_races:
            issues.append(f"{label}: no weather or track status")

    for event, locations in entries.groupby("EventName")["Location"].unique().items():
        if len(locations) > 1 and event not in config.DIFFERENT_VENUES:
            issues.append(f"{event}: held at {', '.join(sorted(locations))}; "
                          "add LOCATION_ALIASES in config if these are the same track")

    if power_units is not None:
        listed = set(map(tuple, power_units[["Season", "TeamId"]].to_numpy()))
        for season, team in entries[["Season", "TeamId"]].dropna().drop_duplicates().itertuples(index=False):
            if (season, team) not in listed:
                issues.append(f"{season} {team}: no power unit in {config.POWER_UNITS_PATH.name}")
    return issues


def load_processed() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    return tuple(pd.read_parquet(config.PROCESSED_DIR / f"{name}.parquet")
                 for name in ["entries", "laps", "conditions"])


def run() -> None:
    results = _read("results")
    entries = build_entries(results)
    conditions = build_conditions(_read("weather"), _read("track_status"))
    raw_laps = _read("laps")
    laps = build_laps(raw_laps)
    entries = entries.merge(build_race_pace(raw_laps), on=RACE_KEYS + ["Abbreviation"], how="left")

    config.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    entries.to_parquet(config.PROCESSED_DIR / "entries.parquet", index=False)
    conditions.to_parquet(config.PROCESSED_DIR / "conditions.parquet", index=False)
    laps.to_parquet(config.PROCESSED_DIR / "laps.parquet", index=False)
    print(f"entries={len(entries)} conditions={len(conditions)} laps={len(laps)}")
    quality_report(entries)
    issues = data_checks(entries, conditions, laps, load_power_units())
    print(f"Data checks: {len(issues)} issue(s)" if issues else "Data checks: OK")
    for issue in issues:
        print(f"  - {issue}")
