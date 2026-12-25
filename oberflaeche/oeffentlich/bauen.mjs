// Stattet eine fertig gebaute öffentliche Seite aus (HELF-571), nach dem eigenen Bau des Projekts:
//   node bauen.mjs <ordner> --projekt Countdown [--name "Countdown"] [--dienst] [--ohne entwuerfe,mehr]
//
// legt oeffentlich/seite.js dazu und lädt sie in jeder HTML-Seite, ergänzt fehlende Angaben für die Vorschau beim Teilen
// (Titel, Beschreibung, Adresse, dazu vorschau.jpg, falls vorhanden) und schreibt mit --dienst den Hintergrunddienst für
// den Betrieb ohne Netz. --ohne lässt Unterordner ganz in Ruhe. Mehrfach laufen lassen ändert nichts mehr.
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

const QUELLE = dirname(fileURLToPath(import.meta.url));
const DOMAIN = "https://hallowelt42.github.io";
const SKRIPT = "oeffentlich/seite.js";
/** Ordner der Seite unter der Domain. Das Repo mit dem Namen der Domain liefert GitHub Pages an der Wurzel aus. @param {string} projekt */
const wurzelVon = (projekt) => (projekt.toLowerCase() === new URL(DOMAIN).host ? "/" : `/${projekt}/`);
const VORSCHAU = "vorschau.jpg";

// Vorrat für den Betrieb ohne Netz: was eine Seite zum Laufen braucht. Schriften in alten Formaten holt kein Browser, der
// Hintergrunddienste kennt; sehr große Dateien soll niemand ungefragt laden.
const VORRAT = /\.(html|js|mjs|css|wasm|woff2|json|webmanifest|svg|png|webp|jpg|ico|mp3|md|txt|bin)$/;
const VORRAT_GRENZE = 3_000_000;
const NIE_IM_VORRAT = new Set(["dienst.js", "404.html", "daten/sterne.json", VORSCHAU]);
const PRUEFSUMME_IM_NAMEN = /[-.][\w-]{8,}\.(js|css|wasm|woff2|svg|png|webp|jpg|mp3|json|bin)$/;
const GEBAUT = /^(assets|_app|_astro)\//;

/** @param {string} text */
const alsAttribut = (text) => text.replace(/&(?!\w+;|#)/g, "&amp;").replace(/"/g, "&quot;");

/** Alle Dateien unter der Wurzel mit Schrägstrichen, ohne die ausgenommenen Ordner. @param {string} wurzel @param {string[]} ohne */
function dateien(wurzel, ohne) {
  return readdirSync(wurzel, { recursive: true, withFileTypes: true })
    .filter((e) => e.isFile())
    .map((e) => relative(wurzel, join(e.parentPath, e.name)).split(sep).join("/"))
    .filter((d) => !ohne.some((o) => d.startsWith(`${o}/`)))
    .sort();
}

/** Angaben für die Vorschau beim Teilen, die der Seite noch fehlen. @param {string} html @param {string} adresse @param {string | null} bild */
function vorschauAngaben(html, adresse, bild) {
  const hat = (/** @type {string} */ name) => new RegExp(`<meta[^>]+(property|name)="${name}"`).test(html);
  const titel = html.match(/<title>([^<]*)<\/title>/)?.[1].trim();
  const beschreibung = html.match(/<meta[^>]+name="description"[^>]+content="([^"]*)"/)?.[1];
  const angaben = { "og:title": titel, "og:description": beschreibung, "og:type": "website", "og:url": adresse, "og:image": bild };
  const zeilen = Object.entries(angaben).filter(([n, w]) => w && !hat(n)).map(([n, w]) => `<meta property="${n}" content="${alsAttribut(String(w))}" />`);
  if (bild && !hat("twitter:card")) zeilen.push('<meta name="twitter:card" content="summary_large_image" />');
  return zeilen;
}

/** @param {{ ordner: string, projekt: string, name?: string, dienst?: boolean, ohne?: string[] }} wahl */
export function ausstatten({ ordner, projekt, name = projekt, dienst = false, ohne = [] }) {
  mkdirSync(join(ordner, dirname(SKRIPT)), { recursive: true });
  copyFileSync(join(QUELLE, "seite.js"), join(ordner, SKRIPT));

  const angaben = new URLSearchParams({ projekt, name, ...(dienst ? { dienst: "" } : {}) });
  const wurzel = wurzelVon(projekt);
  const laden = `<script type="module" src="${wurzel}${SKRIPT}?${alsAttribut(String(angaben))}"></script>`;
  const bild = existsSync(join(ordner, VORSCHAU)) ? `${DOMAIN}${wurzel}${VORSCHAU}` : null;
  const seiten = dateien(ordner, ohne).filter((d) => d.endsWith(".html"));
  for (const seite of seiten) {
    const datei = join(ordner, seite);
    const html = readFileSync(datei, "utf-8");
    if (html.includes(`${SKRIPT}?`)) continue;
    const adresse = `${DOMAIN}${wurzel}${seite === "404.html" ? "" : seite.replace(/(^|\/)index\.html$/, "$1")}`;
    const zeilen = [...vorschauAngaben(html, adresse, bild), laden];
    if (!html.includes("</head>")) throw new Error(`${seite}: kein </head>, die Ausstattung lässt sich nicht einsetzen`);
    writeFileSync(datei, html.replace("</head>", () => `${zeilen.map((z) => `  ${z}\n  `).join("")}</head>`));
  }
  if (dienst) dienstSchreiben(ordner, projekt, ohne);
  return seiten.length;
}

/** @param {string} ordner @param {string} projekt @param {string[]} ohne */
function dienstSchreiben(ordner, projekt, ohne) {
  /** @type {Record<string, string>} */
  const vorrat = {};
  for (const pfad of dateien(ordner, ohne)) {
    if (!VORRAT.test(pfad) || NIE_IM_VORRAT.has(pfad)) continue;
    const inhalt = readFileSync(join(ordner, pfad));
    if (inhalt.length <= VORRAT_GRENZE) vorrat[pfad] = createHash("sha256").update(inhalt).digest("hex").slice(0, 12);
  }
  const fest = Object.keys(vorrat).filter((d) => GEBAUT.test(d) && PRUEFSUMME_IM_NAMEN.test(d));
  const werte = { __PROJEKT__: projekt, __DATEIEN__: vorrat, __FEST__: fest };
  let quelle = readFileSync(join(QUELLE, "dienst.js"), "utf-8");
  for (const [platz, wert] of Object.entries(werte)) quelle = quelle.replace(platz, () => JSON.stringify(wert));
  writeFileSync(join(ordner, "dienst.js"), quelle);
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: { projekt: { type: "string" }, name: { type: "string" }, dienst: { type: "boolean" }, ohne: { type: "string" } },
  });
  const [ordner] = positionals;
  if (!ordner || !values.projekt) throw new Error("Aufruf: node bauen.mjs <ordner> --projekt <Repo> [--name ...] [--dienst] [--ohne a,b]");
  const seiten = ausstatten({ ordner, projekt: values.projekt, name: values.name || undefined, dienst: values.dienst,
    ohne: values.ohne?.split(",").map((o) => o.trim()).filter(Boolean) });
  console.log(`${values.projekt}: ${seiten} Seiten ausgestattet${values.dienst ? ", mit Betrieb ohne Netz" : ""}`);
}
