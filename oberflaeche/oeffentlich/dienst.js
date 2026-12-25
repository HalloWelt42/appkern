/*
 * Hintergrunddienst einer öffentlichen Seite (HELF-571): Sie startet auch ohne Netz. bauen.mjs setzt Projekt und Dateien
 * ein: Pfad unter der Startseite -> Prüfsumme des Inhalts.
 *
 * Dateien mit Prüfsumme im Namen (FEST) ändern sich nie und kommen zuerst aus dem Vorrat. Alles andere kommt aus dem
 * Netz, solange es zügig antwortet, sonst aus dem Vorrat. Was nicht in der Liste steht und nicht zur Seite gehört, bleibt unberührt.
 * Eine Seite an der Wurzel der Domain ist auch für die Projektseiten daneben angemeldet; deren Adressen lässt er durch.
 */
const PROJEKT = __PROJEKT__;
const DATEIEN = __DATEIEN__;
const FEST = __FEST__;

const VORRAT = `seite-${PROJEKT}`;
const WURZEL = new URL("./", self.location).pathname;
const START = "index.html";
const GLEICHZEITIG = 6;
/** So lange darf das Netz brauchen, bevor der Vorrat einspringt; draußen mit schwachem Empfang käme sonst lange nichts. */
const GEDULD_MS = 3000;

/** Dateien und Ordner der obersten Ebene, die zur Seite gehören */
const EIGENE = new Set(Object.keys(DATEIEN).map((pfad) => pfad.split("/")[0]));
const fremd = (pfad) => WURZEL === "/" && pfad !== "" && !EIGENE.has(pfad.split("/")[0]);

/** Ablageort im Vorrat: Die Prüfsumme gehört dazu, unveränderte Dateien bleiben über Fassungen hinweg liegen. */
const ort = (pfad) => `${WURZEL}${pfad}?v=${DATEIEN[pfad]}`;

self.addEventListener("install", (e) => e.waitUntil(fuellen()));
self.addEventListener("activate", (e) => e.waitUntil(aufraeumen().then(() => self.clients.claim())));

async function fuellen() {
  const vorrat = await caches.open(VORRAT);
  const offen = Object.keys(DATEIEN);
  const holen = async () => {
    for (let pfad = offen.pop(); pfad; pfad = offen.pop()) {
      if (await vorrat.match(ort(pfad))) continue;
      const antwort = await fetch(pfad === START ? WURZEL : WURZEL + pfad, { cache: "no-cache" });
      if (!antwort.ok) throw new Error(`${pfad}: ${antwort.status}`);
      await vorrat.put(ort(pfad), antwort);
    }
  };
  await Promise.all(Array.from({ length: GLEICHZEITIG }, holen));
}

/** Nimmt aus dem Vorrat, was es in dieser Fassung nicht mehr gibt. */
async function aufraeumen() {
  const vorrat = await caches.open(VORRAT);
  const gueltig = new Set(Object.keys(DATEIEN).map((pfad) => new URL(ort(pfad), self.location).href));
  for (const anfrage of await vorrat.keys()) if (!gueltig.has(anfrage.url)) await vorrat.delete(anfrage);
}

self.addEventListener("fetch", (e) => {
  const { pathname, origin } = new URL(e.request.url);
  if (e.request.method !== "GET" || origin !== self.location.origin || !pathname.startsWith(WURZEL)) return;
  const pfad = decodeURIComponent(pathname.slice(WURZEL.length));
  if (fremd(pfad)) return;
  if (e.request.mode === "navigate") e.respondWith(ausDemNetz(e.request, seiteZu(pfad)));
  else if (!(pfad in DATEIEN)) return;
  else if (FEST.includes(pfad)) e.respondWith(ausDemVorrat(e.request, pfad));
  else e.respondWith(ausDemNetz(e.request, pfad));
});

/** Welche Datei eine Adresse zeigt; Adressen, die nur die App kennt, zeigt die Startseite. */
function seiteZu(pfad) {
  const kandidaten = [pfad, `${pfad.replace(/\/$/, "")}/${START}`.replace(/^\//, ""), `${pfad}.html`];
  return kandidaten.find((k) => k in DATEIEN) ?? START;
}

async function ausDemNetz(anfrage, pfad) {
  const netz = fetch(anfrage);
  netz.catch(() => {});                // wird unten behandelt, auch wenn der Vorrat schneller war
  const geduld = new Promise((fertig) => setTimeout(fertig, GEDULD_MS, null));
  try {
    const antwort = await Promise.race([netz, geduld]);
    if (antwort) return antwort;
  } catch (fehler) {
    const da = await vorhanden(anfrage, pfad);
    if (da) return da;
    throw fehler;
  }
  return (await vorhanden(anfrage, pfad)) ?? netz;
}

async function ausDemVorrat(anfrage, pfad) {
  return (await vorhanden(anfrage, pfad)) ?? fetch(anfrage);
}

async function vorhanden(anfrage, pfad) {
  const antwort = await (await caches.open(VORRAT)).match(ort(pfad));
  if (!antwort) return undefined;
  const bereich = /^bytes=(\d+)-(\d*)$/.exec(anfrage.headers.get("range") ?? "");
  // neu verpackt: Sonst gälte die Adresse aus dem Vorrat, und Module verlören die Angaben an ihrer eigenen Adresse
  return bereich ? ausschnitt(antwort, bereich) : new Response(antwort.body, { headers: antwort.headers });
}

/** Ton fordert Safari in Stücken an und spielt ihn nur, wenn die Antwort auch ein Stück ist. */
async function ausschnitt(antwort, [, von, bis]) {
  const ganz = await antwort.blob();
  const anfang = Number(von), ende = Math.min(bis ? Number(bis) : Infinity, ganz.size - 1);
  if (anfang > ende) return new Response(null, { status: 416, headers: { "Content-Range": `bytes */${ganz.size}` } });
  return new Response(ganz.slice(anfang, ende + 1), {
    status: 206,
    headers: {
      "Content-Type": antwort.headers.get("Content-Type") ?? "",
      "Content-Range": `bytes ${anfang}-${ende}/${ganz.size}`,
      "Content-Length": String(ende - anfang + 1),
    },
  });
}
