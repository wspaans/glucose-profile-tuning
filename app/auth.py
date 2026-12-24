"""
Authentik ForwardAuth gebruikerscontext voor de autotune-app, identiek van opzet
aan glucose-dashboard/auth.py (bewust gekopieerd, niet cross-repo geïmporteerd —
zie docs/design-profile-tuning.md §2, NFR1 vraagt om volledige isolatie tussen
de twee projecten).

Authenticatie en toegangscontrole verlopen volledig via Traefik ForwardAuth +
Authentik (in-cluster ClusterIP, niet direct bereikbaar buiten Traefik).
Traefik stuurt na authenticatie de `X-authentik-*`-headers mee, die hier via
`st.context.headers` uitgelezen en in de zijbalk getoond worden.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import streamlit as st


@dataclass(frozen=True)
class ForwardedUser:
    """Ingelogde Authentik-gebruiker uit de doorgestuurde Traefik-headers."""

    name: str
    username: str
    email: str

    @property
    def display_name(self) -> str:
        """Meest leesbare naam voor weergave in de UI."""
        return self.name or self.username or self.email


def parse_forwarded_user(headers: Mapping[str, str]) -> ForwardedUser | None:
    """Lees Authentik ForwardAuth-headers (case-insensitive) uit een header-mapping."""
    lowered = {k.lower(): v.strip() for k, v in headers.items() if isinstance(v, str)}
    name = lowered.get("x-authentik-name", "")
    username = lowered.get("x-authentik-username", "")
    email = lowered.get("x-authentik-email", "")
    if not (name or username or email):
        return None
    return ForwardedUser(name=name, username=username, email=email)


def require_auth() -> ForwardedUser | None:  # pragma: no cover
    """Toon de via Authentik ForwardAuth ingelogde gebruiker in de zijbalk.

    Geen eigen wachtwoord-gate meer: toegang wordt afgedwongen door Traefik +
    Authentik. Bij lokaal draaien of AppTest zonder proxy-headers retourneert
    de functie `None` en blijft de pagina toegankelijk.
    """
    user = parse_forwarded_user(st.context.headers)
    if user is not None:
        details = f":material/account_circle: **{user.display_name}**"
        if user.email and user.email != user.display_name:
            details = f"{details}  \n{user.email}"
        st.sidebar.caption(f"{details}  \n[Uitloggen](/outpost.goauthentik.io/sign_out)")
        st.sidebar.divider()
    return user
