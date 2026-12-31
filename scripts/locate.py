"""Schritt 2 der Datenaufbereitung: Schildstandorte berechnen.

Die Wikipedia-Listen nennen pro Tafel nur Kilometer und Fahrtrichtung.
Die Kilometer folgen der amtlichen Betriebskilometrierung, die an
Landesgrenzen springt. Dieselbe Zählung steht auf den Kilometersteinen am
Straßenrand, die in OpenStreetMap als highway=milestone mit distance=...
erfasst sind. Diese Steine sind unsere Stützpunkte.

Vorgehen pro Tafel:
1. Zwei Kilometersteine suchen, zwischen denen der Kilometer der Tafel liegt
   und die räumlich zusammenpassen (gleicher Streckenabschnitt).
2. Gibt es mehrere passende Paare (z. B. km 27,8 in zwei Bundesländern),
   gewinnt das Paar, das am nächsten an den Nachbartafeln der Liste liegt.
3. Position zwischen den Steinen berechnen: bei kleinen Lücken linear, bei
   großen Lücken entlang der Autobahn (kürzester Weg im Straßennetz).
4. Gibt es nur auf einer Seite Steine (z. B. am Ende der erfassten
   Strecke), wird vom letzten Stein aus entlang der Autobahn weitergezählt.
5. Plausibilität: Liegt eine Tafel weit weg von ihren Nachbarn in der
   Liste, wird ihre Position verworfen.

Genauigkeit:
- interpoliert: Steine höchstens 3 km auseinander (typisch < 200 m Fehler)
- grob:         größere Lücke oder Weiterzählen über das Ende hinaus
- keine:        keine plausible Position gefunden

Eingabe:  data/raw/tafeln.json
Ergebnis: data/raw/positionen.json
OSM-Rohdaten werden in .cache/ zwischengespeichert (nicht im Repo).
"""

import heapq
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wiki import USER_AGENT  # noqa: E402

BASIS = Path(__file__).resolve().parent.parent
EINGABE = BASIS / "data" / "raw" / "tafeln.json"
ZIEL = BASIS / "data" / "raw" / "positionen.json"
CACHE = BASIS / ".cache"
OVERPASS = "https://overpass-api.de/api/interpreter"

LUECKE_GENAU_KM = 3.0       # bis hier gilt die Interpolation als genau
LUECKE_MAX_KM = 80.0        # größere Lücken werden nicht überbrückt
WEITERZAEHLEN_MAX_KM = 60.0 # maximal so weit über den letzten Stein hinaus
NACHBAR_MAX_KM = 40.0       # Weiterzählen: maximaler Abstand zur nächsten Nachbartafel

ABFRAGE = """
[out:json][timeout:900];
area["ISO3166-1"="DE"][admin_level=2]->.de;
rel[type=route][route=road][network="BAB"][ref="{ref}"](area.de)->.top;
(.top; rel(r.top);)->.rels;
way(r.rels)[highway=motorway]->.w;
node(around.w:40)[highway=milestone][distance]->.m;
.m out body;
.w out geom;
"""


# ---------- Geometrie ----------

def abstand_km(a, b):
    """Luftlinie zwischen zwei (lat, lon) in km."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(h))


def lotfusspunkt(p, a, b):
    """Nächster Punkt zu p auf der Strecke a-b (flache Näherung, lokal genau genug)."""
    k = math.cos(math.radians(p[0]))
    ax, ay, bx, by, px, py = a[1] * k, a[0], b[1] * k, b[0], p[1] * k, p[0]
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return (ay + t * dy, (ax + t * dx) / k)


class Strassennetz:
    """Autobahn als Graph aus OSM-Knoten, mit Raster für schnelle Nachbarsuche."""

    ZELLE = 0.02  # Grad, ca. 2 km

    def __init__(self, wege):
        self.pos = {}
        self.kanten = defaultdict(list)
        self.raster_knoten = defaultdict(list)
        self.raster_strecken = defaultdict(list)
        for weg in wege:
            ids, geo = weg.get("nodes", []), weg.get("geometry", [])
            if len(ids) != len(geo):
                continue
            for nid, g in zip(ids, geo):
                if nid not in self.pos:
                    self.pos[nid] = (g["lat"], g["lon"])
                    self.raster_knoten[self._zelle(self.pos[nid])].append(nid)
            for n1, n2 in zip(ids, ids[1:]):
                a, b = self.pos[n1], self.pos[n2]
                d = abstand_km(a, b)
                # Beide Richtungen erlaubt: wir messen nur Streckenlängen
                self.kanten[n1].append((n2, d))
                self.kanten[n2].append((n1, d))
                for z in {self._zelle(a), self._zelle(b)}:
                    self.raster_strecken[z].append((a, b))

    def _zelle(self, p):
        return (int(p[0] // self.ZELLE), int(p[1] // self.ZELLE))

    def _umgebung(self, p, raster):
        zi, zj = self._zelle(p)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                yield from raster.get((zi + di, zj + dj), ())

    def einrasten(self, p, max_km=1.0):
        bester, bester_d = p, max_km
        for a, b in self._umgebung(p, self.raster_strecken):
            q = lotfusspunkt(p, a, b)
            d = abstand_km(p, q)
            if d < bester_d:
                bester, bester_d = q, d
        return bester

    def naechster_knoten(self, p, max_km=1.0):
        bester, bester_d = None, max_km
        for nid in self._umgebung(p, self.raster_knoten):
            d = abstand_km(p, self.pos[nid])
            if d < bester_d:
                bester, bester_d = nid, d
        return bester

    def dijkstra(self, start, grenze_km, ziel=None):
        """Weglängen ab start bis grenze_km. Liefert (dist, vorgaenger)."""
        dist, vor = {start: 0.0}, {}
        heap = [(0.0, start)]
        while heap:
            d, n = heapq.heappop(heap)
            if d > dist.get(n, math.inf) or d > grenze_km:
                continue
            if n == ziel:
                break
            for m, w in self.kanten[n]:
                nd = d + w
                if nd < dist.get(m, math.inf):
                    dist[m], vor[m] = nd, n
                    heapq.heappush(heap, (nd, m))
        return dist, vor

    def punkt_auf_weg(self, vor, start, ziel, strecke_km):
        """Punkt im Abstand strecke_km ab start auf dem Weg start -> ziel."""
        weg = [ziel]
        while weg[-1] != start:
            weg.append(vor[weg[-1]])
        weg.reverse()
        rest = strecke_km
        for n1, n2 in zip(weg, weg[1:]):
            a, b = self.pos[n1], self.pos[n2]
            d = abstand_km(a, b)
            if rest <= d or n2 == ziel:
                t = 0.0 if d == 0 else min(1.0, rest / d)
                return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            rest -= d
        return self.pos[ziel]


# ---------- OSM laden ----------

def osm_laden(ref):
    CACHE.mkdir(exist_ok=True)
    datei = CACHE / f"osm_{ref.replace(' ', '')}.json"
    if datei.exists() and time.time() - datei.stat().st_mtime < 7 * 86400:
        return json.loads(datei.read_text(encoding="utf-8"))
    for versuch in range(4):
        antwort = requests.post(OVERPASS, data={"data": ABFRAGE.format(ref=ref)},
                                headers={"User-Agent": USER_AGENT}, timeout=1000)
        if antwort.status_code in (429, 503, 504):
            time.sleep(60 * (versuch + 1))
            continue
        antwort.raise_for_status()
        elemente = antwort.json()["elements"]
        datei.write_text(json.dumps(elemente), encoding="utf-8")
        time.sleep(10)
        return elemente
    raise RuntimeError(f"Overpass nicht erreichbar für {ref}")


def km_zahl(text):
    try:
        return float(str(text).strip().replace(",", ".").split()[0])
    except (ValueError, IndexError):
        return None


# ---------- Kandidaten ----------

def paar_kandidaten(km, steine):
    """Paare von Steinen links und rechts des Kilometers, räumlich plausibel.

    Pro Region (5 km) bleibt nur das Paar mit der kleinsten Lücke.
    """
    unten = sorted((s for s in steine if km - LUECKE_MAX_KM <= s["km"] <= km),
                   key=lambda s: -s["km"])
    oben = sorted((s for s in steine if km <= s["km"] <= km + LUECKE_MAX_KM),
                  key=lambda s: s["km"])
    paare = []
    for s1 in unten:
        for s2 in oben:
            luecke = s2["km"] - s1["km"]
            luft = abstand_km(s1["pos"], s2["pos"])
            if luecke == 0:
                if luft < 0.5:
                    paare.append((s1, s2, 0.0))
                    break
                continue
            # Gleicher Abschnitt: Luftlinie passt zur Kilometerdifferenz
            if 0.3 * luecke - 0.5 <= luft <= luecke + 0.5:
                paare.append((s1, s2, luecke))
                break
    paare.sort(key=lambda p: p[2])
    ergebnis = []
    for s1, s2, luecke in paare:
        t = 0.0 if luecke == 0 else (km - s1["km"]) / luecke
        naeherung = (s1["pos"][0] + t * (s2["pos"][0] - s1["pos"][0]),
                     s1["pos"][1] + t * (s2["pos"][1] - s1["pos"][1]))
        if all(abstand_km(naeherung, e["naeherung"]) > 5 for e in ergebnis):
            ergebnis.append({"art": "paar", "s1": s1, "s2": s2, "luecke": luecke,
                             "naeherung": naeherung})
    return ergebnis


def weiterzaehl_kandidaten(km, steine, netz):
    """Für Tafeln jenseits des letzten Steins: entlang der Autobahn weiterzählen."""
    nah = sorted((s for s in steine if abs(s["km"] - km) <= WEITERZAEHLEN_MAX_KM),
                 key=lambda s: abs(s["km"] - km))
    ergebnis = []
    for anker in nah:
        if any(abstand_km(anker["pos"], e["anker"]["pos"]) < 15 for e in ergebnis):
            continue
        # Zweiter Stein im gleichen Abschnitt zeigt die Zählrichtung
        zweiter = next((s for s in steine
                        if s is not anker and 0.5 <= abs(s["km"] - anker["km"]) <= 10
                        and abstand_km(s["pos"], anker["pos"]) <= abs(s["km"] - anker["km"]) + 0.5),
                       None)
        if zweiter is None:
            continue
        # Weiterzählen nur weg vom zweiten Stein, wenn km in diese Richtung liegt
        if (km - anker["km"]) * (zweiter["km"] - anker["km"]) > 0:
            continue
        start = netz.naechster_knoten(anker["pos"])
        if start is None:
            continue
        ziel_d = abs(km - anker["km"])
        dist, vor = netz.dijkstra(start, ziel_d + 1.0)
        passend = [n for n, d in dist.items() if abs(d - ziel_d) <= 0.5]
        if not passend:
            continue
        ende = max(passend, key=lambda n: abstand_km(netz.pos[n], zweiter["pos"]))
        if abstand_km(netz.pos[ende], zweiter["pos"]) <= abstand_km(anker["pos"], zweiter["pos"]):
            continue
        pos = netz.punkt_auf_weg(vor, start, ende, ziel_d)
        ergebnis.append({"art": "weiterzaehlen", "anker": anker, "luecke": ziel_d,
                         "naeherung": pos})
        if len(ergebnis) >= 3:
            break
    return ergebnis


def position_berechnen(kand, km, netz):
    """Genaue Position für einen gewählten Kandidaten."""
    if kand["art"] == "weiterzaehlen":
        return netz.einrasten(kand["naeherung"]), "grob"
    s1, s2, luecke = kand["s1"], kand["s2"], kand["luecke"]
    if luecke <= LUECKE_GENAU_KM:
        return netz.einrasten(kand["naeherung"]), "interpoliert"
    # Große Lücke: entlang der Autobahn interpolieren
    n1, n2 = netz.naechster_knoten(s1["pos"]), netz.naechster_knoten(s2["pos"])
    if n1 is not None and n2 is not None:
        dist, vor = netz.dijkstra(n1, luecke * 1.5 + 2, ziel=n2)
        if n2 in dist:
            anteil = (km - s1["km"]) / luecke
            return netz.punkt_auf_weg(vor, n1, n2, anteil * dist[n2]), "grob"
    return netz.einrasten(kand["naeherung"]), "grob"


# ---------- Verortung ----------

def nachbar_positionen(i, tafeln, gewaehlt):
    """Näherungspositionen der nächsten bereits verorteten Tafeln vor und nach i."""
    ergebnis = []
    for richtung in (-1, 1):
        j = i + richtung
        while 0 <= j < len(tafeln):
            if tafeln[j]["id"] in gewaehlt:
                ergebnis.append(gewaehlt[tafeln[j]["id"]]["naeherung"])
                break
            j += richtung
    return ergebnis


KOSTEN_KEINE = 30.0


def emission(kand):
    """Kosten eines Kandidaten: große Lücken sind unsicherer."""
    return 0.0 if kand["luecke"] <= LUECKE_GENAU_KM else 0.2 * kand["luecke"]


def uebergang(k1, km1, k2, km2):
    """Kosten zwischen zwei aufeinanderfolgenden Tafeln der Liste.

    Zwei Tafeln dürfen höchstens etwa so weit auseinander liegen, wie ihre
    Kilometerdifferenz sagt (plus Spielraum). Jeder Kilometer darüber kostet.
    """
    erlaubt = abs(km2 - km1) * 1.3 + 5
    return max(0.0, abstand_km(k1["naeherung"], k2["naeherung"]) - erlaubt)


def verorten(tafeln, steine, netz):
    """Wählt pro Tafel den Kandidaten, der am besten zur Reihenfolge der Liste passt.

    Technisch ein Viterbi-Verfahren: Es sucht über die ganze Liste die
    Kombination von Kandidaten mit den geringsten Gesamtkosten. So kann sich
    eine Gruppe falsch verorteter Tafeln nicht gegenseitig stützen.
    """
    mit_km = [t for t in tafeln if t["km"] is not None]
    optionen = [paar_kandidaten(t["km"], steine) + [None] for t in mit_km]
    kosten, zurueck = [], []
    for i, t in enumerate(mit_km):
        k_i, z_i = [], []
        for o in optionen[i]:
            eigen = KOSTEN_KEINE if o is None else emission(o)
            if i == 0:
                k_i.append(eigen)
                z_i.append(None)
                continue
            beste, beste_j = math.inf, None
            for j, vorher in enumerate(optionen[i - 1]):
                c = kosten[i - 1][j]
                if o is not None and vorher is not None:
                    c += uebergang(vorher, mit_km[i - 1]["km"], o, t["km"])
                if c < beste:
                    beste, beste_j = c, j
            k_i.append(beste + eigen)
            z_i.append(beste_j)
        kosten.append(k_i)
        zurueck.append(z_i)
    gewaehlt = {}
    if mit_km:
        j = min(range(len(kosten[-1])), key=lambda x: kosten[-1][x])
        for i in range(len(mit_km) - 1, -1, -1):
            if optionen[i][j] is not None:
                gewaehlt[mit_km[i]["id"]] = optionen[i][j]
            if zurueck[i][j] is not None:
                j = zurueck[i][j]
    return abschliessen(tafeln, steine, netz, gewaehlt)


def abschliessen(tafeln, steine, netz, gewaehlt):
    # 4. Weiterzählen für die übrigen Tafeln
    for i, t in enumerate(tafeln):
        if t["id"] in gewaehlt or t["km"] is None:
            continue
        optionen = weiterzaehl_kandidaten(t["km"], steine, netz)
        nachbarn = nachbar_positionen(i, tafeln, gewaehlt)
        optionen = [o for o in optionen
                    if not nachbarn
                    or min(abstand_km(o["naeherung"], n) for n in nachbarn) <= NACHBAR_MAX_KM]
        if optionen:
            if nachbarn:
                optionen.sort(key=lambda o: min(abstand_km(o["naeherung"], n) for n in nachbarn))
            gewaehlt[t["id"]] = optionen[0]

    # 5. Endgültige Positionen
    ergebnis = {}
    for t in tafeln:
        k = gewaehlt.get(t["id"])
        if k is None:
            grund = "ohne Kilometerangabe" if t["km"] is None else "keine plausible Position"
            ergebnis[t["id"]] = {"lat": None, "lon": None, "coord_source": None,
                                 "coord_accuracy": "keine", "grund": grund}
            continue
        pos, genau = position_berechnen(k, t["km"], netz)
        ergebnis[t["id"]] = {
            "lat": round(pos[0], 6), "lon": round(pos[1], 6),
            "coord_source": "osm_kilometersteine" if k["art"] == "paar" else "osm_weitergezaehlt",
            "coord_accuracy": genau,
            "stuetzpunkt_luecke_km": round(k["luecke"], 2),
        }
    return ergebnis


def main():
    daten = json.loads(EINGABE.read_text(encoding="utf-8"))
    tafeln = [t for t in daten["tafeln"] if not t["ist_marker"]]
    ergebnis = {}
    for ref in sorted({t["autobahn"] for t in tafeln}, key=lambda r: int(r.split()[1])):
        elemente = osm_laden(ref)
        steine = [{"km": km_zahl(e["tags"].get("distance")), "pos": (e["lat"], e["lon"])}
                  for e in elemente if e["type"] == "node"]
        steine = [s for s in steine if s["km"] is not None]
        netz = Strassennetz([e for e in elemente if e["type"] == "way"])
        teil = [t for t in tafeln if t["autobahn"] == ref]
        pos = verorten(teil, steine, netz)
        ergebnis.update(pos)
        zaehl = defaultdict(int)
        for p in pos.values():
            zaehl[p["coord_accuracy"]] += 1
        print(f"{ref}: {len(steine)} Kilometersteine, {len(netz.pos)} Straßenknoten, "
              f"{len(teil)} Tafeln -> {dict(zaehl)}")
    ZIEL.write_text(json.dumps(ergebnis, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Geschrieben: {ZIEL}")


if __name__ == "__main__":
    main()
