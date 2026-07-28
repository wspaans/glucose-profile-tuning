"""
HTTP client voor autotune-service (de microservice op LXC 102).

Dit is de enige plek in de autotune-app die iets weet over hoe de
microservice bereikbaar is. Zoals vastgelegd in
docs/design-profile-tuning.md §2: deze app praat nooit rechtstreeks met
Nightscout en bevat geen Nightscout-credentials — alles gaat via deze
client naar autotune-service, dat op zijn beurt de enige houder is van het
schrijf-scoped Nightscout-token.

Elke functie hier volgt hetzelfde patroon als nightscout_client.py in
glucose-dashboard: een duidelijke, module-eigen exception
(`AutotuneServiceError`) in plaats van ruwe `requests`-exceptions laten
doorlekken naar de UI-laag, zodat pages/*.py consistent kan afvangen wat er
mis kan gaan zonder de requests-library te hoeven kennen.
"""

from __future__ import annotations

import os

import requests

_TIMEOUT_SECONDS = 10


class AutotuneServiceError(Exception):
    """Kon niet (correct) communiceren met autotune-service.

    Dekt zowel configuratieproblemen (ontbrekende env vars) als
    netwerk-/HTTP-fouten — de aanroeper hoeft maar één exception-type te
    vangen om elke faalmodus als nette foutmelding te tonen (vergelijk
    NightscoutConfigError in glucose-dashboard/nightscout_client.py).
    """


def _base_url() -> str:
    """Lees en valideer `AUTOTUNE_SERVICE_URL` uit de omgeving.

    Returns:
        De geconfigureerde basis-URL, zonder trailing slash.

    Raises:
        AutotuneServiceError: als de variabele ontbreekt — bewust vroeg en
            duidelijk falen in plaats van pas bij de eerste requests-call
            een cryptische connectiefout te tonen.
    """
    url = os.environ.get("AUTOTUNE_SERVICE_URL", "").strip()
    if not url:
        raise AutotuneServiceError(
            "AUTOTUNE_SERVICE_URL is niet geconfigureerd. Zie .env.example."
        )
    return url.rstrip("/")


def _headers() -> dict[str, str]:
    """Bouw de Authorization-header uit `AUTOTUNE_SERVICE_API_KEY`.

    Raises:
        AutotuneServiceError: als de API-key ontbreekt.
    """
    api_key = os.environ.get("AUTOTUNE_SERVICE_API_KEY", "").strip()
    if not api_key:
        raise AutotuneServiceError(
            "AUTOTUNE_SERVICE_API_KEY is niet geconfigureerd. Zie .env.example."
        )
    return {"Authorization": f"Bearer {api_key}"}


def check_health() -> bool:
    """Vraag `GET /healthz` op bij autotune-service.

    Gebruikt geen Authorization-header (die endpoint is bewust
    ongeauthenticeerd, zie service/src/routes/health.js) — alleen
    `AUTOTUNE_SERVICE_URL` hoeft dus geconfigureerd te zijn om deze functie
    zinvol te laten falen/slagen.

    Returns:
        True als de service met HTTP 200 en `{"status": "ok"}` antwoordt,
        anders False. Geeft bewust geen exception door bij een simpele
        "service is (nog) niet bereikbaar" — dat is voor een health-check
        een verwachte uitkomst, geen uitzonderlijke.

    Raises:
        AutotuneServiceError: alleen als `AUTOTUNE_SERVICE_URL` zelf
            ontbreekt (een configuratiefout, geen runtime-toestand).
    """
    url = f"{_base_url()}/healthz"
    try:
        response = requests.get(url, timeout=_TIMEOUT_SECONDS)
    except requests.RequestException:
        return False
    return response.status_code == 200 and response.json().get("status") == "ok"
