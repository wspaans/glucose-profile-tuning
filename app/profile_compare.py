"""
Vergelijkingslogica voor huidig vs. voorgesteld profiel (FR4).

Pure functies, los van Streamlit, zodat ze zonder UI te testen zijn —
dezelfde aanpak als data_processing.py/reporting.py in glucose-dashboard.
De oref0-profielvorm (basalprofile[], isfProfile.sensitivities[],
carb_ratio, dia) is geverifieerd tegen een echte, voltooide analyse op LXC
102 (2026-07-30/31), niet (alleen) tegen een generieke fixture — zie de
docstrings hieronder voor wat dat opleverde.
"""

from __future__ import annotations


def slot_label(entry: dict) -> str:
    """Geef het 'HH:MM'-tijdlabel van één schedule-entry.

    `basalprofile`-entries hebben een kant-en-klare `time`-veld ("HH:MM");
    `isfProfile.sensitivities`-entries hebben alleen `start` ("HH:MM:SS"),
    dus die wordt hier ingekort. Gedeeld met merge_profile.py, dat dezelfde
    schema-vormen samenvoegt in plaats van vergelijkt.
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
    current_by_time = {slot_label(entry): entry[value_key] for entry in current_entries}
    proposed_by_time = {slot_label(entry): entry[value_key] for entry in proposed_entries}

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


def compare_scalar(current: dict, proposed: dict, key: str) -> dict:
    """Vergelijk één losse waarde (geen tijdschema) tussen twee profielen.

    Returns:
        `{"current", "proposed", "changed"}`.
    """
    current_value = current.get(key)
    proposed_value = proposed.get(key)
    return {"current": current_value, "proposed": proposed_value, "changed": current_value != proposed_value}


def compare_basal(current: dict, proposed: dict) -> list[dict]:
    """Vergelijk de basalschema's (`basalprofile[].rate`, in U/uur)."""
    return compare_schedule(current["basalprofile"], proposed["basalprofile"], "rate")


def compare_isf(current: dict, proposed: dict) -> list[dict]:
    """Vergelijk de ISF-schema's (`isfProfile.sensitivities[].sensitivity`).

    Eenheid: bevestigd tegen een echte analyse (2026-07-31) dat deze waarde
    **niet** naar het profiel's eigen `out_units` (bv. mmol) wordt
    omgerekend — `autotune_recommendations.log` labelt dit veld altijd als
    `[mg/dL/U]`, en de ruwe getallen in zowel `isfProfile.sensitivities`
    (huidig én voorgesteld) kloppen exact met die log-waarden, dus die
    aanname is nu bevestigd i.p.v. onzeker. Toon `mg/dL/U` als eenheid in de
    UI, niet `profile.get("out_units")` — dat veld beschrijft de
    Nightscout-instellingen, niet de schaal van dit getal.
    """
    return compare_schedule(
        current["isfProfile"]["sensitivities"], proposed["isfProfile"]["sensitivities"], "sensitivity"
    )


def compare_carb_ratio(current: dict, proposed: dict) -> dict:
    """Vergelijk de koolhydraatratio (`carb_ratio`, in g/U) — één waarde, geen schema.

    Autotune stelt hier altijd één totaalwaarde bij voor, niet per tijdslot:
    bevestigd tegen een echte analyse (2026-07-31) waarin
    `carb_ratios.schedule[].ratio` (het geneste tijdschema-veld) bij het
    voorgestelde profiel nog steeds de *huidige* waarde toonde — alleen de
    losse `carb_ratio`-sleutel op het profiel zelf werd door autotune
    bijgewerkt. Vergelijken via `compare_schedule` op het geneste veld zou
    dus altijd "ongewijzigd" tonen, ook wanneer autotune wél een andere
    ratio voorstelt.
    """
    return compare_scalar(current, proposed, "carb_ratio")


def compare_dia(current: dict, proposed: dict) -> dict:
    """Vergelijk de DIA (duration of insulin action, in uren) — één waarde, geen schema."""
    return compare_scalar(current, proposed, "dia")
