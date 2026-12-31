# Braune Schilder

Interaktive Deutschlandkarte der touristischen Unterrichtungstafeln (braune Schilder) an deutschen Autobahnen. Daten aus Wikipedia, Wikidata und OpenStreetMap.

**Status:** Pilot mit A 7 und A 71. Karte: https://svother.github.io/braune-schilder/

## Wie es funktioniert

1. Ein Python-Skript liest die Wikipedia-Listen der Unterrichtungstafeln.
2. Es berechnet aus Kilometer und Fahrtrichtung die ungefähre Position jedes Schilds.
3. Über Wikidata kommen Zielort, Kategorie und Erklärtext dazu.
4. Die Webseite zeigt alles auf einer Karte.

Der Datenlauf startet über GitHub Actions ("Actions" > "Daten aktualisieren" > "Run workflow").

## Quellen und Lizenzen

- Tafeldaten und Erklärtexte: [Wikipedia](https://de.wikipedia.org), Lizenz [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.de)
- Zielkoordinaten und Kategorien: [Wikidata](https://www.wikidata.org), CC0
- Karte und Autobahngeometrie: © [OpenStreetMap](https://www.openstreetmap.org/copyright)-Mitwirkende, ODbL

Siehe [LICENSE.md](LICENSE.md).
