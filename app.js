/* Braune Schilder: Karte der touristischen Unterrichtungstafeln.
 * Lädt data/signs.json und zeigt Schilder (braun) und Zielorte (grün).
 * Kein Build-Schritt: reines JavaScript mit Leaflet und Leaflet.markercluster.
 */
(function () {
  "use strict";

  // Kartenausschnitt auf Deutschland begrenzen
  const DEUTSCHLAND = L.latLngBounds([47.2, 5.8], [55.1, 15.1]);
  const RAND = L.latLngBounds([46.6, 4.8], [55.6, 16.1]);

  const karte = L.map("karte", {
    preferCanvas: true,
    zoomControl: true,
    maxBounds: RAND,
    maxBoundsViscosity: 1.0,
    zoomSnap: 0.5,
  }).fitBounds(DEUTSCHLAND);

  // Weiter herauszoomen als "ganz Deutschland passt aufs Display" geht nicht
  function mindestZoom() {
    karte.setMinZoom(Math.max(4, karte.getBoundsZoom(DEUTSCHLAND, false) - 0.5));
  }
  mindestZoom();
  window.addEventListener("resize", mindestZoom);

  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution:
      '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · ' +
      'Daten: <a href="https://de.wikipedia.org">Wikipedia</a> (CC BY-SA), ' +
      '<a href="https://www.wikidata.org">Wikidata</a>',
  }).addTo(karte);

  const schildGruppe = L.markerClusterGroup({
    showCoverageOnHover: false,
    maxClusterRadius: 45,
    spiderfyOnMaxZoom: true,
    iconCreateFunction: (c) => {
      const n = c.getChildCount();
      const groesse = n < 10 ? 30 : n < 50 ? 36 : 42;
      return L.divIcon({
        html: String(n),
        className: "cluster",
        iconSize: [groesse, groesse],
      });
    },
  }).addTo(karte);
  const zielGruppe = L.layerGroup().addTo(karte);
  const verbindung = L.layerGroup().addTo(karte);

  const zustand = { autobahnen: new Set(), kategorien: new Set(), unesco: false, ziele: true, einfach: true };
  const doppelt = new Set(); // IDs der ausgeblendeten Gegenstücke
  let daten = null;

  // ---------- Hilfen ----------

  function esc(text) {
    return String(text ?? "").replace(/[&<>"']/g, (z) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[z]));
  }

  function kmText(km) {
    return km == null ? "ohne Kilometerangabe" : "km " + km.toLocaleString("de-DE", { minimumFractionDigits: 1 });
  }

  function schildIcon(t) {
    return L.divIcon({
      className: "schild-marker" + (t.coord_accuracy === "grob" ? " ungefaehr" : ""),
      iconSize: [14, 11],
    });
  }

  // ---------- Doppelte Schilder ----------
  // Viele Schilder stehen in beiden Fahrtrichtungen. Wir paaren sie und behalten
  // das Schild in Fahrtrichtung Norden (bei West-Ost-Autobahnen: Osten).

  const GEGENRICHTUNG = { "Süden": "Norden", "Westen": "Osten" };
  const DOPPEL_MAX_KM = 30;

  function textSchluessel(t) {
    return t.text.join(" ").toLowerCase().replace(/[^a-zäöüß0-9]+/g, "");
  }

  function abstandKm(a, b) {
    return L.latLng(a.lat, a.lon).distanceTo(L.latLng(b.lat, b.lon)) / 1000;
  }

  function doppelteErmitteln() {
    const behalten = daten.tafeln.filter((t) => Object.values(GEGENRICHTUNG).includes(t.richtung));
    const gepaart = new Set();
    for (const t of daten.tafeln) {
      const ziel = GEGENRICHTUNG[t.richtung];
      if (!ziel) continue;
      const kandidaten = behalten.filter((n) =>
        n.autobahn === t.autobahn && n.richtung === ziel && !gepaart.has(n.id) &&
        (textSchluessel(n) === textSchluessel(t) ||
         (n.ziel && t.ziel && n.ziel.artikel === t.ziel.artikel)));
      let bester = null, besterAbstand = Infinity;
      for (const n of kandidaten) {
        const d = (n.lat != null && t.lat != null) ? abstandKm(n, t)
          : (n.km != null && t.km != null ? Math.abs(n.km - t.km) : Infinity);
        if (d <= DOPPEL_MAX_KM && d < besterAbstand) { bester = n; besterAbstand = d; }
      }
      if (bester) {
        gepaart.add(bester.id);
        doppelt.add(t.id);
        bester.gegenstueck = t;
      }
    }
  }

  // ---------- Popups ----------

  function schildPopup(t) {
    const z = t.ziel;
    const zeilen = [];
    zeilen.push(`<div class="tafel">${t.text.map(esc).join("<br>")}</div>`);
    zeilen.push(`<p class="meta">${esc(t.autobahn)} · ${kmText(t.km)} · Richtung ${esc(t.richtung)}</p>`);
    if (zustand.einfach && t.gegenstueck) {
      const g = t.gegenstueck;
      zeilen.push(`<p class="meta">Steht auch in Richtung ${esc(g.richtung)} (${kmText(g.km)}).</p>`);
    }
    if (t.coord_accuracy === "grob") {
      zeilen.push('<p class="hinweis">Standort ungefähr berechnet, Abweichung von einigen Kilometern möglich.</p>');
    }
    if (z) {
      zeilen.push(bildHtml(z));
      if (z.erklaerung) {
        zeilen.push(`<p class="erklaerung">${esc(z.erklaerung)}</p>`);
        zeilen.push(`<p class="quelle">Text: <a href="${esc(z.wikipedia)}" target="_blank" rel="noopener">Wikipedia, „${esc(z.artikel)}“</a>, CC BY-SA 4.0</p>`);
      }
      const links = [];
      if (z.lat != null) links.push(`<button class="ziel-knopf" data-ziel="${esc(t.id)}">Ziel auf der Karte</button>`);
      links.push(`<a href="${esc(z.wikipedia)}" target="_blank" rel="noopener">Wikipedia</a>`);
      if (z.website) links.push(`<a href="${esc(z.website)}" target="_blank" rel="noopener">Website</a>`);
      links.push(`<a href="${esc(z.google_maps)}" target="_blank" rel="noopener">Google Maps</a>`);
      zeilen.push(`<div class="links">${links.join("")}</div>`);
    } else {
      zeilen.push('<p class="meta">Zu diesem Schild gibt es keinen verlinkten Wikipedia-Artikel.</p>');
    }
    return zeilen.join("");
  }

  // Popups nie höher als der sichtbare Kartenbereich, sonst rutschen sie unter die Kopfleiste
  function popupOptionen() {
    const hoehe = document.getElementById("karte").clientHeight;
    return {
      maxWidth: 320,
      maxHeight: Math.max(220, hoehe - 90),
      autoPanPaddingTopLeft: [10, 20],
      autoPanPaddingBottomRight: [10, 20],
    };
  }

  function bildHtml(z) {
    const b = z.bild;
    if (!b) return "";
    const lizenz = b.lizenz_url
      ? `<a href="${esc(b.lizenz_url)}" target="_blank" rel="noopener">${esc(b.lizenz)}</a>`
      : esc(b.lizenz);
    return `<figure class="foto"><img src="${esc(b.url)}" alt="${esc(z.artikel)}" loading="lazy">` +
      `<figcaption>Foto: <a href="${esc(b.seite)}" target="_blank" rel="noopener">${esc(b.urheber || "Wikimedia Commons")}</a>, ${lizenz}</figcaption></figure>`;
  }

  function zielPopup(z, tafeln) {
    const autobahnen = [...new Set(tafeln.map((t) => t.autobahn))].join(", ");
    return `<p><strong>${esc(z.artikel)}</strong></p>` + bildHtml(z) +
      (z.erklaerung ? `<p class="erklaerung">${esc(z.erklaerung)}</p>` : "") +
      `<p class="meta">Beworben auf ${tafeln.length} Schild${tafeln.length === 1 ? "" : "ern"} an der ${esc(autobahnen)}</p>` +
      `<div class="links"><a href="${esc(z.wikipedia)}" target="_blank" rel="noopener">Wikipedia</a>` +
      (z.website ? `<a href="${esc(z.website)}" target="_blank" rel="noopener">Website</a>` : "") +
      `<a href="${esc(z.google_maps)}" target="_blank" rel="noopener">Google Maps</a></div>`;
  }

  function verbindungZeigen(t) {
    verbindung.clearLayers();
    if (!t.ziel || t.ziel.lat == null) return;
    L.polyline([[t.lat, t.lon], [t.ziel.lat, t.ziel.lon]], {
      color: "#1f6b4f", weight: 2.5, dashArray: "6 6", interactive: false,
    }).addTo(verbindung);
  }

  // ---------- Filter ----------

  function passt(t) {
    return zustand.autobahnen.has(t.autobahn) &&
      zustand.kategorien.has(t.kategorie) &&
      (!zustand.unesco || t.unesco) &&
      (!zustand.einfach || !doppelt.has(t.id));
  }

  function zeichnen() {
    schildGruppe.clearLayers();
    zielGruppe.clearLayers();
    verbindung.clearLayers();
    const sichtbar = daten.tafeln.filter((t) => t.lat != null && passt(t));
    const marker = sichtbar.map((t) => {
      const m = L.marker([t.lat, t.lon], { icon: schildIcon(t), title: t.text.join(" ") });
      m.bindPopup(() => schildPopup(t), popupOptionen());
      m.on("popupopen", () => verbindungZeigen(t));
      m.on("popupclose", () => verbindung.clearLayers());
      m.tafel = t;
      return m;
    });
    schildGruppe.addLayers(marker);

    if (zustand.ziele) {
      const proZiel = new Map();
      for (const t of sichtbar) {
        if (!t.ziel || t.ziel.lat == null) continue;
        const schluessel = t.ziel.artikel;
        if (!proZiel.has(schluessel)) proZiel.set(schluessel, { ziel: t.ziel, tafeln: [] });
        proZiel.get(schluessel).tafeln.push(t);
      }
      for (const { ziel, tafeln } of proZiel.values()) {
        L.circleMarker([ziel.lat, ziel.lon], {
          radius: 6, color: "#fff", weight: 2, fillColor: "#1f6b4f", fillOpacity: 1,
        }).bindPopup(zielPopup(ziel, tafeln), popupOptionen()).addTo(zielGruppe);
      }
    }
    // Zahlen im Kategoriefilter: Schilder der gewählten Autobahnen, ohne ausgeblendete Doppelte
    const proKategorie = {};
    daten.tafeln.forEach((t) => {
      if (t.lat == null || !zustand.autobahnen.has(t.autobahn)) return;
      if (zustand.einfach && doppelt.has(t.id)) return;
      if (zustand.unesco && !t.unesco) return;
      proKategorie[t.kategorie] = (proKategorie[t.kategorie] || 0) + 1;
    });
    document.querySelectorAll("[data-kat]").forEach((el) => {
      el.textContent = proKategorie[el.dataset.kat] || 0;
    });

    // Gezählt werden nur Schilder mit Position, also die, die auf der Karte erscheinen können
    const gesamt = daten.tafeln.filter((t) => t.lat != null && (!zustand.einfach || !doppelt.has(t.id))).length;
    document.getElementById("zaehler").textContent =
      sichtbar.length === gesamt ? `${gesamt} Schilder` : `${sichtbar.length} von ${gesamt} Schildern`;
    const leer = document.querySelector(".leer");
    if (sichtbar.length === 0 && !leer) {
      document.body.insertAdjacentHTML("beforeend", '<div class="leer">Keine Schilder für diese Filter.</div>');
    } else if (sichtbar.length > 0 && leer) {
      leer.remove();
    }
  }

  function filterAufbauen() {
    const autobahnen = [...new Set(daten.tafeln.map((t) => t.autobahn))]
      .sort((a, b) => parseInt(a.slice(2)) - parseInt(b.slice(2)));
    const fa = document.getElementById("f-autobahn");
    fa.innerHTML = autobahnen.map((a) =>
      `<label class="chip"><input type="checkbox" value="${esc(a)}" checked>${esc(a)}</label>`).join("");
    autobahnen.forEach((a) => zustand.autobahnen.add(a));

    const vorhanden = new Set(daten.tafeln.map((t) => t.kategorie));
    const fk = document.getElementById("f-kategorie");
    fk.innerHTML = Object.entries(daten.kategorien)
      .filter(([k]) => vorhanden.has(k))
      .map(([k, name]) =>
        `<label><input type="checkbox" value="${esc(k)}" checked>${esc(name)}<span class="anzahl" data-kat="${esc(k)}"></span></label>`)
      .join("");
    Object.keys(daten.kategorien).forEach((k) => zustand.kategorien.add(k));

    fa.addEventListener("change", (e) => {
      e.target.checked ? zustand.autobahnen.add(e.target.value) : zustand.autobahnen.delete(e.target.value);
      zeichnen();
    });
    fk.addEventListener("change", (e) => {
      e.target.checked ? zustand.kategorien.add(e.target.value) : zustand.kategorien.delete(e.target.value);
      zeichnen();
    });
    document.getElementById("f-unesco").addEventListener("change", (e) => {
      zustand.unesco = e.target.checked; zeichnen();
    });
    document.getElementById("f-ziele").addEventListener("change", (e) => {
      zustand.ziele = e.target.checked; zeichnen();
    });
    document.getElementById("f-einfach").addEventListener("change", (e) => {
      zustand.einfach = e.target.checked; zeichnen();
    });
    document.getElementById("f-reset").addEventListener("click", () => {
      document.querySelectorAll("#filter input[type=checkbox]").forEach((i) => {
        i.checked = i.id !== "f-unesco";
      });
      autobahnen.forEach((a) => zustand.autobahnen.add(a));
      Object.keys(daten.kategorien).forEach((k) => zustand.kategorien.add(k));
      zustand.unesco = false; zustand.ziele = true; zustand.einfach = true;
      zeichnen();
    });
  }

  // ---------- Panels ----------

  function panelUmschalten(id, offen) {
    const panel = document.getElementById(id);
    const andere = id === "filter" ? "info" : "filter";
    if (offen === undefined) offen = panel.hidden;
    panel.hidden = !offen;
    if (offen) document.getElementById(andere).hidden = true;
    document.getElementById("btn-filter").setAttribute("aria-expanded", String(!document.getElementById("filter").hidden));
  }
  document.getElementById("btn-filter").addEventListener("click", () => panelUmschalten("filter"));
  document.getElementById("btn-info").addEventListener("click", () => panelUmschalten("info"));
  document.querySelectorAll("[data-schliesst]").forEach((b) =>
    b.addEventListener("click", () => panelUmschalten(b.dataset.schliesst, false)));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { panelUmschalten("filter", false); panelUmschalten("info", false); }
  });

  // "Ziel auf der Karte" im Schild-Popup
  karte.on("popupopen", (e) => {
    const knopf = e.popup.getElement().querySelector("[data-ziel]");
    if (!knopf) return;
    knopf.addEventListener("click", () => {
      const t = daten.tafeln.find((x) => x.id === knopf.dataset.ziel);
      if (!t) return;
      karte.closePopup();
      verbindungZeigen(t);
      karte.fitBounds(L.latLngBounds([[t.lat, t.lon], [t.ziel.lat, t.ziel.lon]]), {
        padding: [60, 60], maxZoom: 13,
      });
      L.popup(popupOptionen())
        .setLatLng([t.ziel.lat, t.ziel.lon])
        .setContent(zielPopup(t.ziel, [t]))
        .openOn(karte);
      verbindungZeigen(t);
    });
  });

  // ---------- Start ----------

  fetch("data/signs.json")
    .then((r) => {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then((json) => {
      daten = json;
      doppelteErmitteln();
      filterAufbauen();
      zeichnen();
      document.getElementById("stand").textContent =
        "Datenstand: " + new Date(daten.stand).toLocaleDateString("de-DE") +
        " · Wikipedia-Version: " + daten.quellen.map((q) => q.revid).join(", ");
    })
    .catch((fehler) => {
      document.getElementById("zaehler").textContent = "Daten konnten nicht geladen werden";
      console.error(fehler);
    });
})();
