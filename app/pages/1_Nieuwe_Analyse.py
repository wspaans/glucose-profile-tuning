"""
Pagina 1: nieuwe analyse starten (FR3).

Formulier voor dagen/profiel/geavanceerde opties -> `POST /v1/analyses` ->
poll `GET /v1/analyses/{id}` via een auto-verversende fragment tot de run
`done`/`failed` is. Zie docs/design-profile-tuning.md §4.2, punt 2.

Het gekozen run-id wordt in `st.session_state["current_job_id"]` gezet
zodra een analyse start; pagina 2 leest dezelfde sleutel om te weten welke
run getoond moet worden (gedeelde state tussen pagina's, geen widget-key).
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()

import streamlit as st

from auth import require_auth
from service_client import (
    AutotuneServiceError,
    get_analysis,
    list_profiles,
    start_analysis,
)

st.set_page_config(page_title="Autotune profieladvies — Nieuwe analyse", page_icon="🩸", layout="wide")
require_auth()

st.title("Nieuwe analyse")

ACTIVE_STATUSES = ("pending", "running")


def _reset() -> None:
    st.session_state.pop("current_job_id", None)


@st.fragment(run_every="5s")
def _poll(job_id: str) -> None:
    """Auto-verversend statusblok terwijl de analyse loopt.

    Roept bij een terminale status (`done`/`failed`) `st.rerun()` aan
    (standaard `scope="app"`) om terug te keren naar een volledige rerun —
    daar toont het script hieronder de einduitkomst in plaats van deze
    fragment opnieuw te tonen.
    """
    try:
        job = get_analysis(job_id)
    except AutotuneServiceError as exc:
        st.error(str(exc))
        return

    if job["status"] in ACTIVE_STATUSES:
        st.info(f"Analyse loopt... (status: {job['status']})")
        st.caption("Dit kan enkele minuten duren — oref0-autotune is niet instant.")
        return

    st.rerun()


def _render_profile_preview(profile: dict) -> None:
    """Live preview van het gekozen profiel, direct onder de dropdown.

    Buiten het formulier gehouden (zie `_render_form`'s docstring) zodat
    wisselen van profiel meteen deze preview bijwerkt, zonder op de
    formulier-submit te hoeven wachten.
    """
    dia = profile.get("dia", "?")
    units = profile.get("units", "?")
    st.caption(f"DIA: {dia} uur · eenheid: {units}")

    value_column = st.column_config.NumberColumn("Waarde", format="%.3f")
    time_column = st.column_config.TextColumn("Tijd")
    col1, col2, col3 = st.columns(3)
    with col1:
        st.caption("Basaal (U/uur)")
        st.dataframe(
            profile.get("basal") or [],
            column_config={"time": time_column, "value": value_column},
            column_order=["time", "value"],
            hide_index=True,
        )
    with col2:
        st.caption(f"ISF ({units})")
        st.dataframe(
            profile.get("sens") or [],
            column_config={"time": time_column, "value": value_column},
            column_order=["time", "value"],
            hide_index=True,
        )
    with col3:
        st.caption("Koolhydraatratio (g/U)")
        st.dataframe(
            profile.get("carbratio") or [],
            column_config={"time": time_column, "value": value_column},
            column_order=["time", "value"],
            hide_index=True,
        )


def _render_form() -> None:
    try:
        profiles = list_profiles()
    except AutotuneServiceError as exc:
        st.error(f"Kon Nightscout-profielen niet ophalen: {exc}")
        profiles = []
    profiles_by_name = {p["name"]: p for p in profiles}

    # The profile dropdown (+ its preview) is deliberately rendered *outside*
    # `st.form` below: a form only reruns on submit, so a selectbox inside it
    # couldn't drive a live preview — see developing-with-streamlit's guidance
    # on forms not fitting "inputs that depend on each other."
    profile_name = None
    if profiles_by_name:
        profile_choice = st.selectbox("Huidig profiel om vanuit te tunen", ["(standaardprofiel)", *profiles_by_name])
        if profile_choice != "(standaardprofiel)":
            profile_name = profile_choice
            _render_profile_preview(profiles_by_name[profile_choice])
    else:
        st.caption("Geen profielen opgehaald uit Nightscout — het standaardprofiel wordt gebruikt.")

    with st.form("nieuwe_analyse"):
        days = st.number_input("Aantal dagen historie", min_value=1, max_value=60, value=7, step=1)
        uam_as_basal = st.checkbox("UAM als basal classificeren", value=False)

        with st.expander("Geavanceerde opties"):
            col1, col2 = st.columns(2)
            autosens_min = col1.number_input("Autosens min", min_value=0.0, value=0.7, step=0.05, format="%.2f")
            autosens_max = col2.number_input("Autosens max", min_value=0.0, value=1.2, step=0.05, format="%.2f")
            insulin_type = st.selectbox("Insulinetype", ["rapid-acting", "ultra-rapid"])
            min_5m_carb_impact = st.number_input(
                "Minimale koolhydraatabsorptie per 5 min", min_value=0.0, value=8.0, step=0.5
            )

        submitted = st.form_submit_button("Analyse starten")

    if not submitted:
        return

    try:
        job_id = start_analysis(
            int(days),
            profile_name=profile_name,
            autosens_min=autosens_min,
            autosens_max=autosens_max,
            insulin_type=insulin_type,
            min_5m_carb_impact=min_5m_carb_impact,
            uam_as_basal=uam_as_basal,
        )
    except AutotuneServiceError as exc:
        st.error(str(exc))
        return

    st.session_state["current_job_id"] = job_id
    st.rerun()


job_id = st.session_state.get("current_job_id")

if job_id is None:
    _render_form()
else:
    try:
        job = get_analysis(job_id)
    except AutotuneServiceError as exc:
        st.error(str(exc))
        if st.button("Opnieuw proberen"):
            _reset()
            st.rerun()
    else:
        if job["status"] in ACTIVE_STATUSES:
            _poll(job_id)
        elif job["status"] == "done":
            st.success("Analyse voltooid.")
            with st.container(horizontal=True):
                if st.button("Bekijk resultaat", type="primary"):
                    st.switch_page("pages/2_Overzicht_Resultaat.py")
                if st.button("Nieuwe analyse starten"):
                    _reset()
                    st.rerun()
        else:  # failed
            st.error(f"Analyse mislukt: {job.get('error_message') or 'onbekende fout'}")
            if st.button("Opnieuw proberen"):
                _reset()
                st.rerun()
