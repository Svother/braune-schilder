"""Schritt 4 der Datenaufbereitung: alles zusammenführen.

Verbindet Tafeln, Positionen und Ziele zu data/signs.json (lädt die
Webseite) und schreibt den Qualitätsbericht data/report.md.
"""

import json
import math
import re
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import quote

BASIS = Path(__file__).resolve().parent.parent
RAW = BASIS / "data" / "raw"
ZIEL = BASIS / "data" / "signs.json"
BERICHT = BASIS / "data" / "report.md"

ZIEL_MAX_KM = 30  # Ziele weiter weg vom Schild gelten als unplausibel

KATEGORIEN = {
    "burgen_schloesser": "Burgen und Schlösser",
    "kirchen_kloester": "Kirchen und Klöster",
    "historische_staedte": "Historische Städte",
    "museen_gedenkstaetten": "Museen und Gedenkstätten",
    "natur_landschaft": "Natur und Landschaft",
    "freizeit_tiere": "Freizeit und Tiere",
    "technik_industrie": "Technik und Industriekultur",
    "regionen_ferienstrassen": "Regionen und Ferienstraßen",
    "sonstiges": "Sonstiges",
}

# Reihenfolge zählt: spezifische Kategorien zuerst
STICHWOERTER = [
    ("burgen_schloesser", r"burg|schloss|schloß|festung|palast|residenz|zitadelle|ruine"),
    ("kirchen_kloester", r"kirche|kloster|dom\b|münster|kapelle|abtei|basilika|kathedrale|"
                         r"krypta|stift|wallfahrt|synagoge|michaelis"),
    ("freizeit_tiere", r"zoo|tierpark|wildpark|freizeitpark|aquarium|therme|erlebnis|"
                       r"vogelpark|snow ?dome|barfußpark|spaßbad|schaumanufaktur|chocolaterie"),
    ("museen_gedenkstaetten", r"museum|gedenkstätte|denkmal|mahnmal|ausstellung|galerie|"
                              r"panorama|grenze 1945"),
    ("technik_industrie", r"bergbahn|bahn\b|eisenbahn|bergwerk|brücke|bergbau|mühle|"
                          r"industrie|talsperre|kraftwerk|sternwarte|modellbahn|erdöl|ps-speicher|"
                          r"saline|hütte|fabrik|werk\b|fagus"),
    ("natur_landschaft", r"naturpark|biosphären|nationalpark|gebirge|\bberg\b|see\b|tal\b|"
                         r"fluss|landschaft|naturschutz|wald|höhle|moor|heide|insel|geopark|"
                         r"nordsee|ostsee|küste|harz|rhön|seenplatte|förde|bergpark|landschaftspark|garten|ried"),
    ("historische_staedte", r"stadt|altstadt|stadtkern|fachwerk|kurort|gemeinde|ortsteil|"
                            r"dorf|\bbad\b|hansestadt|marktgemeinde"),
    ("regionen_ferienstrassen", r"region|landkreis|ferienstraße|straße der|route|weinland|"
                                r"weinbau|land\b|bergland|kulturlandschaft"),
]

# Diese Arten von Zielen haben keinen sinnvollen einzelnen Punkt
FLAECHEN = re.compile(r"naturpark|biosphären|nationalpark|gebirge|region|landkreis|fluss|"
                      r"meer|landschaft|bundesland|ferienstraße|weinbaugebiet|mittelgebirge|"
                      r"insel|seenplatte|förde|tal\b|bergland", re.IGNORECASE)


def abstand_km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(h))


def kategorie(ist_ein, text):
    for quelle in (" ".join(ist_ein), text):
        for schluessel, muster in STICHWOERTER:
            if re.search(muster, quelle, re.IGNORECASE):
                return schluessel
    return "sonstiges"


ABKUERZUNGEN = re.compile(r"(?:\b[A-ZÄÖÜa-zäöü]{1,3}|St|Jh|bzw|ca|Nr|Dr|Prof|gest|geb|evang|kath)\.$")


def kurztext(einleitung, max_saetze=3, max_zeichen=420):
    """Erste 2-3 Sätze der Wikipedia-Einleitung, ohne Klammer-Ballast."""
    text = re.sub(r"\s*\([^()]*\)", "", einleitung or "")
    text = re.sub(r"\s+", " ", text).strip()
    saetze, aktuell = [], ""
    for teil in re.split(r"(?<=[.!?])\s+", text):
        aktuell = f"{aktuell} {teil}".strip()
        if ABKUERZUNGEN.search(aktuell) or re.search(r"\d\.$", aktuell):
            continue  # Abkürzung oder Ordinalzahl, kein Satzende
        saetze.append(aktuell)
        aktuell = ""
        if len(saetze) >= max_saetze or len(" ".join(saetze)) >= max_zeichen * 0.7:
            break
    ergebnis = " ".join(saetze) or aktuell
    if len(ergebnis) > max_zeichen:
        ergebnis = ergebnis[:max_zeichen].rsplit(" ", 1)[0] + " …"
    return ergebnis


GENERISCHE_LINKS = {"UNESCO", "UNESCO-Welterbe", "Welterbe", "Deutschland",
                    "Biosphärenreservat", "Naturpark", "Nationalpark"}


def ziel_waehlen(t, ziele):
    """Wählt unter den Links einer Tafel den, der am besten zum Tafeltext passt.

    Allgemeine Links wie "UNESCO" werden übergangen. Sonst gewinnt der Link,
    dessen Wörter am häufigsten im Tafeltext vorkommen; bei Gleichstand der erste.
    """
    woerter = set(re.findall(r"\w{4,}", " ".join(t["text"]).lower()))
    beste, beste_wert = None, -1
    for link in t["links"]:
        daten = ziele.get(link)
        if not daten or link in GENERISCHE_LINKS or daten["artikel"] in GENERISCHE_LINKS:
            continue
        treffer = len(woerter & set(re.findall(r"\w{4,}", link.lower())))
        if treffer > beste_wert:
            beste, beste_wert = daten, treffer
    return beste


def wiki_url(artikel):
    return "https://de.wikipedia.org/wiki/" + quote(artikel.replace(" ", "_"))


def main():
    quelle = json.loads((RAW / "tafeln.json").read_text(encoding="utf-8"))
    positionen = json.loads((RAW / "positionen.json").read_text(encoding="utf-8"))
    ziele = json.loads((RAW / "ziele.json").read_text(encoding="utf-8"))

    tafeln = []
    for t in quelle["tafeln"]:
        if t["ist_marker"]:
            continue
        pos = positionen.get(t["id"], {})
        volltext = " ".join(t["text"])
        ziel_daten = ziel_waehlen(t, ziele)
        ist_ein = ziel_daten["ist_ein"] if ziel_daten else []
        kat = kategorie(ist_ein, volltext)

        ziel = None
        if ziel_daten:
            punkt = None
            if ziel_daten["lat"] is not None and pos.get("lat") is not None:
                flaeche = FLAECHEN.search(" ".join(ist_ein)) or kat == "regionen_ferienstrassen"
                nah = abstand_km((pos["lat"], pos["lon"]),
                                 (ziel_daten["lat"], ziel_daten["lon"])) <= ZIEL_MAX_KM
                if nah and not flaeche:
                    punkt = (round(ziel_daten["lat"], 6), round(ziel_daten["lon"], 6))
            gmaps_query = (f"{punkt[0]},{punkt[1]}" if punkt
                           else f"{ziel_daten['artikel']}")
            ziel = {
                "artikel": ziel_daten["artikel"],
                "wikipedia": wiki_url(ziel_daten["artikel"]),
                "website": ziel_daten["website"],
                "erklaerung": kurztext(ziel_daten["einleitung"]),
                "bild": ziel_daten.get("bild"),
                "lat": punkt[0] if punkt else None,
                "lon": punkt[1] if punkt else None,
                "google_maps": "https://www.google.com/maps/search/?api=1&query="
                               + quote(gmaps_query),
            }
        tafeln.append({
            "id": t["id"],
            "autobahn": t["autobahn"],
            "richtung": t["richtung"],
            "km": t["km"],
            "text": t["text"],
            "lat": pos.get("lat"),
            "lon": pos.get("lon"),
            "coord_source": pos.get("coord_source"),
            "coord_accuracy": pos.get("coord_accuracy", "keine"),
            "kategorie": kat,
            "unesco": bool(re.search(r"welterbe|weltkulturerbe|weltnaturerbe", volltext, re.IGNORECASE)
                           or (ziel_daten and ziel_daten["unesco"])),
            "ziel": ziel,
        })

    ergebnis = {
        "stand": date.today().isoformat(),
        "quellen": quelle["quellen"],
        "kategorien": KATEGORIEN,
        "tafeln": tafeln,
    }
    ZIEL.write_text(json.dumps(ergebnis, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")
    bericht_schreiben(tafeln)
    print(f"Geschrieben: {ZIEL} ({len(tafeln)} Tafeln)")


def bericht_schreiben(tafeln):
    zeilen = [f"# Qualitätsbericht Datenlauf {date.today().isoformat()}", ""]
    for ab in sorted({t["autobahn"] for t in tafeln}, key=lambda a: int(a.split()[1])):
        teil = [t for t in tafeln if t["autobahn"] == ab]
        genau = Counter(t["coord_accuracy"] for t in teil)
        kat = Counter(t["kategorie"] for t in teil)
        mit_ziel = sum(1 for t in teil if t["ziel"])
        mit_punkt = sum(1 for t in teil if t["ziel"] and t["ziel"]["lat"] is not None)
        mit_text = sum(1 for t in teil if t["ziel"] and t["ziel"]["erklaerung"])
        mit_bild = sum(1 for t in teil if t["ziel"] and t["ziel"].get("bild"))
        zeilen += [
            f"## {ab}", "",
            "| Kennzahl | Wert |", "|---|---|",
            f"| Tafeln | {len(teil)} |",
            f"| Position genau (interpoliert) | {genau['interpoliert']} |",
            f"| Position grob | {genau['grob']} |",
            f"| ohne Position | {genau['keine']} |",
            f"| mit Wikipedia-Artikel | {mit_ziel} |",
            f"| mit Erklärtext | {mit_text} |",
            f"| mit Zielpunkt auf der Karte | {mit_punkt} |",
            f"| mit Foto | {mit_bild} |",
            f"| UNESCO-Welterbe | {sum(t['unesco'] for t in teil)} |",
            "",
            "Kategorien: " + ", ".join(f"{KATEGORIEN[k]} {n}" for k, n in kat.most_common()),
            "",
        ]
        ohne = [t for t in teil if t["coord_accuracy"] == "keine"]
        if ohne:
            zeilen.append("Ohne Position: " + "; ".join(
                f"{' / '.join(t['text'])} (km {t['km']})" for t in ohne))
            zeilen.append("")
    if any(t["autobahn"] == "A 71" for t in tafeln):
        zeilen += ["## Abgleich", "",
                   "Thüringen meldete 2015 für die A 71 51 Tafeln (nur Thüringer Abschnitt, "
                   "Landtagsdrucksache 6/144). Die Wikipedia-Liste umfasst zusätzlich "
                   "Sachsen-Anhalt und Bayern.", ""]
    BERICHT.write_text("\n".join(zeilen), encoding="utf-8")


if __name__ == "__main__":
    main()
