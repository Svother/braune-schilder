# CLAUDE.md

Arbeitsanweisung für KI-Assistenten in diesem Repo.

## Ziel

Interaktive Deutschlandkarte der touristischen Unterrichtungstafeln (braune Schilder, Zeichen 386.3 StVO) an deutschen Autobahnen.

- Jede Tafel ist ein klickbarer Punkt am **Schildstandort**.
- Ist das beworbene Ziel eindeutig verortbar (Wikidata-Koordinate), erscheint es als zweiter Punkt in eigener Farbe. Das Popup der Tafel verweist darauf.
- Popup: Tafeltext, Autobahn, Kilometer, Richtung, Erklärtext (gekürzte Wikipedia-Einleitung), Link zur Sehenswürdigkeit, Link "In Google Maps öffnen".
- Filter nach Kategorie, Autobahn und "nur UNESCO-Welterbe".
- Mobil gut bedienbar (Marker-Clustering).
- Kartenausschnitt auf Deutschland begrenzt.
- Hosting über GitHub Pages, kein Server.

## Struktur

```
index.html, app.js, style.css   Statische Webseite (Leaflet, OSM-Kacheln, kein Build-Schritt)
scripts/                        Python-Skripte zur Datenaufbereitung
data/signs.json                 Ergebnis, wird von der Webseite geladen
data/report.md                  Qualitätsbericht des letzten Datenlaufs
.github/workflows/              GitHub Actions: Datenlauf auf Knopfdruck
```

## Datenquellen und Koordinaten

1. **Tafeln:** de.wikipedia.org, "Liste der Unterrichtungstafeln in Deutschland an den Autobahnen A Nxx", abgerufen über die MediaWiki-API (`action=parse`, eigener User-Agent, Pausen zwischen Anfragen). Die API liefert das von Wikipedia gerenderte HTML mit aufgelösten Vorlagen, das robuster zu zerlegen ist als roher Wikitext. Kein Scraping der normalen Webseite.
2. **Schildstandort:** Die Listen enthalten keine Koordinaten, nur Kilometer und Fahrtrichtung. Die Kilometer folgen der amtlichen Betriebskilometrierung, die an Landesgrenzen springt. Stützpunkte sind deshalb die OSM-Kilometersteine (`highway=milestone`, `distance=*`), die dieselbe Zählung tragen. `scripts/locate.py` interpoliert zwischen zwei Steinen (bei großen Lücken entlang der Autobahngeometrie), wählt bei doppelten Kilometerwerten per Viterbi-Pfadsuche die zur Listenreihenfolge passende Variante und zählt am Ende erfasster Abschnitte vom letzten Stein weiter.
3. **Zielstandort, Kategorie, Website:** Wikidata über den in der Liste verlinkten Artikel.
4. **Erklärtext:** Einleitung des verlinkten Wikipedia-Artikels, gekürzt auf 2-3 Sätze.
5. **Foto:** Hauptbild des verlinkten Wikipedia-Artikels (`pageimages`), nur mit Urheber und Lizenz aus den Commons-Metadaten, keine SVG-Dateien. Bilder werden von upload.wikimedia.org eingebunden, nicht ins Repo kopiert.

Jede Tafel speichert `coord_source` und `coord_accuracy` (`interpoliert` bei Steinlücke bis 3 km, sonst `grob`, oder `keine`). Wikidata-Zielkoordinaten werden **nie** als Schildstandort verwendet.

## Kategorien

`burgen_schloesser`, `kirchen_kloester`, `historische_staedte`, `museen_gedenkstaetten`, `natur_landschaft`, `freizeit_tiere`, `technik_industrie`, `regionen_ferienstrassen`, `sonstiges`. UNESCO-Welterbe ist ein eigenes Flag (`unesco: true`), keine Kategorie.

## Konventionen

- Commit-Messages auf Deutsch, kleine Commits, ein Thema pro Commit.
- Texte auf der Seite auf Deutsch, mit Umlauten. Keine Geviertstriche.
- Python: nur Standardbibliothek plus `requests`. Skripte sind wiederholbar und schreiben nur nach `data/`.
- Quellenangaben für Wikipedia (CC BY-SA 4.0) und OpenStreetMap (ODbL) müssen auf der Seite sichtbar sein.
- Keine Bilder mit unklarer Lizenz. Jedes Foto zeigt Urheber und Lizenz.
- Der Repo-Eigentümer ist GitHub-Einsteiger: Jeden Schritt kurz erklären (was technisch passiert, wie man es früher ohne KI gemacht hätte).

## Vorgehen

Pilot mit A 7 und A 71. Ausbau auf alle Autobahnen erst nach Freigabe, als eigener Schritt.
