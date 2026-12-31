"""Gemeinsame Hilfsfunktionen für den Zugriff auf Wikipedia und Wikidata.

Alle Anfragen laufen über die offizielle MediaWiki-API, mit eigenem
User-Agent und einer Pause zwischen den Anfragen (Regeln der Wikimedia
Foundation für automatisierte Zugriffe).
"""

import time

import requests

USER_AGENT = (
    "braune-schilder/0.1 (https://github.com/Svother/braune-schilder; "
    "privates Kartenprojekt)"
)
WIKIPEDIA_API = "https://de.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
PAUSE_SEKUNDEN = 1.0

_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT
_letzte_anfrage = 0.0


def api_get(url, params):
    """GET-Anfrage an eine MediaWiki-API mit Pause und Wiederholung."""
    global _letzte_anfrage
    params = {"format": "json", "formatversion": "2", **params}
    for versuch in range(4):
        warten = PAUSE_SEKUNDEN - (time.time() - _letzte_anfrage)
        if warten > 0:
            time.sleep(warten)
        _letzte_anfrage = time.time()
        antwort = _session.get(url, params=params, timeout=60)
        if antwort.status_code == 429 or antwort.status_code >= 500:
            time.sleep(5 * (versuch + 1))
            continue
        antwort.raise_for_status()
        daten = antwort.json()
        if "error" in daten:
            raise RuntimeError(f"API-Fehler: {daten['error']}")
        return daten
    raise RuntimeError(f"API nicht erreichbar nach mehreren Versuchen: {url}")
