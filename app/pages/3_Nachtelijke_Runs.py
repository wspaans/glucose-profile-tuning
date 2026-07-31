"""
Pagina 3: nachtelijke runs (FR9) — elke nacht om 04:00 (Europe/Amsterdam)
draait autotune-service automatisch een analyse op het actieve profiel (zie
docs/design-profile-tuning.md §3.4). Deze pagina toont die runs, nieuwste
eerst; een mislukte run toont zijn `error_message` inline (FR9-acceptatie:
"when the analysis failed a reason for failure must be shown"), en een
voltooide run heeft dezelfde downstream opties als een handmatige analyse
(FR4/FR5/FR6) via doorklikken naar pagina 2 — precies zoals een handmatige
run dat ook doet, via dezelfde `st.session_state["current_job_id"]`-sleutel.
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()

import streamlit as st

from auth import require_auth
from service_client import AutotuneServiceError, list_analyses

st.set_page_config(page_title="Autotune profieladvies — Nachtelijke runs", page_icon="🩸", layout="wide")
require_auth()

st.title("Nachtelijke runs")
st.caption("Elke nacht om 04:00 draait automatisch een analyse op het actieve profiel.")

STATUS_LABELS = {"pending": "Wachtend", "running": "Bezig", "done": "Voltooid", "failed": "Mislukt"}
ACTIVE_STATUSES = ("pending", "running")

try:
    runs = list_analyses(trigger="nightly")
except AutotuneServiceError as exc:
    st.error(str(exc))
    st.stop()

if not runs:
    st.info("Nog geen nachtelijke runs uitgevoerd.")
    st.stop()

for run in runs:
    requested = run["requested_at"][:16].replace("T", " ")
    with st.container(border=True):
        col1, col2 = st.columns([4, 1])
        with col1:
            st.markdown(f"**{requested}** — {STATUS_LABELS.get(run['status'], run['status'])}")
            caption = f"{run['days']} dagen"
            if run.get("staged_at"):
                caption += f" · staged op {run['staged_at'][:16].replace('T', ' ')}"
                caption += " (met activering)" if run.get("switched") else " (zonder activering)"
            st.caption(caption)
            if run["status"] == "failed":
                st.error(run.get("error_message") or "Onbekende fout.")
        with col2:
            if run["status"] == "done":
                if st.button("Bekijken", key=f"view_{run['id']}"):
                    st.session_state["current_job_id"] = run["id"]
                    st.switch_page("pages/2_Overzicht_Resultaat.py")
            elif run["status"] in ACTIVE_STATUSES:
                st.caption("Loopt nog...")
