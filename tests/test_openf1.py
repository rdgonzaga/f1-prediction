

def test_laps_frame_maps_stints_pits_and_slow_laps():
    from f1pred.openf1 import laps_frame
    laps = [{"driver_number": 1, "lap_number": n, "lap_duration": t, "is_pit_out_lap": n == 1}
            for n, t in [(1, None), (2, 90.0), (3, 91.0), (4, 120.0), (5, 90.5)]]
    stints = [{"driver_number": 1, "stint_number": 1, "lap_start": 1, "lap_end": 3, "compound": "SOFT", "tyre_age_at_start": 2},
              {"driver_number": 1, "stint_number": 2, "lap_start": 4, "lap_end": 5, "compound": "HARD", "tyre_age_at_start": 0}]
    drivers = [{"driver_number": 1, "name_acronym": "NOR", "team_name": "McLaren"}]
    df = laps_frame(laps, stints, drivers)
    assert df["Driver"].eq("NOR").all()
    assert df["Compound"].tolist() == ["SOFT", "SOFT", "SOFT", "HARD", "HARD"]
    assert df["TyreLife"].tolist() == [3, 4, 5, 1, 2]
    assert df["PitInTimeSeconds"].notna().tolist() == [False, False, True, False, False]
    assert df["PitOutTimeSeconds"].notna().tolist() == [True, False, False, False, False]
    assert df["TrackStatus"].tolist()[1:] == ["1", "1", "4", "1"]
