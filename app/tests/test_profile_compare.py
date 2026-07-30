from profile_compare import (
    compare_basal,
    compare_carb_ratio,
    compare_dia,
    compare_isf,
    compare_schedule,
)


def test_compare_schedule_flags_changed_and_unchanged_slots():
    current = [{"time": "00:00", "rate": 0.25}, {"time": "01:00", "rate": 0.25}]
    proposed = [{"time": "00:00", "rate": 0.30}, {"time": "01:00", "rate": 0.25}]

    rows = compare_schedule(current, proposed, "rate")

    assert rows == [
        {"time": "00:00", "current": 0.25, "proposed": 0.30, "changed": True},
        {"time": "01:00", "current": 0.25, "proposed": 0.25, "changed": False},
    ]


def test_compare_schedule_unions_slots_that_only_exist_on_one_side():
    current = [{"time": "00:00", "rate": 0.25}]
    proposed = [{"time": "00:00", "rate": 0.25}, {"time": "03:00", "rate": 0.35}]

    rows = compare_schedule(current, proposed, "rate")

    assert rows == [
        {"time": "00:00", "current": 0.25, "proposed": 0.25, "changed": False},
        {"time": "03:00", "current": None, "proposed": 0.35, "changed": True},
    ]


def test_compare_schedule_sorts_by_time_and_accepts_start_field_entries():
    # isfProfile.sensitivities / carb_ratios.schedule entries only have
    # "start" ("HH:MM:SS"), not the "time" ("HH:MM") field basalprofile has.
    current = [{"start": "12:00:00", "sensitivity": 14.2}, {"start": "00:00:00", "sensitivity": 15.0}]
    proposed = [{"start": "12:00:00", "sensitivity": 14.2}, {"start": "00:00:00", "sensitivity": 15.5}]

    rows = compare_schedule(current, proposed, "sensitivity")

    assert [row["time"] for row in rows] == ["00:00", "12:00"]
    assert rows[0]["changed"] is True
    assert rows[1]["changed"] is False


def _profile(*, basal, isf, carb_ratio, dia):
    return {
        "basalprofile": [{"time": t, "rate": r} for t, r in basal],
        "isfProfile": {"sensitivities": [{"start": f"{s}:00", "sensitivity": v} for s, v in isf]},
        "carb_ratios": {"schedule": [{"start": f"{s}:00", "ratio": v} for s, v in carb_ratio]},
        "dia": dia,
    }


def test_compare_basal_reads_basalprofile_rate():
    current = _profile(basal=[("00:00", 0.25)], isf=[], carb_ratio=[], dia=5)
    proposed = _profile(basal=[("00:00", 0.30)], isf=[], carb_ratio=[], dia=5)

    assert compare_basal(current, proposed) == [
        {"time": "00:00", "current": 0.25, "proposed": 0.30, "changed": True}
    ]


def test_compare_isf_reads_isf_profile_sensitivities():
    current = _profile(basal=[], isf=[("00:00", 14.2)], carb_ratio=[], dia=5)
    proposed = _profile(basal=[], isf=[("00:00", 15.0)], carb_ratio=[], dia=5)

    assert compare_isf(current, proposed) == [
        {"time": "00:00", "current": 14.2, "proposed": 15.0, "changed": True}
    ]


def test_compare_carb_ratio_reads_carb_ratios_schedule():
    current = _profile(basal=[], isf=[], carb_ratio=[("00:00", 13.3)], dia=5)
    proposed = _profile(basal=[], isf=[], carb_ratio=[("00:00", 12.0)], dia=5)

    assert compare_carb_ratio(current, proposed) == [
        {"time": "00:00", "current": 13.3, "proposed": 12.0, "changed": True}
    ]


def test_compare_dia_changed():
    current = _profile(basal=[], isf=[], carb_ratio=[], dia=5)
    proposed = _profile(basal=[], isf=[], carb_ratio=[], dia=6)

    assert compare_dia(current, proposed) == {"current": 5, "proposed": 6, "changed": True}


def test_compare_dia_unchanged():
    current = _profile(basal=[], isf=[], carb_ratio=[], dia=5)
    proposed = _profile(basal=[], isf=[], carb_ratio=[], dia=5)

    assert compare_dia(current, proposed) == {"current": 5, "proposed": 5, "changed": False}
