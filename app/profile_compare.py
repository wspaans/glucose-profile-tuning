"""
Vergelijkingslogica voor huidig vs. voorgesteld profiel (FR4).

Pure functies, los van Streamlit, zodat ze zonder UI te testen zijn —
dezelfde aanpak als data_processing.py/reporting.py in glucose-dashboard.
De oref0-profielvorm (basalprofile[], isfProfile.sensitivities[],
carb_ratios.schedule[], dia) is geverifieerd tegen een echte fixture uit
github.com/houthacker/nightscout-autotune
(tests/resources/oaps_profile.json), niet aangenomen.
"""

from __future__ import annotations


def _slot_label(entry: dict) -> str:
    """Geef het 'HH:MM'-tijdlabel van één schedule-entry.

    `basalprofile`-entries hebben een kant-en-klare `time`-veld ("HH:MM");
    `isfProfile.sensitivities`/`carb_ratios.schedule`-entries hebben alleen
    `start` ("HH:MM:SS"), dus die wordt hier ingekort.
    """
    return entry["time"] if "time" in entry else entry["start"][:5]


def compare_schedule(current_entries: list[dict], proposed_entries: list[dict], value_key: str) -> list[dict]:
    """Lijn twee tijdschema's (bv. basalprofile) uit op tijdslot.

    Neemt de unie van alle tijdslots die in `current` of `proposed`
    voorkomen, in plaats van aan te nemen dat beide exact dezelfde slots
    hebben — robuuster tegen een pomp met een ander aantal segmenten dan
    autotune's voorstel.

    Returns:
        Rijen gesorteerd op tijd: elk een dict met `time`, `current`,
        `proposed`, `changed`. `current`/`proposed` zijn `None` voor een
        slot dat maar aan één kant voorkomt; zo'n rij telt ook als
        `changed`.
    """
    current_by_time = {_slot_label(entry): entry[value_key] for entry in current_entries}
    proposed_by_time = {_slot_label(entry): entry[value_key] for entry in proposed_entries}

    rows = []
    for time in sorted(set(current_by_time) | set(proposed_by_time)):
        current_value = current_by_time.get(time)
        proposed_value = proposed_by_time.get(time)
        rows.append(
            {
                "time": time,
                "current": current_value,
                "proposed": proposed_value,
                "changed": current_value != proposed_value,
            }
        )
    return rows


def compare_basal(current: dict, proposed: dict) -> list[dict]:
    """Vergelijk de basalschema's (`basalprofile[].rate`, in U/uur)."""
    return compare_schedule(current["basalprofile"], proposed["basalprofile"], "rate")


def compare_isf(current: dict, proposed: dict) -> list[dict]:
    """Vergelijk de ISF-schema's (`isfProfile.sensitivities[].sensitivity`).

    Let op eenheid: deze waarde komt rechtstreeks uit het profieldocument
    zoals autotune het aanlevert — er wordt hier geen eenheidsconversie
    toegepast (onduidelijk of de CLI al naar `out_units` (mmol) omrekent of
    dit intern altijd mg/dL/U is). Toon de eenheid in de UI daarom expliciet
    zoals het profiel zelf rapporteert (`profile.get("out_units")`) in
    plaats van 'mmol' aan te nemen, en controleer bij het eerste echte
    gebruik tegen wat de pomp toont.
    """
    return compare_schedule(
        current["isfProfile"]["sensitivities"], proposed["isfProfile"]["sensitivities"], "sensitivity"
    )


def compare_carb_ratio(current: dict, proposed: dict) -> list[dict]:
    """Vergelijk de koolhydraatratio-schema's (`carb_ratios.schedule[].ratio`, in g/U)."""
    return compare_schedule(current["carb_ratios"]["schedule"], proposed["carb_ratios"]["schedule"], "ratio")


def compare_dia(current: dict, proposed: dict) -> dict:
    """Vergelijk de DIA (duration of insulin action, in uren) — één waarde, geen schema."""
    current_value = current.get("dia")
    proposed_value = proposed.get("dia")
    return {"current": current_value, "proposed": proposed_value, "changed": current_value != proposed_value}
