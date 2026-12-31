"""Schritt 1 der Datenaufbereitung: Wikipedia-Listen einlesen.

Holt die Listen der Unterrichtungstafeln über die MediaWiki-API
(action=parse, also das von Wikipedia selbst erzeugte HTML inklusive
aufgelöster Vorlagen) und zerlegt die Tabellen in einzelne Tafeln.

Ergebnis: data/raw/tafeln.json

Aufruf:
    python scripts/fetch_lists.py --autobahnen "A 7,A 71"
"""

import argparse
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

from wiki import WIKIPEDIA_API, api_get

LISTEN_TITEL = "Liste der Unterrichtungstafeln in Deutschland an den Autobahnen A {ziffer}xx"
ZIEL = Path(__file__).resolve().parent.parent / "data" / "raw" / "tafeln.json"

# Zeilen, die keine Tafel sind, sondern Orientierungspunkte in der Liste
MARKER_MUSTER = re.compile(
    r"Landesgrenze|Grenzübergang|Staatsgrenze|Autobahnkreuz|Autobahndreieck|"
    r"^Kreuz |^Dreieck |Anschlussstelle|Ende der Autobahn|Autobahnende",
    re.IGNORECASE,
)


def norm_autobahn(name):
    """'A7', 'A 7', 'BAB 7' -> 'A 7'."""
    nummer = re.search(r"\d+", name)
    return f"A {int(nummer.group())}" if nummer else name.strip()


class TabellenParser(HTMLParser):
    """Sammelt Überschriften und Tabellen aus dem Wikipedia-HTML.

    Ergebnis in self.tabellen: Liste von dicts mit
    {"abschnitt": str, "kopf": [str], "zeilen": [[zelle]]}.
    Eine Zelle ist {"zeilen": [str], "links": [str], "rowspan": int}.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tabellen = []
        self.abschnitt = ""
        self._ueberschrift = None
        self._tiefe = 0
        self._tabelle = None
        self._zeile = None
        self._zelle = None
        self._ist_kopf = False
        self._ignorieren = 0

    # Hilfen
    def _neue_textzeile(self):
        if self._zelle is not None and self._zelle["zeilen"][-1].strip():
            self._zelle["zeilen"].append("")

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("h2", "h3", "h4"):
            self._ueberschrift = ""
            return
        if tag in ("style", "script") or (
            tag in ("sup", "span") and "reference" in (attrs.get("class") or "")
        ):
            self._ignorieren += 1
            return
        if self._ignorieren:
            if tag in ("sup", "span"):
                self._ignorieren += 1
            return
        if tag == "table":
            self._tiefe += 1
            if self._tiefe == 1 and "wikitable" in (attrs.get("class") or ""):
                self._tabelle = {"abschnitt": self.abschnitt, "kopf": [], "zeilen": []}
            return
        if self._tabelle is None or self._tiefe != 1:
            return
        if tag == "tr":
            self._zeile = []
        elif tag in ("td", "th"):
            self._ist_kopf = tag == "th"
            try:
                rowspan = int(attrs.get("rowspan", 1))
            except ValueError:
                rowspan = 1
            self._zelle = {"zeilen": [""], "links": [], "rowspan": rowspan}
        elif tag == "br" or tag in ("p", "div", "li"):
            self._neue_textzeile()
        elif tag == "a" and self._zelle is not None:
            href = attrs.get("href") or ""
            klasse = attrs.get("class") or ""
            if href.startswith("/wiki/") and "new" not in klasse.split():
                titel = unquote(href[len("/wiki/"):].split("#")[0]).replace("_", " ")
                if ":" not in titel or titel.startswith("Liste "):
                    self._zelle["links"].append(titel)

    def handle_endtag(self, tag):
        if tag in ("h2", "h3", "h4") and self._ueberschrift is not None:
            text = re.sub(r"\[.*?\]", "", self._ueberschrift).strip()
            if text:
                self.abschnitt = text
            self._ueberschrift = None
            return
        if self._ignorieren:
            if tag in ("style", "script", "sup", "span"):
                self._ignorieren -= 1
            return
        if tag == "table":
            if self._tiefe == 1 and self._tabelle is not None:
                self.tabellen.append(self._tabelle)
                self._tabelle = None
            self._tiefe -= 1
            return
        if self._tabelle is None or self._tiefe != 1:
            return
        if tag in ("td", "th") and self._zelle is not None:
            self._zelle["zeilen"] = [
                re.sub(r"\s+", " ", z).strip() for z in self._zelle["zeilen"]
            ]
            self._zelle["zeilen"] = [z for z in self._zelle["zeilen"] if z]
            self._zelle["kopf"] = self._ist_kopf
            if self._zeile is not None:
                self._zeile.append(self._zelle)
            self._zelle = None
        elif tag == "tr" and self._zeile is not None:
            if self._zeile and all(z["kopf"] for z in self._zeile):
                if not self._tabelle["kopf"]:
                    self._tabelle["kopf"] = [" ".join(z["zeilen"]) for z in self._zeile]
            elif self._zeile:
                self._tabelle["zeilen"].append(self._zeile)
            self._zeile = None

    def handle_data(self, data):
        if self._ueberschrift is not None:
            self._ueberschrift += data
            return
        if self._ignorieren or self._zelle is None:
            return
        self._zelle["zeilen"][-1] += data


def rowspans_aufloesen(zeilen, spalten):
    """Füllt Zellen auf, die per rowspan aus einer Zeile darüber stammen."""
    offen = {}  # spaltenindex -> [zelle, verbleibende_zeilen]
    ergebnis = []
    for zeile in zeilen:
        neu = []
        quelle = iter(zeile)
        for i in range(spalten):
            if i in offen:
                zelle, rest = offen[i]
                neu.append(zelle)
                if rest <= 1:
                    del offen[i]
                else:
                    offen[i][1] = rest - 1
                continue
            zelle = next(quelle, None)
            if zelle is None:
                neu.append({"zeilen": [], "links": [], "rowspan": 1})
                continue
            neu.append(zelle)
            if zelle["rowspan"] > 1:
                offen[i] = [zelle, zelle["rowspan"] - 1]
        ergebnis.append(neu)
    return ergebnis


def km_lesen(text):
    """'175,5/7,5' -> (175.5, 7.5); '12,3' -> (12.3, None)."""
    werte = re.findall(r"-?\d+(?:[.,]\d+)?", text or "")
    zahlen = [float(w.replace(",", ".")) for w in werte]
    if not zahlen:
        return None, None
    return zahlen[0], (zahlen[1] if len(zahlen) > 1 else None)


def richtung_aus_kopf(kopf):
    """'Fahrtrichtung nach Süden' -> 'Süden'."""
    treffer = re.search(r"nach\s+(.+)$", kopf.strip())
    return treffer.group(1).strip() if treffer else kopf.strip()


def tabellen_zu_tafeln(tabellen, gewuenschte):
    tafeln = []
    for tabelle in tabellen:
        autobahn = norm_autobahn(tabelle["abschnitt"])
        if gewuenschte and autobahn not in gewuenschte:
            continue
        kopf = tabelle["kopf"]
        km_spalte = next((i for i, k in enumerate(kopf) if "ilometer" in k), None)
        if km_spalte is None:
            print(f"  Hinweis: Tabelle unter '{tabelle['abschnitt']}' ohne Kilometerspalte, übersprungen")
            continue
        zeilen = rowspans_aufloesen(tabelle["zeilen"], len(kopf))
        for nr, zeile in enumerate(zeilen):
            km_text = " ".join(zeile[km_spalte]["zeilen"])
            km, km_alt = km_lesen(km_text)
            for i, zelle in enumerate(zeile):
                if i == km_spalte or not zelle["zeilen"]:
                    continue
                text = zelle["zeilen"]
                volltext = " ".join(text)
                tafeln.append({
                    "id": f"{autobahn.replace(' ', '')}-{nr:04d}-{i}",
                    "autobahn": autobahn,
                    "richtung": richtung_aus_kopf(kopf[i]),
                    "km_text": km_text,
                    "km": km,
                    "km_alt": km_alt,
                    "text": text,
                    "links": zelle["links"],
                    "ist_marker": bool(MARKER_MUSTER.search(volltext)),
                    "zeile": nr,
                })
    return tafeln


def liste_holen(ziffer):
    titel = LISTEN_TITEL.format(ziffer=ziffer)
    daten = api_get(WIKIPEDIA_API, {
        "action": "parse",
        "page": titel,
        "prop": "text|revid",
        "redirects": "1",
        "disableeditsection": "1",
        "disabletoc": "1",
    })["parse"]
    return daten["title"], daten["revid"], daten["text"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--autobahnen", default="A 7,A 71",
                        help="Kommagetrennt, z. B. 'A 7,A 71'. Leer = alle.")
    args = parser.parse_args()
    gewuenschte = {norm_autobahn(a) for a in args.autobahnen.split(",") if a.strip()}

    ziffern = sorted({a.split()[1][0] for a in gewuenschte}) if gewuenschte else list("123456789")
    alle, quellen = [], []
    for ziffer in ziffern:
        titel, revid, html = liste_holen(ziffer)
        print(f"Gelesen: {titel} (Version {revid})")
        p = TabellenParser()
        p.feed(html)
        tafeln = tabellen_zu_tafeln(p.tabellen, gewuenschte)
        print(f"  {len(p.tabellen)} Tabellen, {len(tafeln)} Einträge übernommen")
        alle.extend(tafeln)
        quellen.append({"titel": titel, "revid": revid,
                        "url": f"https://de.wikipedia.org/w/index.php?oldid={revid}"})

    ZIEL.parent.mkdir(parents=True, exist_ok=True)
    ZIEL.write_text(json.dumps({"quellen": quellen, "tafeln": alle},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    for ab in sorted({t["autobahn"] for t in alle}):
        teil = [t for t in alle if t["autobahn"] == ab]
        marker = sum(t["ist_marker"] for t in teil)
        print(f"{ab}: {len(teil) - marker} Tafeln, {marker} Orientierungszeilen")
    print(f"Geschrieben: {ZIEL}")


if __name__ == "__main__":
    main()
