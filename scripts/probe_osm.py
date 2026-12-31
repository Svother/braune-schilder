"""Einmalige Analyse: Wie gut ist die Autobahn-Kilometrierung in OpenStreetMap erfasst?

Die Wikipedia-Listen nutzen die amtliche Betriebskilometrierung. Die springt
an Landesgrenzen (z. B. A 7: km 174,9 in Hamburg, danach km 27,8 in
Niedersachsen). Dieses Skript prüft, ob OSM genug Kilometersteine
(highway=milestone) und Anschlussstellen (highway=motorway_junction) hat,
um die Tafeln darüber zu verorten.

Ergebnis: data/raw/osm_probe.json
"""

import json
import sys
import time
from collections import Counter
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wiki import USER_AGENT  # noqa: E402

OVERPASS = "https://overpass-api.de/api/interpreter"
ZIEL = Path(__file__).resolve().parent.parent / "data" / "raw" / "osm_probe.json"

ABFRAGE = """
[out:json][timeout:600];
area["ISO3166-1"="DE"][admin_level=2]->.de;
rel[type=route][route=road][network="BAB"][ref="{ref}"](area.de)->.top;
(.top; rel(r.top);)->.rels;
way(r.rels)[highway~"motorway"]->.w;
(
  node(w.w)[highway=motorway_junction];
  node(around.w:40)[highway=milestone];
);
out body;
"""


def abfragen(ref):
    for versuch in range(3):
        antwort = requests.post(OVERPASS, data={"data": ABFRAGE.format(ref=ref)},
                                headers={"User-Agent": USER_AGENT}, timeout=700)
        if antwort.status_code in (429, 504):
            time.sleep(30 * (versuch + 1))
            continue
        antwort.raise_for_status()
        return antwort.json()["elements"]
    raise RuntimeError("Overpass nicht erreichbar")


def main():
    ergebnis = {}
    for ref in ["A 7", "A 71"]:
        elemente = abfragen(ref)
        steine = [e for e in elemente if e["tags"].get("highway") == "milestone"]
        knoten = [e for e in elemente if e["tags"].get("highway") == "motorway_junction"]
        schluessel = Counter(k for e in steine for k in e["tags"])
        werte = []
        for e in steine:
            for k in ("distance", "pk", "railway:position"):
                if k in e["tags"]:
                    werte.append(e["tags"][k])
                    break
        ergebnis[ref] = {
            "kilometersteine": len(steine),
            "anschlussstellen": len(knoten),
            "anschlussstellen_mit_ref": sum("ref" in e["tags"] for e in knoten),
            "schluessel_kilometersteine": schluessel.most_common(15),
            "beispiel_kilometersteine": steine[:15],
            "beispiel_anschlussstellen": knoten[:10],
            "kilometerwerte_stichprobe": werte[::max(1, len(werte) // 60)],
            "alle_kilometersteine": [
                {"lat": e["lat"], "lon": e["lon"], "tags": e["tags"]} for e in steine
            ],
        }
        print(f"{ref}: {len(steine)} Kilometersteine, {len(knoten)} Anschlussstellen")
        time.sleep(10)
    ZIEL.parent.mkdir(parents=True, exist_ok=True)
    ZIEL.write_text(json.dumps(ergebnis, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Geschrieben: {ZIEL}")


if __name__ == "__main__":
    main()
