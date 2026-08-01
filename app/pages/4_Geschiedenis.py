"""
Pagina 4: geschiedenis (FR7) — audit trail van alle analyses (handmatig en
nachtelijk), filterbaar op trigger/status, met staged/geactiveerd-status en
het optionele eigen label dat bij het staged is meegegeven (Gitea issue
#8) — puur voor eigen overzicht, dit label bestaat alleen hier en in
`analysis_runs.staged_label`, nooit in Nightscout zelf.

Dit *is* de audit trail (docs/design-profile-tuning.md §4.2, punt 5): elke
run en elke staging-beslissing staat al als rij in autotune-service's
database (`analysis_runs`, inclusief `staging_decisions_json`), dus deze
pagina voegt geen nieuwe opslag toe — alleen een filterbaar overzicht plus
doorklikken naar pagina 2 voor het volledige detail van één run.
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()

import streamlit as st

from auth import require_auth
from service_client import AutotuneServiceError, list_analyses

st.set_page_config(page_title="Autotune profieladvies — Geschiedenis", page_icon="🩸", layout="wide")
require_auth()

st.title("Geschiedenis")

TRIGGER_LABELS = {"manual": "Handmatig", "nightly": "Nachtelijk"}
STATUS_LABELS = {"pending": "Wachtend", "running": "Bezig", "done": "Voltooid", "failed": "Mislukt"}

try:
    runs = list_analyses(limit=200)
except AutotuneServiceError as exc:
    st.error(str(exc))
    st.stop()

if not runs:
    st.info("Nog geen analyses uitgevoerd.")
    st.stop()

col1, col2 = st.columns(2)
trigger_filter = col1.multiselect(
    "Trigger", list(TRIGGER_LABELS), default=list(TRIGGER_LABELS), format_func=lambda t: TRIGGER_LABELS[t]
)
status_filter = col2.multiselect(
    "Status", list(STATUS_LABELS), default=list(STATUS_LABELS), format_func=lambda s: STATUS_LABELS[s]
)

filtered = [r for r in runs if r["trigger_type"] in trigger_filter and r["status"] in status_filter]

if not filtered:
    st.info("Geen analyses gevonden voor deze filters.")
    st.stop()


def _staged_status(run: dict) -> str:
    if not run.get("staged_at"):
        return "—"
    return "Staged + geactiveerd" if run.get("switched") else "Staged"


rows = [
    {
        "Datum": run["requested_at"][:16].replace("T", " "),
        "Trigger": TRIGGER_LABELS.get(run["trigger_type"], run["trigger_type"]),
        "Status": STATUS_LABELS.get(run["status"], run["status"]),
        "Dagen": run["days"],
        "Staged": _staged_status(run),
        "Label": run.get("staged_label") or "—",
        "id": run["id"],
    }
    for run in filtered
]

st.dataframe(
    rows,
    column_order=["Datum", "Trigger", "Status", "Dagen", "Staged", "Label"],
    hide_index=True,
)

st.divider()
st.caption("Selecteer een run om te openen in het resultaatoverzicht:")
options = {f"{r['Datum']} — {r['Trigger']} ({r['Status']})": r["id"] for r in rows}
choice = st.selectbox("Run", list(options))
if st.button("Bekijken", type="primary"):
    st.session_state["current_job_id"] = options[choice]
    st.switch_page("pages/2_Overzicht_Resultaat.py")
