import copy

from merge_profile import ISF_UNIT_FOR_UPLOAD, is_large_jump, merge_profile

CURRENT = {
    "dia": 5.5,
    "carb_ratio": 9.5,
    "carb_ratios": {"first": 1, "units": "grams", "schedule": [{"i": 0, "offset": 0, "ratio": 9.5, "start": "00:00:00"}]},
    "basalprofile": [
        {"i": 0, "time": "00:00", "start": "00:00:00", "minutes": 0, "value": 1.06, "rate": 1.06},
        {"i": 1, "time": "01:00", "start": "01:00:00", "minutes": 60, "value": 1.08, "rate": 1.08},
    ],
    "isfProfile": {"first": 1, "sensitivities": [{"i": 0, "start": "00:00:00", "offset": 0, "sensitivity": 4.0}]},
    "bg_targets": {"units": "mmol", "targets": [{"i": 0, "start": "00:00:00", "low": "7", "high": "7"}]},
    "autosens_min": 0.7,
    "autosens_max": 1.2,
    "timezone": "Europe/Amsterdam",
}
PROPOSED = {
    "dia": 5.5,
    "carb_ratio": 7.817,
    "basalprofile": [
        {"i": 0, "time": "00:00", "rate": 1.274},
        {"i": 1, "time": "01:00", "rate": 1.296},
    ],
    "isfProfile": {"sensitivities": [{"i": 0, "start": "00:00:00", "offset": 0, "sensitivity": 5.012}]},
}


def test_merge_profile_with_no_decisions_leaves_current_unchanged_except_isf_units():
    merged = merge_profile(CURRENT, PROPOSED, {})

    assert merged["basalprofile"][0]["rate"] == 1.06
    assert merged["basalprofile"][1]["rate"] == 1.08
    assert merged["isfProfile"]["sensitivities"][0]["sensitivity"] == 4.0
    assert merged["carb_ratio"] == 9.5
    assert merged["dia"] == 5.5


def test_merge_profile_rejecting_a_slot_keeps_current_value_byte_for_byte():
    decisions = {"basalprofile": {"01:00": {"source": "suggested", "value": 1.296}}}

    merged = merge_profile(CURRENT, PROPOSED, decisions)

    # 00:00 has no decision -> rejected -> current's exact value survives.
    assert merged["basalprofile"][0]["rate"] == 1.06
    assert merged["basalprofile"][0]["value"] == 1.06
    # 01:00 was accepted -> proposed's value is used.
    assert merged["basalprofile"][1]["rate"] == 1.296
    assert merged["basalprofile"][1]["value"] == 1.296


def test_merge_profile_accepts_a_custom_value_not_matching_current_or_proposed():
    decisions = {"basalprofile": {"00:00": {"source": "custom", "value": 1.5}}}

    merged = merge_profile(CURRENT, PROPOSED, decisions)

    assert merged["basalprofile"][0]["rate"] == 1.5
    assert merged["basalprofile"][0]["value"] == 1.5


def test_merge_profile_merges_isf_and_always_sets_units_for_upload():
    decisions = {"isfProfile": {"00:00": {"source": "suggested", "value": 5.012}}}

    merged = merge_profile(CURRENT, PROPOSED, decisions)

    assert merged["isfProfile"]["sensitivities"][0]["sensitivity"] == 5.012
    assert merged["isfProfile"]["units"] == ISF_UNIT_FOR_UPLOAD == "mg/dl"


def test_merge_profile_merges_carb_ratio_and_dia_scalars():
    decisions = {
        "carb_ratio": {"source": "suggested", "value": 7.817},
        "dia": {"source": "custom", "value": 6.0},
    }

    merged = merge_profile(CURRENT, PROPOSED, decisions)

    assert merged["carb_ratio"] == 7.817
    assert merged["dia"] == 6.0


def test_merge_profile_keeps_carb_ratios_schedule_in_sync_with_the_scalar():
    # Regression test (#12): oref0-upload-profile.js reads Nightscout's
    # carbratio array from carb_ratios.schedule[], not from the top-level
    # carb_ratio scalar -- a changed ratio must land in both or the old
    # value silently stays in what actually gets uploaded.
    decisions = {"carb_ratio": {"source": "suggested", "value": 7.817}}

    merged = merge_profile(CURRENT, PROPOSED, decisions)

    assert merged["carb_ratios"]["schedule"][0]["ratio"] == 7.817


def test_merge_profile_with_no_carb_ratio_decision_leaves_schedule_matching_current():
    merged = merge_profile(CURRENT, PROPOSED, {})

    assert merged["carb_ratios"]["schedule"][0]["ratio"] == 9.5


def test_merge_profile_passes_through_fields_the_ui_never_touches():
    merged = merge_profile(CURRENT, PROPOSED, {})

    assert merged["bg_targets"] == CURRENT["bg_targets"]
    assert merged["autosens_min"] == 0.7
    assert merged["autosens_max"] == 1.2
    assert merged["timezone"] == "Europe/Amsterdam"


def test_merge_profile_never_mutates_current():
    original = copy.deepcopy(CURRENT)

    merged = merge_profile(CURRENT, PROPOSED, {"basalprofile": {"00:00": {"source": "custom", "value": 9.9}}})
    merged["basalprofile"][0]["rate"] = -1  # mutate the result

    assert CURRENT == original


def test_is_large_jump_false_when_either_value_is_missing():
    assert is_large_jump(None, 5.0) is False
    assert is_large_jump(5.0, None) is False


def test_is_large_jump_basal_uses_the_smaller_of_relative_and_absolute_thresholds():
    # current=1.0: relative margin=0.20, absolute=0.1 -> effective threshold 0.1
    assert is_large_jump(1.0, 1.05, absolute_threshold=0.1) is False  # diff 0.05 < 0.1
    assert is_large_jump(1.0, 1.15, absolute_threshold=0.1) is True  # diff 0.15 > 0.1


def test_is_large_jump_basal_relative_threshold_dominates_for_small_current_values():
    # current=0.2: relative margin=0.04, absolute=0.1 -> effective threshold 0.04 (stricter)
    assert is_large_jump(0.2, 0.23, absolute_threshold=0.1) is False  # diff 0.03 < 0.04
    assert is_large_jump(0.2, 0.28, absolute_threshold=0.1) is True  # diff 0.08 > 0.04


def test_is_large_jump_without_an_absolute_threshold_uses_relative_only():
    # Real ISF values from a completed analysis: Pump 4.0 -> Autotune 5.012.
    assert is_large_jump(4.0, 5.012) is True  # diff 1.012 > 20% of 4.0 (0.8)
    assert is_large_jump(4.0, 4.3) is False  # diff 0.3 < 0.8
