"""
Landingspagina van de autotune-app.

Fase 0 (scaffold): alleen de wachtwoord-gate en een connectiviteitscheck
tegen autotune-service. De echte workflow (analyse starten, resultaten
bekijken, aanpassen, staged sturen) komt in latere fases als pages/*.py —
zie docs/design-profile-tuning.md §4.2 voor de volledige paginastructuur.
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()

import streamlit as st

from auth import require_auth
from service_client import check_health

st.set_page_config(page_title="Autotune profieladvies", page_icon="🩸", layout="wide")
require_auth()

st.title("Autotune profieladvies")
st.caption(
    "Begeleide oref0-autotune workflow: analyse aanvragen, oud vs. voorgesteld "
    "profiel bekijken, selectief aanpassen en staged naar Nightscout sturen."
)

if check_health():
    st.success("Verbonden met autotune-service.")
else:
    st.error(
        "Kan autotune-service niet bereiken. Controleer of de container op "
        "LXC 102 draait en of AUTOTUNE_SERVICE_URL/AUTOTUNE_SERVICE_API_KEY "
        "correct zijn ingesteld."
    )
