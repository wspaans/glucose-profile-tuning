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


def list_profiles() -> list[dict]:
    """Haal de Nightscout-profielen op, met detail (`GET /v1/profiles`).

    Backt FR3's profielkeuze-dropdown ("selecteer een huidig profiel om te
    tunen, live opgehaald uit Nightscout") **en** de live preview eronder
    ("de waarden van het gekozen profiel moeten onder de dropdown getoond
    worden") — de app zelf kent Nightscout niet, dit gaat via
    autotune-service's eigen passthrough (service/src/routes/profiles.js).

    Returns:
        Alfabetisch gesorteerd op naam; lege lijst als Nightscout (nog)
        geen profieldocument heeft. Elk element:
        `{"name", "dia", "units", "basal", "sens", "carbratio"}`, waarbij
        `basal`/`sens`/`carbratio` lijsten van `{"time", "value"}` zijn —
        de Nightscout-*eigen* profielvorm (niet de door autotune
        geconverteerde oref0-vorm die `profile_compare.py` gebruikt).

    Raises:
        AutotuneServiceError: bij ontbrekende configuratie, een netwerkfout,
            of een niet-200 respons (bv. 502 als autotune-service zelf
            Nightscout niet kon bereiken).
    """
    url = f"{_base_url()}/v1/profiles"
    try:
        response = requests.get(url, headers=_headers(), timeout=_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise AutotuneServiceError(f"Kon Nightscout-profielen niet ophalen: {exc}") from exc

    if response.status_code != 200:
        raise AutotuneServiceError(
            f"Onverwachte respons van autotune-service ({response.status_code}) "
            f"bij het ophalen van profielen: {response.text}"
        )
    return response.json()["profiles"]


def list_analyses(*, trigger: str | None = None, limit: int | None = None) -> list[dict]:
    """Haal de analysegeschiedenis op (`GET /v1/analyses`, backt FR7 en FR9).

    Beide pagina's die geschiedenis tonen (pages/3_Nachtelijke_Runs.py met
    `trigger="nightly"`, pages/4_Geschiedenis.py zonder filter) lezen
    dezelfde `analysis_runs`-tabel via dit ene endpoint — elk element heeft
    dezelfde vorm als `get_analysis()`'s enkele run (zie
    service/src/routes/analyses.js#serializeRun), inclusief `staged_at`/
    `switched`/`staging_decisions` voor FR7's audit-trail-weergave.

    Args:
        trigger: `"manual"` of `"nightly"` om te filteren; weggelaten
            betekent alle triggers.
        limit: maximum aantal rijen; weggelaten laat de service's eigen
            default (50) gelden.

    Returns:
        Nieuwste eerst (service-side gesorteerd op `requested_at DESC`).

    Raises:
        AutotuneServiceError: bij ontbrekende configuratie, een netwerkfout,
            of een niet-200 respons (bv. 400 bij een ongeldige
            `trigger`-waarde).
    """
    params: dict[str, object] = {}
    if trigger is not None:
        params["trigger"] = trigger
    if limit is not None:
        params["limit"] = limit

    url = f"{_base_url()}/v1/analyses"
    try:
        response = requests.get(url, headers=_headers(), params=params, timeout=_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise AutotuneServiceError(f"Kon analysegeschiedenis niet ophalen: {exc}") from exc

    if response.status_code != 200:
        raise AutotuneServiceError(
            f"Onverwachte respons van autotune-service ({response.status_code}) "
            f"bij het ophalen van de analysegeschiedenis: {response.text}"
        )
    return response.json()


def start_analysis(
    days: int,
    *,
    profile_name: str | None = None,
    autosens_min: float | None = None,
    autosens_max: float | None = None,
    insulin_type: str | None = None,
    min_5m_carb_impact: float | None = None,
    uam_as_basal: bool = False,
) -> str:
    """Start een handmatige analyse (`POST /v1/analyses`) en geef het run-id terug.

    Let op de veldnamen in de request body: camelCase (`profileName`,
    `autosensMin`, ...), niet snake_case — dat is wat
    service/src/routes/analyses.js#parseAnalysisRequest verwacht, bewust
    consistent met de rest van die JS-codebase (zie
    docs/reference/service.md). De respons van `get_analysis()` gebruikt
    juist wél snake_case sleutels, direct overgenomen van de
    `analysis_runs`-kolomnamen — deze asymmetrie zit dus al in de
    service's eigen API, niet iets wat deze client verzint.

    Args:
        days: aantal dagen historie om te analyseren.
        profile_name: naam van het Nightscout-profiel om vanuit te tunen;
            weggelaten betekent "het huidige standaardprofiel" (net als de
            onderliggende CLI, zie docs/design-profile-tuning.md §3.3).
        uam_as_basal: of UAM als basal geclassificeerd moet worden.
            Verplicht voor de onderliggende CLI, maar heeft hier een
            default (False) — zie service/src/routes/analyses.js.

    Returns:
        Het nieuwe run-id.

    Raises:
        AutotuneServiceError: bij ontbrekende configuratie, een netwerkfout,
            een 409 (er loopt al een analyse), of enige andere onverwachte
            respons (bv. 400 bij een validatiefout).
    """
    body: dict[str, object] = {"days": days, "uamAsBasal": uam_as_basal}
    if profile_name is not None:
        body["profileName"] = profile_name
    if autosens_min is not None:
        body["autosensMin"] = autosens_min
    if autosens_max is not None:
        body["autosensMax"] = autosens_max
    if insulin_type is not None:
        body["insulinType"] = insulin_type
    if min_5m_carb_impact is not None:
        body["min5mCarbImpact"] = min_5m_carb_impact

    url = f"{_base_url()}/v1/analyses"
    try:
        response = requests.post(url, json=body, headers=_headers(), timeout=_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise AutotuneServiceError(f"Kon geen analyse starten: {exc}") from exc

    if response.status_code == 409:
        raise AutotuneServiceError("Er loopt al een analyse. Wacht tot deze klaar is.")
    if response.status_code != 202:
        raise AutotuneServiceError(
            f"Onverwachte respons van autotune-service ({response.status_code}) "
            f"bij het starten van een analyse: {response.text}"
        )
    return response.json()["id"]


def get_analysis(job_id: str) -> dict:
    """Haal één analyse-run op (`GET /v1/analyses/{id}`).

    Args:
        job_id: het run-id, zoals teruggegeven door `start_analysis()`.

    Returns:
        De volledige run als dict — sleutels zijn de ruwe
        `analysis_runs`-kolomnamen (snake_case) plus `current_profile`/
        `proposed_profile`/`staged_profile`/`staging_decisions` als al
        geparste JSON (geen dubbel-geëncodeerde strings), zie
        service/src/routes/analyses.js#serializeRun.

    Raises:
        AutotuneServiceError: bij ontbrekende configuratie, een netwerkfout,
            een 404 (onbekend run-id), of enige andere onverwachte respons.
    """
    url = f"{_base_url()}/v1/analyses/{job_id}"
    try:
        response = requests.get(url, headers=_headers(), timeout=_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise AutotuneServiceError(f"Kon analyse {job_id} niet ophalen: {exc}") from exc

    if response.status_code == 404:
        raise AutotuneServiceError(f"Analyse {job_id} niet gevonden.")
    if response.status_code != 200:
        raise AutotuneServiceError(
            f"Onverwachte respons van autotune-service ({response.status_code}) "
            f"bij het ophalen van analyse {job_id}: {response.text}"
        )
    return response.json()


def stage_analysis(
    job_id: str, profile: dict, *, switch: bool = False, decisions: object = None, label: str | None = None
) -> dict:
    """Staged een samengevoegd profiel naar Nightscout (`POST /v1/analyses/{id}/stage`, FR6).

    Een langere timeout dan de overige calls: `oref0-upload-profile` doet
    zelf een paar Nightscout-round-trips (huidig profiel ophalen,
    profiel/switch posten), dus dit is geen simpele lokale operatie zoals
    `POST /v1/analyses` (dat alleen een databaserij aanmaakt en meteen
    terugkeert).

    Args:
        job_id: het run-id waar dit profiel bij hoort.
        profile: het samengevoegde oref0-vorm profiel — zie
            `merge_profile.merge_profile()`.
        switch: of ook meteen een Profile Switch-treatment moet worden
            aangemaakt (`--switch`), i.p.v. alleen het profiel klaarzetten.
        decisions: de per-slot accept/reject/custom-beslissingen, puur voor
            FR7's audit trail — de service valideert de inhoud hiervan niet.
        label: optioneel eigen label voor deze staging (Gitea issue #8),
            puur voor de Geschiedenis-pagina — komt nooit in Nightscout
            terecht, dat noemt het gestagede profiel altijd "OpenAPS
            Autosync" (zie design-profile-tuning.md §3.3).

    Returns:
        `{"id", "staged": True, "switched", "label", "output"}` — `output`
        is de (mogelijk lege) stdout/stderr-staart van
        `oref0-upload-profile`, bv. "Profile uploaded to Nightscout" of
        "Profiles match, no upload needed".

    Raises:
        AutotuneServiceError: bij ontbrekende configuratie, een netwerkfout,
            een 409 (de run is nog niet `done`), een 400
            (validatiefout op het profiel), of een 502 (`oref0-upload-profile`
            zelf faalde — het bericht bevat dan de eigen foutmelding van die
            tool).
    """
    body = {"profile": profile, "switch": switch, "decisions": decisions, "label": label}
    url = f"{_base_url()}/v1/analyses/{job_id}/stage"
    try:
        response = requests.post(url, json=body, headers=_headers(), timeout=60)
    except requests.RequestException as exc:
        raise AutotuneServiceError(f"Kon profiel niet staged: {exc}") from exc

    if response.status_code == 409:
        raise AutotuneServiceError(f"Analyse {job_id} kan niet staged worden: {response.json().get('error')}")
    if response.status_code != 200:
        raise AutotuneServiceError(
            f"Onverwachte respons van autotune-service ({response.status_code}) "
            f"bij het staged van analyse {job_id}: {response.text}"
        )
    return response.json()
