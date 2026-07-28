"""
Wachtwoord-gate voor de autotune-app, identiek van opzet aan
glucose-dashboard/auth.py (bewust gekopieerd, niet cross-repo geïmporteerd —
zie docs/design-profile-tuning.md §2, NFR1 vraagt om volledige isolatie
tussen de twee projecten).

Gebruikt een losse omgevingsvariabele (`AUTOTUNE_APP_PASSWORD_HASH`) zodat
het wachtwoord van deze app onafhankelijk is van dat van glucose-dashboard,
ook al draaien beide containers straks op dezelfde LXC (120).
"""

from __future__ import annotations

import hashlib
import os

import streamlit as st


def require_auth() -> None:
    """Blokkeer de pagina totdat het juiste wachtwoord is ingevoerd.

    Moet als eerste statement van elke pagina aangeroepen worden (app.py en
    elk bestand in pages/), omdat Streamlit iedere pagina als los script
    uitvoert en er dus geen gedeelde process-state is buiten
    `st.session_state`.

    Gedrag:
    - al geauthenticeerd in deze sessie (`st.session_state["authenticated"]`
      is True) -> direct terugkeren, geen UI getoond.
    - nog geen wachtwoord ingevoerd -> toon het invoerveld en stop de
      scriptuitvoering hier (Streamlit's `st.stop()`), zodat niets van de
      rest van de pagina alvast rendert.
    - fout wachtwoord -> foutmelding, stop.
    - juist wachtwoord -> sessie markeren als geauthenticeerd en herladen
      (`st.rerun()`) zodat de pagina in zijn geauthenticeerde vorm opnieuw
      uitgevoerd wordt.
    """
    if st.session_state.get("authenticated"):
        return

    st.title("Autotune profieladvies")
    password = st.text_input("Wachtwoord", type="password")

    if not password:
        st.stop()

    if verify_password(password, os.environ.get("AUTOTUNE_APP_PASSWORD_HASH", "")):
        st.session_state["authenticated"] = True
        st.rerun()

    st.error("Onjuist wachtwoord")
    st.stop()


def verify_password(password: str, expected_hash: str) -> bool:
    """Vergelijk een ingevoerd wachtwoord met de geconfigureerde sha256-hash.

    Args:
        password: de ruwe, door de gebruiker ingevoerde waarde.
        expected_hash: de geconfigureerde sha256-hexdigest
            (`AUTOTUNE_APP_PASSWORD_HASH`). Een lege string (niet
            geconfigureerd) levert altijd False op — dit voorkomt dat een
            vergeten configuratie per ongeluk iedereen doorlaat in plaats
            van iedereen te blokkeren.

    Returns:
        True als sha256(password) exact overeenkomt met expected_hash.
    """
    if not expected_hash:
        return False
    return hashlib.sha256(password.encode("utf-8")).hexdigest() == expected_hash
