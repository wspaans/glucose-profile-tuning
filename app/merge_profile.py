"""
Samenvoeg- en veiligheidslogica voor het staged profiel (FR5, FR8).

Pure functies, los van Streamlit — dezelfde aanpak als profile_compare.py
(dat vergelijkt; dit hier voegt samen op basis van per-slot beslissingen en
markeert ongebruikelijk grote sprongen). Zie
docs/design-profile-tuning.md §4.3 voor het ontwerp.
"""

from __future__ import annotations

import copy

from profile_compare import slot_label

# Nightscout's `sens`-veld verwacht (via oref0-upload-profile.js) een
# eenheid-hint op het geüploade profiel om te weten of het moet converteren
# naar de instellingen van de Nightscout-instantie zelf (bv. mmol). Bevestigd
# tegen een echte analyse (2026-07-31, zie profile_compare.py#compare_isf):
# settings/profile.json zet dit veld nooit, dus zonder dit expliciet te
# zetten zou oref0-upload-profile de ruwe mg/dL/U-waarde ongeconverteerd
# wegschrijven naar een mmol-Nightscout — precies het risico dat vóór het
# bouwen van deze module eerst met een echte run geverifieerd is.
ISF_UNIT_FOR_UPLOAD = "mg/dl"


def _merge_schedule(current_entries: list[dict], decisions: dict[str, dict], value_key: str) -> list[dict]:
    """Bouw een schema-array opnieuw op vanaf `current`, met per-slot de beslist waarde.

    Begint bij `current`'s entries (niet `proposed`'s) zodat elk ander veld
    op de entry (`i`, `start`, `minutes`, ...) ongewijzigd meekomt — alleen
    `value_key` (en `"value"`, voor basalprofile's `value`/`rate`-paar, zie
    profile_compare.py's module-docstring) wordt overschreven. Een slot
    zonder beslissing behoudt zijn huidige waarde (veilig: geen wijziging is
    het impliciete "afwijzen").
    """
    merged = []
    for entry in current_entries:
        time = slot_label(entry)
        decision = decisions.get(time)
        value = decision["value"] if decision is not None else entry[value_key]

        new_entry = dict(entry)
        new_entry[value_key] = value
        if "value" in new_entry and value_key != "value":
            new_entry["value"] = value
        merged.append(new_entry)
    return merged


def _merge_scalar(current_value, decision: dict | None):
    """Zelfde als `_merge_schedule`, voor een los veld (DIA, carb_ratio): geen beslissing = ongewijzigd."""
    return decision["value"] if decision is not None else current_value


def merge_profile(current: dict, _proposed: dict, decisions: dict) -> dict:
    """Bouw het definitieve profiel om te staged, uit per-slot/veld beslissingen.

    Args:
        current: het huidige (pomp-)profiel — zie
            service/src/jobRunner.js#readResults voor waar dit vandaan komt.
        _proposed: het door autotune voorgestelde profiel. Ongebruikt —
            `decisions` bevat al de daadwerkelijke waarden (de UI zoekt
            current/proposed/aangepast op vóórdat `merge_profile` wordt
            aangeroepen). In de signatuur gehouden (`_`-prefix, zelfde
            conventie als `_req` in de JS-routes) om overeen te komen met
            design-profile-tuning.md §4.3's
            `merge_profile(current, proposed, decisions)` en zodat de call
            site symmetrisch blijft met `profile_compare.py`'s
            `compare_*(current, proposed)`-functies.
        decisions: `{"basalprofile": {tijd: {"source", "value"}}, "isfProfile":
            {tijd: {...}}, "carb_ratio": {"source", "value"}, "dia": {"source",
            "value"}}`. Een ontbrekende sleutel/tijdslot betekent "ongewijzigd"
            — dit is FR5's afwijzen-acceptatiecriterium: geen beslissing voor
            een slot laat `current`'s waarde byte-voor-byte in het resultaat.

    Returns:
        Een nieuw profiel-dict (diepe kopie van `current`, nooit `current`
        zelf gemuteerd) met `basalprofile`/`isfProfile.sensitivities`/
        `carb_ratio`/`dia` bijgewerkt volgens `decisions`. Elk ander veld
        (`bg_targets`, `autosens_min`/`max`, `timezone`, ...) komt ongewijzigd
        van `current` mee — `oref0-upload-profile` vereist die velden, en de
        gebruiker beoordeelt ze hier niet (zie
        service/src/stageRunner.js#stageProfile's docstring).
    """
    merged = copy.deepcopy(current)

    merged["basalprofile"] = _merge_schedule(current["basalprofile"], decisions.get("basalprofile", {}), "rate")
    merged["isfProfile"]["sensitivities"] = _merge_schedule(
        current["isfProfile"]["sensitivities"], decisions.get("isfProfile", {}), "sensitivity"
    )
    merged["isfProfile"]["units"] = ISF_UNIT_FOR_UPLOAD
    merged["carb_ratio"] = _merge_scalar(current.get("carb_ratio"), decisions.get("carb_ratio"))
    # oref0-upload-profile.js builds Nightscout's `carbratio` array from
    # `carb_ratios.schedule[].ratio`, never from the top-level `carb_ratio`
    # scalar above — confirmed against the real script source (2026-08-06).
    # `profile_converter.js#ns_to_oaps` always produces exactly one schedule
    # entry (a single day-wide weighted average, see its own comment), so
    # keeping that one entry in sync with the scalar is sufficient; without
    # this, a changed carb ratio would still upload the old value (#12).
    for entry in merged.get("carb_ratios", {}).get("schedule", []):
        entry["ratio"] = merged["carb_ratio"]
    merged["dia"] = _merge_scalar(current.get("dia"), decisions.get("dia"))

    return merged


def is_large_jump(
    current_value: float | None,
    proposed_value: float | None,
    *,
    relative_threshold: float = 0.20,
    absolute_threshold: float | None = None,
) -> bool:
    """Bepaal of een voorgestelde waarde een 'ongebruikelijk grote sprong' is (FR8).

    Per design-profile-tuning.md §4.2: "20% relative or 0.1 U/hr absolute,
    whichever is smaller magnitude" — d.w.z. de *strengste* (kleinste) van de
    twee drempels wint. Dat "0.1 U/hr" is specifiek voor basaal; voor andere
    velden (ISF, carb ratio, DIA) is er geen vergelijkbare, in de spec
    genoemde absolute drempel, dus die gebruiken alleen de relatieve 20%
    (`absolute_threshold=None` — geen aanname van een cijfer dat niet
    gegeven is).

    Returns:
        `False` als een van beide waarden ontbreekt (een slot dat alleen aan
        één kant bestaat heeft geen zinvol "hoe groot is de sprong").
    """
    if current_value is None or proposed_value is None:
        return False

    thresholds = [abs(current_value) * relative_threshold]
    if absolute_threshold is not None:
        thresholds.append(absolute_threshold)

    return abs(proposed_value - current_value) > min(thresholds)
