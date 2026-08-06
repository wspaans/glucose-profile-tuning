"""
Pagina 2: overzicht resultaat (FR4) — vergelijking van huidig vs. voorgesteld
profiel — plus staging (FR5, FR6, FR8): per slot accepteren/afwijzen/
aanpassen, grote sprongen gemarkeerd, en pas na expliciete bevestiging
staged naar Nightscout.

Toont de analyse uit `st.session_state["current_job_id"]` (gezet door
pagina 1).
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()

import streamlit as st

from auth import require_auth
from merge_profile import is_large_jump, merge_profile
from profile_compare import compare_basal, compare_carb_ratio, compare_dia, compare_isf
from service_client import AutotuneServiceError, get_analysis, stage_analysis

st.set_page_config(page_title="Autotune profieladvies — Overzicht resultaat", page_icon="🩸", layout="wide")
require_auth()

st.title("Overzicht resultaat")

job_id = st.session_state.get("current_job_id")
if job_id is None:
    st.info("Geen analyse geselecteerd. Start eerst een analyse op de pagina 'Nieuwe analyse'.")
    st.stop()

try:
    job = get_analysis(job_id)
except AutotuneServiceError as exc:
    st.error(str(exc))
    st.stop()

if job["status"] != "done":
    st.info(
        f"Deze analyse heeft nog geen resultaat (status: {job['status']}). "
        "Ga naar 'Nieuwe analyse' om de voortgang te volgen."
    )
    st.stop()

current = job["current_profile"]
proposed = job["proposed_profile"]

st.caption(f"Analyse van {job['days']} dagen, gestart op {job['requested_at'][:10]} ({job['trigger_type']}).")

autosens_min = current.get("autosens_min")
autosens_max = current.get("autosens_max")
if autosens_min is not None and autosens_max is not None:
    st.caption(
        f"Autotune's eigen veiligheidsgrenzen voor deze run (FR8): autosens {autosens_min:.2f}–{autosens_max:.2f}."
    )

if job.get("staged_at"):
    st.info(f"Dit profiel is al eerder staged, op {job['staged_at'][:16].replace('T', ' ')}.")


def _render_scalar(label: str, comparison: dict, unit: str, decimals: int = 2) -> None:
    col1, col2 = st.columns(2)
    col1.metric(f"{label} — huidig", f"{comparison['current']:.{decimals}f} {unit}")
    col2.metric(f"{label} — voorstel", f"{comparison['proposed']:.{decimals}f} {unit}")
    if comparison["changed"]:
        st.caption(f"{label} is gewijzigd t.o.v. het huidige profiel.")


_render_scalar("DIA", compare_dia(current, proposed), "uur", decimals=1)
_render_scalar("Koolhydraatratio", compare_carb_ratio(current, proposed), "g/U")


def _render_schedule(title: str, rows: list[dict], unit: str, decimals: int = 3) -> None:
    st.subheader(title)
    number_format = f"%.{decimals}f"
    st.dataframe(
        rows,
        column_config={
            "time": st.column_config.TextColumn("Tijd"),
            "current": st.column_config.NumberColumn(f"Huidig ({unit})", format=number_format),
            "proposed": st.column_config.NumberColumn(f"Voorstel ({unit})", format=number_format),
            "changed": st.column_config.CheckboxColumn("Gewijzigd"),
        },
        column_order=["time", "current", "proposed", "changed"],
        hide_index=True,
    )


_render_schedule("Basaalschema", compare_basal(current, proposed), "U/uur")
# ISF getoond met 1 decimaal (Gitea #14): 3 decimalen mg/dL/U-precisie is
# geen zinvolle informatie en oref0-upload-profile rondt bij het staged
# sturen zelf ook af naar 1 decimaal (mmol) resp. een heel getal (mg/dl).
_render_schedule("ISF-schema", compare_isf(current, proposed), "mg/dL/U", decimals=1)

with st.expander("Ruwe aanbevelingen (autotune_recommendations.log)"):
    st.text(job.get("recommendations_log") or "Geen log beschikbaar.")

# --- FR5 / FR6 / FR8: per slot aanpassen en staged sturen -----------------

st.divider()
st.header("Profiel aanpassen en staged sturen")
st.caption(
    "Kies per rij een bron: 'Huidig' (afwijzen — geen wijziging), 'Voorstel' "
    "(autotune's aanbeveling accepteren), of 'Aangepast' (zelf een waarde "
    "intypen in de laatste kolom, stappen van 0.01)."
)

SOURCE_LABELS = {"Huidig": "current", "Voorstel": "suggested", "Aangepast": "custom"}
BRON_OPTIONS = list(SOURCE_LABELS.keys())


def _initial_rows(compare_rows: list[dict]) -> list[dict]:
    """Startpunt voor een bewerkbare grid: accepteer het voorstel als er een
    is; een slot dat alleen in het huidige profiel bestaat (geen voorstel)
    start bij 'Huidig' — er valt dan niets te accepteren.
    """
    rows = []
    for row in compare_rows:
        if row["proposed"] is None:
            bron, waarde = "Huidig", row["current"]
        else:
            bron, waarde = "Voorstel", row["proposed"]
        rows.append({**row, "bron": bron, "waarde": waarde})
    return rows


def _sync_grid_state(state_key: str, editor_key: str) -> None:
    """Verwerk edits sinds de vorige run, dan `waarde` forceren voor rijen
    die niet op 'Aangepast' staan.

    Twee edit-vormen zijn mogelijk uit `st.data_editor`'s `edited_rows`:
    een Bron-wijziging (waarde moet de nieuwe bron volgen) of een directe
    edit van de waarde-cel zelf (bron promoveert dan naar 'Aangepast').
    Deze route bewust gekozen boven "waarde-kolom disabled tenzij bron ==
    custom" uit het oorspronkelijke ontwerp
    (design-profile-tuning.md §4.2): `st.column_config` disabled is altijd
    kolom-breed, nooit rij-conditioneel, dus dat was niet bouwbaar zoals
    beschreven — deze sync geeft hetzelfde functionele resultaat
    (afwijzen/accepteren/aanpassen) via een pad dat Streamlit wél
    ondersteunt. Geverifieerd met een AppTest-probe vóór het bouwen van
    deze functie (per-rij Bron-edit en directe waarde-edit gedragen zich
    beide zoals hier beschreven).
    """
    if editor_key in st.session_state:
        for row_idx, changes in st.session_state[editor_key]["edited_rows"].items():
            row = st.session_state[state_key][int(row_idx)]
            if "waarde" in changes and "bron" not in changes:
                row["waarde"] = changes["waarde"]
                row["bron"] = "Aangepast"
            else:
                row.update(changes)

    for row in st.session_state[state_key]:
        if row["bron"] == "Huidig":
            row["waarde"] = row["current"]
        elif row["bron"] == "Voorstel":
            row["waarde"] = row["proposed"]


def _render_decision_grid(
    state_key: str,
    initial_rows: list[dict],
    unit: str,
    *,
    show_time: bool = True,
    absolute_jump_threshold: float | None = None,
    decimals: int = 3,
) -> list[dict]:
    """Render een bewerkbare grid; geef de (ge-synchroniseerde) rijen terug
    voor gebruik in de uiteindelijke beslissingen.

    Elke rij krijgt een `large_jump`-vlag (FR8), berekend tegen de
    *daadwerkelijk gekozen* waarde (niet blindweg het ruwe voorstel) — een
    afgewezen rij (`bron == "Huidig"`, dus `waarde == current`) is dus nooit
    gevlagd, en een wild getypt 'Aangepast'-getal juist wél, ook als het
    toevallig dicht bij het voorstel ligt. Uitgevoerd als een losstaande,
    uitgeschakelde kolom in plaats van rij-kleuring, omdat `st.data_editor`
    geen per-rij styling ondersteunt (alleen per-kolom).
    """
    editor_key = f"{state_key}_editor"
    if state_key not in st.session_state:
        st.session_state[state_key] = initial_rows

    _sync_grid_state(state_key, editor_key)

    for row in st.session_state[state_key]:
        row["large_jump"] = is_large_jump(row["current"], row["waarde"], absolute_threshold=absolute_jump_threshold)

    column_order = (["time"] if show_time else []) + ["current", "proposed", "large_jump", "bron", "waarde"]
    number_format = f"%.{decimals}f"
    st.data_editor(
        st.session_state[state_key],
        column_config={
            "time": st.column_config.TextColumn("Tijd", disabled=True),
            "current": st.column_config.NumberColumn(f"Huidig ({unit})", disabled=True, format=number_format),
            "proposed": st.column_config.NumberColumn(f"Voorstel ({unit})", disabled=True, format=number_format),
            "large_jump": st.column_config.CheckboxColumn("Grote sprong", disabled=True),
            "bron": st.column_config.SelectboxColumn("Bron", options=BRON_OPTIONS, required=True),
            "waarde": st.column_config.NumberColumn("Definitieve waarde", step=0.01, format=number_format),
        },
        column_order=column_order,
        hide_index=True,
        key=editor_key,
    )
    return st.session_state[state_key]


def _rows_to_decisions(rows: list[dict]) -> dict[str, dict]:
    return {row["time"]: {"source": SOURCE_LABELS[row["bron"]], "value": row["waarde"]} for row in rows}


def _scalar_decision(rows: list[dict]) -> dict:
    row = rows[0]
    return {"source": SOURCE_LABELS[row["bron"]], "value": row["waarde"]}


st.subheader("Basaalschema")
basal_rows = _render_decision_grid(
    f"stage_basal_{job_id}",
    _initial_rows(compare_basal(current, proposed)),
    "U/uur",
    absolute_jump_threshold=0.1,  # per design-profile-tuning.md §4.2: 20% relatief of 0.1 U/uur, de strengste van de twee
)

st.subheader("ISF-schema")
isf_rows = _render_decision_grid(
    f"stage_isf_{job_id}", _initial_rows(compare_isf(current, proposed)), "mg/dL/U", decimals=1
)

st.subheader("Koolhydraatratio en DIA")
col1, col2 = st.columns(2)
with col1:
    carb_ratio_rows = _render_decision_grid(
        f"stage_carb_ratio_{job_id}",
        _initial_rows([{**compare_carb_ratio(current, proposed), "time": ""}]),
        "g/U",
        show_time=False,
    )
with col2:
    dia_rows = _render_decision_grid(
        f"stage_dia_{job_id}",
        _initial_rows([{**compare_dia(current, proposed), "time": ""}]),
        "uur",
        show_time=False,
    )

if any(row["large_jump"] for row in [*basal_rows, *isf_rows, *carb_ratio_rows, *dia_rows]):
    st.warning(
        "Een of meer geaccepteerde/aangepaste waarden wijken ongebruikelijk sterk af van het huidige "
        "profiel (gemarkeerd met 'Grote sprong'). Controleer deze extra goed voordat je staged."
    )

st.divider()
label = st.text_input(
    "Label voor deze staging (optioneel)",
    help="Alleen voor je eigen overzicht op de Geschiedenis-pagina — Nightscout zelf noemt het "
    "gestagede profiel altijd 'OpenAPS Autosync', dit label verandert dat niet.",
)
confirmed = st.checkbox("Ik heb de bovenstaande waarden gecontroleerd en wil dit profiel staged sturen naar Nightscout.")
switch = st.checkbox(
    "Ook direct activeren in AndroidAPS (Profile Switch-treatment aanmaken)",
    help="Zonder dit vinkje wordt het profiel alleen klaargezet in Nightscout; activeren blijft dan een handmatige stap in AAPS.",
)

if st.button("Stage naar Nightscout", type="primary", disabled=not confirmed):
    decisions = {
        "basalprofile": _rows_to_decisions(basal_rows),
        "isfProfile": _rows_to_decisions(isf_rows),
        "carb_ratio": _scalar_decision(carb_ratio_rows),
        "dia": _scalar_decision(dia_rows),
    }
    merged = merge_profile(current, proposed, decisions)
    try:
        result = stage_analysis(job_id, merged, switch=switch, decisions=decisions, label=label or None)
    except AutotuneServiceError as exc:
        st.error(str(exc))
    else:
        st.success(f"Gestaged naar Nightscout. {result.get('output') or ''}".strip())
