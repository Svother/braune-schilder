"""Schritt 3 der Datenaufbereitung: Ziele anreichern.

Für jeden Artikel, auf den eine Tafel verlinkt, werden geholt:
- aus Wikipedia: Einleitung (für den Erklärtext), Wikidata-ID und das
                 Hauptbild des Artikels samt Urheber und Lizenz (Wikimedia Commons)
- aus Wikidata:  Koordinate (P625), "ist ein(e)" (P31), offizielle Website
                 (P856) und Schutzstatus (P1435, für UNESCO-Welterbe)

Eingabe:  data/raw/tafeln.json
Ergebnis: data/raw/ziele.json (ein Eintrag pro Artikeltitel)
"""

import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wiki import WIKIDATA_API, WIKIPEDIA_API, api_get  # noqa: E402

BASIS = Path(__file__).resolve().parent.parent
EINGABE = BASIS / "data" / "raw" / "tafeln.json"
ZIEL = BASIS / "data" / "raw" / "ziele.json"
UNESCO_WELTERBE = "Q9259"


def stuecke(liste, groesse):
    for i in range(0, len(liste), groesse):
        yield liste[i:i + groesse]


def wikipedia_holen(titel):
    """Einleitung und Wikidata-ID für Artikeltitel (Weiterleitungen werden aufgelöst)."""
    ergebnis = {}
    for teil in stuecke(titel, 20):
        daten = api_get(WIKIPEDIA_API, {
            "action": "query", "titles": "|".join(teil), "redirects": "1",
            "prop": "extracts|pageprops|pageimages", "exintro": "1", "explaintext": "1",
            "exlimit": "20", "ppprop": "wikibase_item",
            "piprop": "thumbnail|name", "pithumbsize": "480", "pilimit": "20",
        })["query"]
        umleitung = {}
        for art in ("normalized", "redirects"):
            for u in daten.get(art, []):
                umleitung[u["to"]] = umleitung.get(u["from"], u["from"])
        for seite in daten.get("pages", []):
            if seite.get("missing"):
                continue
            ursprung = umleitung.get(seite["title"], seite["title"])
            # Ketten auflösen (normalized -> redirect)
            while ursprung in umleitung and umleitung[ursprung] != ursprung:
                ursprung = umleitung[ursprung]
            eintrag = {
                "artikel": seite["title"],
                "einleitung": seite.get("extract", ""),
                "wikidata": seite.get("pageprops", {}).get("wikibase_item"),
                "bild_datei": seite.get("pageimage"),
                "bild_url": seite.get("thumbnail", {}).get("source"),
            }
            ergebnis[ursprung] = eintrag
            ergebnis[seite["title"]] = eintrag
    return ergebnis


def ohne_html(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text or ""))).strip()


def bildrechte_holen(dateien):
    """Urheber und Lizenz je Bilddatei (über die Wikipedia-API, die Commons mit abfragt)."""
    ergebnis = {}
    for teil in stuecke(sorted(dateien), 40):
        daten = api_get(WIKIPEDIA_API, {
            "action": "query", "titles": "|".join("Datei:" + d for d in teil),
            "prop": "imageinfo", "iiprop": "extmetadata|url",
            "iiextmetadatafilter": "Artist|LicenseShortName|LicenseUrl|Credit",
        })["query"]
        for seite in daten.get("pages", []):
            info = (seite.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata", {})
            name = seite["title"].split(":", 1)[1]
            ergebnis[name.replace(" ", "_")] = {
                "urheber": ohne_html(meta.get("Artist", {}).get("value"))[:120],
                "lizenz": ohne_html(meta.get("LicenseShortName", {}).get("value")),
                "lizenz_url": meta.get("LicenseUrl", {}).get("value"),
                "seite": info.get("descriptionurl"),
            }
    return ergebnis


def wert(claim):
    return claim.get("mainsnak", {}).get("datavalue", {}).get("value")


def wikidata_holen(qids):
    entitaeten = {}
    for teil in stuecke(sorted(qids), 50):
        daten = api_get(WIKIDATA_API, {
            "action": "wbgetentities", "ids": "|".join(teil),
            "props": "claims|labels", "languages": "de",
        })
        entitaeten.update(daten.get("entities", {}))
    return entitaeten


def bild_eintrag(e, rechte):
    datei = e.get("bild_datei")
    if not datei or not e.get("bild_url") or datei.lower().endswith(".svg"):
        return None
    r = rechte.get(datei.replace(" ", "_"))
    if not r or not r["lizenz"] or not r["seite"]:
        return None  # Lizenz unklar: Bild wird nicht verwendet
    return {"url": e["bild_url"], **r}


def main():
    tafeln = json.loads(EINGABE.read_text(encoding="utf-8"))["tafeln"]
    titel = sorted({l for t in tafeln for l in t["links"]})
    print(f"{len(titel)} verlinkte Artikel")

    wp = wikipedia_holen(titel)
    qids = {e["wikidata"] for e in wp.values() if e["wikidata"]}
    wd = wikidata_holen(qids)

    # Bezeichnungen der "ist ein(e)"-Klassen, für die Kategoriezuordnung
    klassen = {wert(c)["id"] for e in wd.values()
               for c in e.get("claims", {}).get("P31", []) if wert(c)}
    klassen_wd = wikidata_holen(klassen)
    klassen_label = {q: e.get("labels", {}).get("de", {}).get("value", "")
                     for q, e in klassen_wd.items()}

    # Bilder: nur Fotos (keine SVG-Logos, Wappen, Karten) mit bekannter Lizenz
    dateien = {e["bild_datei"] for e in wp.values()
               if e.get("bild_datei") and not e["bild_datei"].lower().endswith(".svg")}
    rechte = bildrechte_holen(dateien)

    ziele = {}
    for t in titel:
        e = wp.get(t)
        if not e:
            ziele[t] = None
            continue
        ent = wd.get(e["wikidata"] or "", {})
        claims = ent.get("claims", {})
        koord = next((wert(c) for c in claims.get("P625", []) if wert(c)), None)
        p31 = [wert(c)["id"] for c in claims.get("P31", []) if wert(c)]
        website = next((wert(c) for c in claims.get("P856", []) if wert(c)), None)
        schutz = [wert(c)["id"] for c in claims.get("P1435", []) if wert(c)]
        ziele[t] = {
            "artikel": e["artikel"],
            "wikidata": e["wikidata"],
            "einleitung": e["einleitung"],
            "lat": koord["latitude"] if koord else None,
            "lon": koord["longitude"] if koord else None,
            "ist_ein": [klassen_label.get(q, q) for q in p31],
            "website": website,
            "unesco": UNESCO_WELTERBE in schutz,
            "bild": bild_eintrag(e, rechte),
        }
    ZIEL.write_text(json.dumps(ziele, ensure_ascii=False, indent=1), encoding="utf-8")
    gefunden = sum(1 for z in ziele.values() if z)
    mit_koord = sum(1 for z in ziele.values() if z and z["lat"] is not None)
    mit_bild = sum(1 for z in ziele.values() if z and z["bild"])
    print(f"Artikel gefunden: {gefunden}/{len(titel)}, mit Koordinate: {mit_koord}, "
          f"mit Bild: {mit_bild}")
    print(f"Geschrieben: {ZIEL}")


if __name__ == "__main__":
    main()
