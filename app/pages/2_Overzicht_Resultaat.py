"""
Pagina 2: overzicht resultaat (FR4) — alleen-lezen vergelijking van het
huidige profiel tegen het door autotune voorgestelde profiel, plus de ruwe
`autotune_recommendations.log` als onderliggende onderbouwing.

Toont de analyse uit `st.session_state["current_job_id"]` (gezet door
pagina 1). Staging (accepteren/aanpassen/naar Nightscout sturen, FR5/FR6/
FR8) komt in een latere fase — zie docs/design-profile-tuning.md §9.
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()

import streamlit as st

from auth import require_auth
from profile_compare import compare_basal, compare_carb_ratio, compare_dia, compare_isf
from service_client import AutotuneServiceError, get_analysis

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

dia = compare_dia(current, proposed)
col1, col2 = st.columns(2)
col1.metric("DIA — huidig", f"{dia['current']:.1f} uur")
col2.metric("DIA — voorstel", f"{dia['proposed']:.1f} uur")
if dia["changed"]:
    st.caption("DIA is gewijzigd t.o.v. het huidige profiel.")


def _render_schedule(title: str, rows: list[dict], unit: str) -> None:
    st.subheader(title)
    st.dataframe(
        rows,
        column_config={
            "time": st.column_config.TextColumn("Tijd"),
            "current": st.column_config.NumberColumn(f"Huidig ({unit})", format="%.3f"),
            "proposed": st.column_config.NumberColumn(f"Voorstel ({unit})", format="%.3f"),
            "changed": st.column_config.CheckboxColumn("Gewijzigd"),
        },
        column_order=["time", "current", "proposed", "changed"],
        hide_index=True,
    )


_render_schedule("Basaalschema", compare_basal(current, proposed), "U/uur")

isf_unit = current.get("out_units", "?")
_render_schedule("ISF-schema", compare_isf(current, proposed), isf_unit)
st.caption(
    "ISF-eenheid rechtstreeks overgenomen uit het profieldocument (`out_units`) — "
    "controleer bij het eerste gebruik of dit overeenkomt met wat de pomp toont."
)

_render_schedule("Koolhydraatratio-schema", compare_carb_ratio(current, proposed), "g/U")

with st.expander("Ruwe aanbevelingen (autotune_recommendations.log)"):
    st.text(job.get("recommendations_log") or "Geen log beschikbaar.")
