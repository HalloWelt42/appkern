// Ansichtsprüfung (Lehren 12 und 13 der Transkription): jede Seite der App in allen Breiten, hell und dunkel, in einem
// unsichtbaren Chrome (browser.mjs, endet sicher mit dem Lauf). Misst seitliches Rollen, Überlauf über den rechten
// Rand, Kontrast von Text und die Verschiebung fester Teile beim Zustandswechsel; legt von jeder Ansicht ein Bild ab.
// Bedienelemente, die unter dem Rand eines Bereichs verschwinden, der abschneidet statt zu rollen (WIKI-84).
// Am Telefon (375, 390 und 430 Pixel, mit sicheren Rändern und Fingerbedienung wie am iPhone) misst sie zusätzlich den
// Rahmen nach stil/rahmen.css (HELF-13): Seite fest, App schirmhoch, Kopf ganz oben mit Inhalt erst unter dem sicheren
// Rand und in seiner Höhe, Fußleiste ganz unten, nicht verdeckt und nicht zu hoch, Eingaben ab 16 px, keine eigene Regel
// für die Web-App-Ansicht am Rahmen, viewport-fit=cover; dazu Tippen ohne Zoom (HELF-69): jedes Eingabefeld ab 16 px, das
// Zoomen mit zwei Fingern nicht gesperrt; dazu schmale Ränder (HELF-70): der Inhalt nutzt mindestens 90 Prozent der Breite.
// Flucht von Karten (WIKI-6): Karten mit data-karte im selben Behälter und auf gleicher Höhe tragen ihre Fußzeile
// (data-fuss, etwa Lesestand oder Knopfreihe) auf einer Linie; zum Einschalten je Karte, ohne Kennzeichen keine Prüfung.
// Damit das nicht unbemerkt fehlt (IMG-19): kartenähnliche Geschwister in einem Raster mit mindestens zwei Spalten
// (gleiche Klasse, eigene Fläche oder Schatten, mit Text) ohne data-karte sind ein Befund; der Baustein Karte setzt es.
// --rahmen prüft nur das (Telefonbreiten, hell) und hält einen
// befundfreien Lauf für den Stand von frontend/ fest; ohne diesen Nachweis rollt das Ausrollen nicht aus. Eine App ohne
// Telefonansicht trägt "rahmen": false in ihre ansicht.json ein.
//
//   node frontend/node_modules/appkern-oberflaeche/oberflaeche/werkzeuge/ansicht.mjs <basis> [--ausgabe ORDNER]
//        [--nur SEITE] [--thema hell|dunkel] [--breiten 1920,1440,1000,390] [--seiten DATEI] [--vorlage NAME] [--rahmen]
//
// im Wurzelordner der App (tools/ansicht.sh). Seiten und Zustandswechsel stehen in frontend/ansicht.json:
//   { "seiten": [ { "name": "start", "pfad": "/" },
//                 { "name": "aufnehmen", "pfad": "/aufnahmen", "nur": [1440, 390],
//                   "wechsel": [ { "klick": "Aufnehmen", "fest": [".rek-leiste"] } ] } ] }
// `klick` ist ein CSS-Selektor oder der Text eines Knopfs, `wischen` ("links" oder "rechts") ein Wischen quer über die
// Mitte, `zeit` (Sekunden) setzt den Spieler wie beim Abspielen an diese Stelle, `tippen` ({"feld": Selektor, "text": ...,
// "taste": "Enter"}) schreibt in ein Feld und drückt die Taste; `fest` sind Teile, die sich beim Wechsel nicht bewegen
// dürfen; `marke` (Selektor) ist die Stelle, zu der der Wechsel rollt: sie muss danach ganz sichtbar und von nichts
// verdeckt sein, weder von einem festen Kopf noch von einer klebenden Leiste (HELF-91), etwa
//   { "zeit": 150, "marke": ".wort.jetzt" }  oder  { "klick": "[aria-label='Nächste Abweichung']", "marke": ".abw-gewaehlt" } `speicher` belegt localStorage vor dem Laden.
// Detailseiten holen ihren Pfad aus einer Abfrage der App (mit der Testanmeldung); {weg.zum.wert} wird gefüllt:
//   { "name": "plan", "abfrage": "/api/v1/plaene?anzahl=1", "pfad": "/vertonen/{eintraege.0.id}" }
// Gibt die Abfrage keinen Wert her, ist das ein Befund (die Seite fehlt sonst still in der Prüfung).
// --vorlage wählt eine Vorlage des Aussehens (lib/vorlage.svelte.ts, etwa futur) wie die App es auf dem Gerät tut; sie
// wirkt ab 1000 Pixel oder, wenn die App vorlagen-alle-breiten.css lädt, in allen Breiten; die Bilder tragen ihren
// Namen. Ohne Angabe gilt Klassisch.
// Entwürfe ohne Backend (Ordner mockups einer App): eigene Seitenliste mit --seiten und darin "anmeldung": false; dann
// fragt die Prüfung die App nicht ab und meldet sich nicht an, das Thema setzt sie wie sonst über appkern_anzeige.
// Angemeldet wird mit dem Testzugang aus backend/.env.test (KELLERWOLKE_KENNUNG, KELLERWOLKE_PASSWORT; gleichnamige
// Variablen der Umgebung gehen vor); die Werte werden nie ausgegeben. Ein Browser-Dialog (alert, confirm, beforeunload) ist selbst ein Befund und wird geschlossen;
// antwortet der Browser nicht binnen 30 Sekunden, ist auch das ein Befund. Ende mit 1, wenn es Befunde gibt.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { oeffneSeite } from "./browser.mjs";

// Telefone wie am iPhone: Breite, Höhe und sichere Ränder oben und unten (Statusleiste mit Kamera-Insel, Home-Balken)
const TELEFONE = [[375, 812, 50, 34], [390, 844, 47, 34], [430, 932, 59, 34]];
const VORGABE_BREITEN = [[1920, 1080], [1440, 900], [1280, 800], [1100, 800], [900, 800], ...TELEFONE.map(([b, h]) => [b, h])];
// Wo ein befundfreier Rahmenlauf festgehalten wird, benannt nach dem Git-Baum von frontend/ (appkern.werkzeuge.ausrollen)
const NUTZBAR_MIN = 0.9;        // so viel der Breite nutzt der Inhalt am Telefon mindestens (HELF-70)
const STEMPEL = path.join(os.homedir(), "Library", "Caches", "Appkern", "rahmen");
const THEMEN = ["hell", "dunkel"];
const KONTRAST_MIN = 3;          // darunter ist Text auch groß kaum lesbar (WCAG für große Schrift)
const FRIST_MS = 30000;

const argumente = process.argv.slice(2);
const basis = argumente.find((a) => !a.startsWith("--") && !argumente[argumente.indexOf(a) - 1]?.startsWith("--"));
const wert = (name) => { const i = argumente.indexOf(name); return i >= 0 ? argumente[i + 1] : undefined; };
if (!basis) { console.error("Aufruf: ansicht.mjs <basis> [--ausgabe ORDNER] [--nur SEITE] [--thema hell|dunkel]"); process.exit(2); }
const ausgabe = wert("--ausgabe") ?? path.join(os.tmpdir(), "ansicht");
const nur = wert("--nur");
const nurRahmen = argumente.includes("--rahmen");
const themen = wert("--thema") ? [wert("--thema")] : nurRahmen ? ["hell"] : THEMEN;
const vorlage = wert("--vorlage");
// eigene Breiten (etwa die eines Entwurfs); die Höhe folgt der Vorgabe: 844 am Telefon, sonst 900. Mit "BxH" (etwa
// 844x390 für ein Telefon quer) gilt die angegebene Höhe.
const BREITEN = wert("--breiten") ? wert("--breiten").split(",").map((z) => z.split("x").map(Number)).filter(([b]) => b > 0)
  .map(([b, h]) => [b, h > 0 ? h : TELEFONE.find(([t]) => t === b)?.[1] ?? (b <= 600 ? 844 : 900)])
  : nurRahmen ? TELEFONE.map(([b, h]) => [b, h]) : VORGABE_BREITEN;
const einstellung = JSON.parse(fs.readFileSync(wert("--seiten") ?? "frontend/ansicht.json", "utf8"));
if (nurRahmen && einstellung.rahmen === false) { console.log("Ohne Telefonansicht (ansicht.json: rahmen false); nichts zu prüfen"); process.exit(0); }
const mitAnmeldung = einstellung.anmeldung !== false;
const env = Object.fromEntries((fs.existsSync("backend/.env.test") ? fs.readFileSync("backend/.env.test", "utf8") : "")
  .split("\n").filter((z) => z.includes("=") && !z.trimStart().startsWith("#"))
  .map((z) => [z.split("=")[0].trim(), z.slice(z.indexOf("=") + 1).trim()]));
// die Umgebung geht vor (etwa der Probebetrieb einer App mit nachgestellter Kellerwolke und ihren Testpersonen)
for (const name of ["KELLERWOLKE_KENNUNG", "KELLERWOLKE_PASSWORT"]) if (process.env[name]) env[name] = process.env[name];

let app = { kennung: "entwurf" };
let token = "";
if (mitAnmeldung) {
  app = await (await fetch(`${basis}/api/v1/app`)).json();
  // eine App ohne Anmeldung (Betriebsart, WIKI-11) zeigt jedem alles: dann gibt es nichts anzumelden
  if (app.anmeldung !== "ohne") {
    const anmeldung = await fetch(`${basis}/api/v1/anmeldung`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kennung: env.KELLERWOLKE_KENNUNG, passwort: env.KELLERWOLKE_PASSWORT }) });
    if (!anmeldung.ok) { console.error(`Anmeldung mit dem Testzugang scheitert (${anmeldung.status}); backend/.env.test prüfen`); process.exit(2); }
    token = (await anmeldung.json()).token;
  }
}

// eigener Chrome an der Leitung (browser.mjs, HELF-76); er endet mit dem Lauf, auch beim Abbruch
const browser = await oeffneSeite({ frist: FRIST_MS });
const rufe = browser.rufe;
const warte = (ms) => new Promise((r) => setTimeout(r, ms));
const befunde = [];
let ansicht = "";               // die gerade geprüfte Ansicht, für Befunde aus Ereignissen
browser.beiEreignis((m) => {
  // Fehler in der Konsole und im Netz (nicht geladene Dateien) sind Befunde der gerade geprüften Ansicht; die Prüfung des
  // Rahmens (--rahmen) zählt sie nicht (sie läuft oft gegen einen Probebetrieb, dem Dienste fehlen), die volle Prüfung schon
  if (nurRahmen && m.method !== "Page.javascriptDialogOpening") return;
  if (m.method === "Runtime.exceptionThrown") {
    befunde.push(`${ansicht}: Fehler in der Konsole: ${(m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text ?? "").split("\n")[0].slice(0, 160)}`);
  }
  if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") {
    befunde.push(`${ansicht}: console.error: ${m.params.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 160)}`);
  }
  if (m.method === "Log.entryAdded" && m.params.entry.level === "error") {
    befunde.push(`${ansicht}: ${m.params.entry.source}: ${m.params.entry.text.slice(0, 120)} ${m.params.entry.url ?? ""}`.trim());
  }
  // Hinweise der Entwicklerwerkzeuge (Reiter Issues): etwa Eingabefelder ohne id und name, falsche Beschriftungen (WIKI-97)
  if (m.method === "Audits.issueAdded") {
    const i = m.params.issue;
    const art = i.details?.genericIssueDetails?.errorType ?? Object.keys(i.details ?? {})[0] ?? "";
    befunde.push(`${ansicht}: Hinweis der Entwicklerwerkzeuge: ${i.code}${art ? ` (${art})` : ""}`);
  }
  if (m.method === "Page.javascriptDialogOpening") {
    befunde.push(`${ansicht}: Browser-Dialog (${m.params.type}): ${m.params.message.slice(0, 80)}`);
    rufe("Page.handleJavaScriptDialog", { accept: true }).catch(() => { /* Dialog schon zu */ });
  }
});
const werte = async (ausdruck) => {
  const r = await rufe("Runtime.evaluate", { expression: ausdruck, returnByValue: true, awaitPromise: true });
  if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description ?? "Fehler im Ausdruck");
  return r.result.result?.value;
};

// Messung im Browser: seitliches Rollen, Überlauf rechts (angeschnitten, also teils sichtbar, und nicht von einem
// rollenden oder schneidenden Rahmen gefangen; ganz draußen liegen eingeschobene Tafeln),
// kleinster Kontrast von Text gegen seinen tatsächlichen Hintergrund (ohne abgeschaltete oder abgeblendete Teile).
const MESSEN = `(() => {
  const stile = new Map();
  const stil = (e) => { let s = stile.get(e); if (!s) { s = getComputedStyle(e); stile.set(e, s); } return s; };
  /** Oberkante des Inhalts eines Rollfelds (ohne Rahmen): dort klebt ein stehender Kopf */
  const oberkante = (e) => e.getBoundingClientRect().top + (parseFloat(stil(e).borderTopWidth) || 0);
  const blassMerk = new Map();
  const blass = (e) => { if (!e) return false; if (blassMerk.has(e)) return blassMerk.get(e);
    const b = parseFloat(stil(e).opacity) < 1 || blass(e.parentElement); blassMerk.set(e, b); return b; };
  const weg = (e) => { const t = []; for (let x = e; x && x !== document.body && t.length < 4; x = x.parentElement)
    t.unshift(x.tagName.toLowerCase() + (x.classList.length ? "." + [...x.classList].slice(0, 2).join(".") : "")); return t.join(" > "); };
  const farbe = (s) => { const m = s.match(/rgba?\\(([^)]+)\\)/); if (!m) return null;
    const t = m[1].split(/[\\s,/]+/).filter(Boolean).map(Number); return { r: t[0], g: t[1], b: t[2], a: t.length > 3 ? t[3] : 1 }; };
  const misch = (o, u) => ({ r: o.r * o.a + u.r * (1 - o.a), g: o.g * o.a + u.g * (1 - o.a), b: o.b * o.a + u.b * (1 - o.a), a: 1 });
  const hell = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  // Hintergrund unter dem Text: die eigene Fläche und die der Vorfahren, deren Kasten die Mitte des Texts wirklich enthält.
  // Ein Vorfahr, unter dem der Text gar nicht liegt (etwa eine 2 Pixel breite Linie mit absolut gesetzter Beschriftung
  // daneben), malt nicht hinter ihm und zählt nicht.
  // Ein rollender Rahmen malt seinen Hintergrund unter seinen ganzen Inhalt (auch was gerade herausgerollt ist), die Wurzel
  // unter alles.
  const flaeche = (e) => { const k = e.getBoundingClientRect(); const s = stil(e);
    if (e === document.documentElement || e === document.body) return { l: -Infinity, o: -Infinity, r: Infinity, u: Infinity };
    if (s.overflowX === "visible" && s.overflowY === "visible") return { l: k.left, o: k.top, r: k.right, u: k.bottom };
    const l = k.left - e.scrollLeft, o = k.top - e.scrollTop;
    return { l, o, r: l + Math.max(k.width, e.scrollWidth), u: o + Math.max(k.height, e.scrollHeight) }; };
  const grund = (e, x, y) => { if (!e) return { r: 255, g: 255, b: 255, a: 1 };
    const k = flaeche(e); const darunter = x >= k.l && x <= k.r && y >= k.o && y <= k.u;
    const c = darunter ? farbe(stil(e).backgroundColor) : null;
    if (c && c.a >= 1) return c;
    const unten = grund(e.parentElement, x, y);
    return !c || c.a === 0 ? unten : misch(c, unten); };
  const breite = innerWidth;
  const ueber = []; const kontrast = [];
  for (const e of document.querySelectorAll("body *")) {
    const r = e.getBoundingClientRect(); const s = stil(e);
    if (!r.width || !r.height || s.visibility === "hidden" || s.display === "none") continue;
    if (r.right > breite + 1 && r.left < breite - 1) {
      let gefangen = false;
      for (let x = e.parentElement; x && x !== document.documentElement; x = x.parentElement) {
        const sx = stil(x); if (sx.overflowX !== "visible" && x.getBoundingClientRect().right <= breite + 1) { gefangen = true; break; } }
      if (!gefangen) ueber.push(weg(e));
    }
    const text = [...e.childNodes].some((k) => k.nodeType === 3 && k.textContent.trim());
    if (!text || e.closest("[disabled], [aria-disabled=true], [aria-hidden=true]")) continue;
    if (blass(e)) continue;
    const vorn = farbe(s.color); if (!vorn) continue;
    const hinten = grund(e, r.left + r.width / 2, r.top + r.height / 2); const v = misch(vorn, hinten);
    const [a, b] = [hell(v), hell(hinten)].sort((x, y) => y - x);
    const wert = (a + 0.05) / (b + 0.05);
    if (wert < ${KONTRAST_MIN}) kontrast.push(weg(e) + " (" + wert.toFixed(2) + ": " + e.textContent.trim().slice(0, 30) + ")");
  }
  // Inhalt breiter als sein schneidender Rahmen (etwa eine Tabelle, deren rechte Spalten im Rollfeld verschwinden); Kürzen mit
  // Auslassungspunkten ist gewollt und zählt nicht. Ein eigenes Rollfeld für Überbreites (Tabelle, Diagramm, Code: rollt nur
  // seitlich, overflow-x auto oder scroll) ist erlaubt (Nutzer: Überbreites bekommt sein eigenes Rollfeld, nie die Seite);
  // rollt ein Bereich auch senkrecht, ist er eine Hauptfläche, und dort bleibt seitlicher Überlauf ein Befund
  const geschnitten = [];
  for (const e of document.querySelectorAll("body *")) {
    const s = stil(e);
    // Eingabefelder rollen ihren Text selbst; das ist kein Überlauf der Seite
    if (s.display === "none" || s.overflowX === "visible" || s.textOverflow === "ellipsis" || ["INPUT", "TEXTAREA", "SELECT"].includes(e.tagName)) continue;
    // nur für Vorleseprogramme: ein Pixel groß und ganz weggeschnitten, das sieht niemand (HELF-630)
    if (s.position === "absolute" && e.clientWidth <= 1 && e.clientHeight <= 1 && s.clipPath !== "none") continue;
    const eigenesRollfeld = (s.overflowX === "auto" || s.overflowX === "scroll") && e.scrollHeight <= e.clientHeight + 1;
    if (e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0 && !eigenesRollfeld) {
      // was am weitesten hinausragt (ohne den Rahmen selbst), damit der Befund die Ursache nennt
      const rand = e.getBoundingClientRect().left + e.clientWidth;
      let weitest = null, mass = 0;
      for (const k of e.querySelectorAll("*")) { const r = k.getBoundingClientRect(); if (r.width && r.right - rand > mass) { mass = r.right - rand; weitest = k; } }
      geschnitten.push(weg(e) + " (" + e.scrollWidth + " statt " + e.clientWidth + (weitest ? "; am weitesten: " + weg(weitest) + " '" + (weitest.textContent || "").trim().slice(0, 30) + "'" : "") + ")");
    }
  }
  // Unerreichbar (WIKI-84): ein Bereich, der senkrecht abschneidet und nicht rollt (overflow hidden oder clip), mit
  // Bedienelementen unter seinem Rand, etwa die Seitenleiste in einem niedrigen Fenster. Abgeschnittener Text allein zählt
  // nicht (gekürzte Zeilen sind gewollt), nur Knöpfe, Verweise und Eingaben, die man nicht mehr erreicht.
  const unerreichbar = [];
  const BEDIENBAR = "a[href], button, input, select, textarea, [role=button], [tabindex]:not([tabindex='-1'])";
  for (const e of document.querySelectorAll("body *")) {
    const s = stil(e);
    if (s.display === "none" || !["hidden", "clip"].includes(s.overflowY) || e.scrollHeight <= e.clientHeight + 1 || !e.clientHeight) continue;
    const rand = e.getBoundingClientRect().top + e.clientHeight;
    const weg_ = [...e.querySelectorAll(BEDIENBAR)].filter((k) => { const r = k.getBoundingClientRect(); const ks = stil(k);
      return r.height && r.width && ks.visibility !== "hidden" && r.top >= rand - 1; });
    if (weg_.length) unerreichbar.push(weg(e) + " (" + weg_.length + " Bedienelemente unter dem Rand, etwa '" +
      (weg_[0].textContent || weg_[0].getAttribute("aria-label") || weg_[0].getAttribute("title") || "").trim().slice(0, 30) + "')");
  }
  // Flucht: Karten einer Reihe (data-karte, Geschwister, Oberkanten höchstens 3 Pixel auseinander) mit ihrer Fußzeile
  // (data-fuss) auf einer Linie; sonst steht etwa ein Lesestand unter einem zweizeiligen Titel tiefer als daneben. Eine
  // leere, nicht gezeigte Fußzeile zählt nicht: Karten ohne Fuß haben nichts, was fluchten müsste
  const flucht = [];
  const fussVon = (k) => { const f = k.querySelector("[data-fuss]"); return f && f.getBoundingClientRect().height ? f : null; };
  for (const behaelter of new Set([...document.querySelectorAll("[data-karte]")].map((k) => k.parentElement))) {
    const karten = [...behaelter.children].filter((k) => k.hasAttribute("data-karte") && fussVon(k) && k.getBoundingClientRect().height)
      .map((k) => ({ k, oben: k.getBoundingClientRect().top, unten: fussVon(k).getBoundingClientRect().bottom }))
      .sort((a, b) => a.oben - b.oben);
    const reihen = [];
    for (const k of karten) { const r = reihen.at(-1); if (r && k.oben - r[0].oben <= 3) r.push(k); else reihen.push([k]); }
    for (const r of reihen) {
      if (r.length < 2) continue;
      const u = r.map((x) => x.unten);
      if (Math.max(...u) - Math.min(...u) > 2) flucht.push(weg(r[0].k) + " (Fußzeilen von " + Math.round(Math.min(...u)) + " bis " + Math.round(Math.max(...u)) + " px)");
    }
  }
  // Kartenraster ohne Kennzeichen (IMG-19): Behälter mit display grid und mindestens zwei Spalten, deren Kinder mit
  // gleicher erster Klasse wie Karten aussehen (eigene Fläche oder Schatten, Text), aber kein data-karte tragen. Ein
  // Kind, das selbst ein Bedienteil ist (Knopf, Beschriftung eines Wahlfelds, Wahl), ist eine Wahlkachel, keine Karte;
  // ein Kind, das selbst Karten hält (Spalte einer Tafel), ist ein Behälter. Eine Kennzahl-Kachel (Zahl und Beschriftung)
  // trägt data-kennzahl und ist ausgenommen: sie hat nichts, was über eine Reihe fluchten müsste; ebenso ein Arbeitsbereich
  // eines Seitenaufbaus (data-bereich, etwa Formular neben Notizen), der nebeneinander steht, aber keine Reihe gleicher Dinge ist
  const ungekennzeichnet = [];
  const bedienteil = (e) => ["BUTTON", "LABEL", "A"].includes(e.tagName) || ["radio", "option", "checkbox", "tab"].includes(e.getAttribute("role") ?? "");
  const kartenflaeche = (e) => { const t = stil(e); return t.boxShadow !== "none" || (t.backgroundColor !== "rgba(0, 0, 0, 0)" && t.backgroundColor !== "transparent"); };
  for (const b of document.querySelectorAll("body *")) {
    const sb = stil(b);
    if (sb.display !== "grid" || b.children.length < 2) continue;
    const kinder = [...b.children].filter((k) => k.getBoundingClientRect().width > 80 && k.getBoundingClientRect().height > 40);
    const linke = new Set(kinder.map((k) => Math.round(k.getBoundingClientRect().left)));
    if (kinder.length < 2 || linke.size < 2) continue;
    const klasse = kinder[0].classList[0];
    const gleiche = kinder.filter((k) => klasse && k.classList[0] === klasse && !k.hasAttribute("data-karte") && !bedienteil(k) && !k.hasAttribute("data-kennzahl") && !k.hasAttribute("data-bereich") && !k.querySelector("[data-karte]") && kartenflaeche(k)
                                         && (k.innerText || "").trim().length >= 8 && k.children.length >= 2);
    // Spalten einer Tafel: hält eines der Geschwister Karten, sind alle Behälter (auch leere Spalten). Bereiche eines
    // Seitenaufbaus (Formular neben Leiste) sind verschieden breit; Karten eines Rasters sind gleich breit
    const alle = kinder.filter((k) => k.classList[0] === klasse);
    const behaelter = alle.some((k) => k.querySelector("[data-karte]"));
    const breiten = gleiche.map((k) => k.getBoundingClientRect().width);
    const gleichBreit = breiten.length && Math.max(...breiten) - Math.min(...breiten) <= 2;
    if (gleiche.length >= 2 && gleiche.length === alle.length && !behaelter && gleichBreit)
      ungekennzeichnet.push(weg(b) + " (" + gleiche.length + " Karten ." + klasse + " ohne data-karte; Baustein Karte des Appkerns nehmen)");
  }
  // Spaltenflucht (HELF-369): was untereinander steht, steht in einer Linie.
  // 1. Gleichartige Zeilen (Geschwister mit gleichem Tag und gleicher erster Klasse, untereinander, gleich breit, etwa
  //    Einstellungszeilen, Listeneinträge, Tabellenzeilen): ihre Teile in Zeilen- und Rasteraufbau (Eltern flex oder grid)
  //    beginnen in jeder Zeile an derselben Stelle. Sonst schiebt ein verschieden breites Kürzel (HAUS-1, PROBE-4) oder
  //    eine Einheit (Stunden, Tage) alles dahinter. Aufzählungen (mehrere gleiche Geschwister, etwa Chips) zählen nur mit
  //    ihrem ersten Teil; Teile, die es nicht in jeder Zeile gibt, zählen nicht.
  // 2. Zahlen einer Tabellenspalte (Zellen, Eingaben) enden rechts auf einer Linie, auch zwischen Kartenzeilen mit
  //    Eingabefeld und Summenzeilen mit Text.
  // 3. Eine Gruppe reiner Symbolknöpfe bricht nicht um.
  const spalten = [];
  const ZAHL = /^[-+−]?\\s*\\d[\\d.,:\\s]*\\s*(%|h|min|s)?$/;
  const sichtbar = (e) => { const r = e.getBoundingClientRect(); const s = stil(e); return r.width > 0 && r.height > 0 && s.visibility !== "hidden"; };
  const art = (e) => e.tagName + "." + (e.classList[0] ?? "");
  const aufbau = (e) => { const d = stil(e).display; return d.includes("flex") || d.includes("grid"); };
  /** Anhang an eine Beschriftung (Zähler oder Hilfepunkt hinter einer Überschrift, "du" hinter dem Namen): folgt direkt
   *  auf Text oder ist als letztes, schmales Teil an den Text davor gehängt; das ist keine Spalte */
  const anhang = (k, kinder) => { let v = k.previousSibling; while (v && v.nodeType === 3 && !v.textContent.trim()) v = v.previousSibling;
    if (v && v.nodeType === 3) return true;
    return kinder.at(-1) === k && k.getBoundingClientRect().width < 48 && !!v && v.nodeType === 1 && !v.children.length && !!(v.textContent || "").trim(); };
  /** Teile einer Zeile mit ihrem Weg (Art je Stufe, Stelle unter gleichartigen Geschwistern); Aufzählungen nur mit dem ersten */
  const teileVon = (zeile) => { const t = new Map();
    const gehe = (e, pfad, tiefe) => { if (tiefe > 6) return;
      const kinder = [...e.children].filter(sichtbar);
      const zaehl = new Map(); for (const k of kinder) zaehl.set(art(k), (zaehl.get(art(k)) ?? 0) + 1);
      const gesehen = new Map();
      for (const k of kinder) { const a = art(k); const n = gesehen.get(a) ?? 0; gesehen.set(a, n + 1);
        if (zaehl.get(a) > 1 && n > 0) continue;
        const p = pfad + "/" + a + (n ? "#" + n : "");
        if (aufbau(e) && stil(k).position !== "absolute" && stil(k).position !== "fixed" && !anhang(k, kinder)) t.set(p, k);
        if (!k.matches("button, a, label, select, [role=button]")) gehe(k, p, tiefe + 1); } };   // ein Bedienteil ist ein Ganzes
    gehe(zeile, "", 0); return t; };
  const zeilenGruppen = new Set();
  for (const e of document.querySelectorAll("body *")) {
    if (!e.parentElement || zeilenGruppen.has(e.parentElement) || !sichtbar(e)) continue;
    zeilenGruppen.add(e.parentElement);
    const geschw = [...e.parentElement.children].filter(sichtbar);
    const gruppen = new Map(); for (const g of geschw) { const a = art(g); if (!gruppen.has(a)) gruppen.set(a, []); gruppen.get(a).push(g); }
    // je Art die Stapel, die untereinander stehen (gleiche linke Kante und Breite): eine Liste ist ein Stapel, ein Raster
    // aus Feldern (Beschriftung, Schalter, Wert) hat je Spalte einen
    const stapel = [];
    for (const gleiche of gruppen.values()) {
      const nach = new Map();
      for (const z of gleiche) { const k = z.getBoundingClientRect(); const s = Math.round(k.left / 3) + ":" + Math.round(k.width / 3);
        if (!nach.has(s)) nach.set(s, []); nach.get(s).push(z); }
      for (const z of nach.values()) stapel.push(z.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top));
    }
    for (const zeilen of stapel) {
      if (zeilen.length < 2) continue;
      const r = zeilen.map((z) => z.getBoundingClientRect());
      const untereinander = r.every((x, i) => i === 0 || (Math.abs(x.left - r[0].left) <= 2 && Math.abs(x.width - r[0].width) <= 2 && x.top >= r[i - 1].bottom - 1));
      if (!untereinander || r[0].width < 80 || r.some((x) => x.height > 160)) continue;
      const teile = zeilen.map(teileVon);
      for (const [pfad, erstes] of teile[0]) {
        const alle = teile.map((t) => t.get(pfad)); if (alle.some((x) => !x)) continue;
        const k = alle.map((x) => x.getBoundingClientRect());
        const spanne = (f) => { const w = k.map(f); return Math.max(...w) - Math.min(...w); };
        const links = k.map((x) => x.left);
        // links-, rechtsbündig oder mittig untereinander ist eine Flucht
        if (spanne((x) => x.left) > 2 && spanne((x) => x.right) > 2 && spanne((x) => x.left + x.width / 2) > 2) {
          const wer = (erstes.innerText || erstes.getAttribute("aria-label") || erstes.getAttribute("title") || "").trim().slice(0, 24);
          spalten.push(weg(erstes) + (wer ? " '" + wer.split("\\n")[0] + "'" : "") + " beginnt in " + zeilen.length + " gleichen Zeilen untereinander bei " +
            Math.round(Math.min(...links) - r[0].left) + " bis " + Math.round(Math.max(...links) - r[0].left) + " px; Teil davor mit fester Breite oder Raster");
          break;                                             // ein Befund je Zeilengruppe: der erste schiefe Teil ist die Ursache
        }
      }
    }
  }
  // Zahlen in Tabellenspalten: rechtes Ende des Texts (bei Eingaben aus Wert, Schrift und Ausrichtung gerechnet)
  const mass = document.createElement("canvas").getContext("2d");
  const zahlEnde = (zelle) => {
    const feld = zelle.querySelector("input:not([type=checkbox]):not([type=radio]):not([type=hidden])");
    if (feld && sichtbar(feld)) { if (!ZAHL.test(feld.value.trim())) return null;
      const s = stil(feld), k = feld.getBoundingClientRect();
      mass.font = s.font; const w = mass.measureText(feld.value.trim()).width;
      const innen = { l: k.left + parseFloat(s.borderLeftWidth) + parseFloat(s.paddingLeft), r: k.right - parseFloat(s.borderRightWidth) - parseFloat(s.paddingRight) };
      return s.textAlign === "right" || s.textAlign === "end" ? innen.r : s.textAlign === "center" ? (innen.l + innen.r + w) / 2 : innen.l + w; }
    const text = (zelle.innerText || "").trim(); if (!text || !ZAHL.test(text)) return null;
    const b = document.createRange(); b.selectNodeContents(zelle);
    const rs = [...b.getClientRects()].filter((x) => x.width); return rs.length ? Math.max(...rs.map((x) => x.right)) : null; };
  for (const tab of document.querySelectorAll("table")) {
    if (!sichtbar(tab)) continue;
    const enden = new Map();
    for (const tr of tab.querySelectorAll(":scope > tbody > tr, :scope > tfoot > tr, :scope > tr")) {
      let spalte = 0;
      for (const td of tr.children) { const breit = td.colSpan || 1;
        if (breit === 1 && sichtbar(td)) { const x = zahlEnde(td); if (x !== null) { if (!enden.has(spalte)) enden.set(spalte, []); enden.get(spalte).push(x); } }
        spalte += breit; }
    }
    for (const [spalte, xs] of enden) if (xs.length >= 2 && Math.max(...xs) - Math.min(...xs) > 1.5)
      spalten.push(weg(tab) + " Spalte " + (spalte + 1) + ": Zahlen enden bei " + Math.round(Math.min(...xs)) + " bis " + Math.round(Math.max(...xs)) + " px; gleicher Innenabstand und rechtsbündig");
  }
  // Symbolknöpfe einer Gruppe (Knöpfe ohne eigenen Text) in einer Zeilenanordnung (flex) auf mehreren Zeilen; ein Raster
  // (grid, etwa eine Farbpalette) ordnet mehrere Zeilen selbst in Spalten, darf aber nicht zu einer Säule werden. Eine als Spalte erklärte Leiste
  // (flex-direction column, etwa die Reiter quer am Telefon, UEB-5) steht mit Absicht untereinander
  for (const g of document.querySelectorAll("body *")) {
    const anordnung = stil(g).display;
    if (!sichtbar(g) || !(anordnung.includes("flex") || anordnung.includes("grid"))) continue;
    if (anordnung.includes("flex") && stil(g).flexDirection.startsWith("column")) continue;
    const k = [...g.children].filter(sichtbar);
    const knoepfe = k.filter((x) => (x.tagName === "BUTTON" || x.getAttribute("role") === "button" || x.matches("a.knopf")) && !(x.innerText || "").trim());
    if (knoepfe.length < 2) continue;
    // Zeile nach der Mitte: verschieden hohe Knöpfe (rund und Pille) stehen mittig in einer Zeile und brechen nicht um
    const oben = new Set(knoepfe.map((x) => { const r = x.getBoundingClientRect(); return Math.round((r.top + r.height / 2) / 4); }));
    // ein Raster, das auf eine Spalte zusammenfällt (auto-fill in schrumpfender Breite), stapelt alle Knöpfe zu einer Säule
    if (anordnung.includes("grid")) { if (knoepfe.length >= 4 && oben.size === knoepfe.length)
      spalten.push(weg(g) + ": " + knoepfe.length + " Symbolknöpfe stehen als eine Säule untereinander; feste Spaltenzahl im Raster"); continue; }
    if (oben.size > 1) spalten.push(weg(g) + ": " + knoepfe.length + " Symbolknöpfe brechen auf " + oben.size + " Zeilen um; die Gruppe gehört zusammen in eine Zeile");
  }
  // Seitenkopf bleibt stehen (IMG-16, Regel "Kopf sticky, Rollfelder"): ab 1000 Pixel Breite rollt nur der Inhalt.
  // Kopf ist [data-seitenkopf] (Baustein Seitenkopf des Appkerns), sonst die erste Überschrift h1 der Seite. Jedes Rollfeld
  // und die Seite selbst werden ans Ende gerollt; steht der Kopf danach woanders oder außerhalb, ist das ein Befund.
  const kopfweg = [];
  if (breite >= 1000) {
    const kopf = document.querySelector("[data-seitenkopf]") || document.querySelector(".seite h1, main h1, h1");
    if (kopf && kopf.getBoundingClientRect().height) {
      const vorher = kopf.getBoundingClientRect().top;
      const rollend = [document.scrollingElement, ...[...document.querySelectorAll("body *")].filter((e) => {
        const t = stil(e); return (t.overflowY === "auto" || t.overflowY === "scroll") && e.scrollHeight > e.clientHeight + 40; })];
      const stand = rollend.map((e) => e.scrollTop);
      for (const e of rollend) e.scrollTop = e.scrollHeight;
      const nachher = kopf.getBoundingClientRect();
      const feld = rollend.find((e) => e !== document.scrollingElement && e.contains(kopf) && e.scrollTop > 0);
      // Ein klebender Kopf unter etwas, das wegrollen darf (Überschrift über dem Suchfeld, WIKI-70), wandert, bis er an
      // der Oberkante seines Rollfelds klebt: das ist Stehenbleiben. Sonst darf er nicht wandern.
      const klebt = feld && stil(kopf).position === "sticky" && Math.abs(nachher.top - oberkante(feld)) <= 1.5;
      // Ein klebender Kopf unter etwas, das wegrollen darf, kommt auf einer kurzen Seite gar nicht bis zur Oberkante:
      // das Rollfeld rollt weniger weit, als er wandern müsste. Dann steht er sichtbar an seinem Platz, kein Befund (GSP-16)
      const unerreichbar = feld && stil(kopf).position === "sticky" && nachher.bottom > 0
        && feld.scrollTop - stand[rollend.indexOf(feld)] < vorher - oberkante(feld) - 1.5;
      if (!unerreichbar && ((Math.abs(nachher.top - vorher) > 2 && !klebt) || nachher.bottom <= 0))
        kopfweg.push(weg(kopf) + " (Kopf rollt mit: von " + Math.round(vorher) + " nach " + Math.round(nachher.top) + " px; Baustein Seitenkopf des Appkerns nehmen)");
      // Lücke über dem stehenden Kopf (WIKI-63): gerollt muss ein klebender Kopf bündig an der Oberkante seines Rollfelds
      // stehen; ein Innenabstand oben am Rollfeld (padding-top statt --rollfeld-oben) lässt Inhalt darüber durchscheinen
      if (feld && stil(kopf).position === "sticky" && !unerreichbar) {
        const luecke = nachher.top - oberkante(feld);
        if (luecke > 1.5)
          kopfweg.push(weg(kopf) + " (klebt " + Math.round(luecke) + " px unter der Oberkante von " + weg(feld) +
                       "; gerollter Inhalt scheint durch; Abstand oben nur über --rollfeld-oben)");
      }
      rollend.forEach((e, i) => { e.scrollTop = stand[i]; });
    }
    // Suchfelder und Filter (input type=search, role=search, data-filter) oben in einem Rollfeld gehören in den Kopf: sie
    // dürfen beim Rollen nicht wandern; Formulare (Angaben, Einstellungen) rollen dagegen zu Recht mit
    for (const e of [...document.querySelectorAll("body *")].filter((x) => {
      const t = stil(x); return (t.overflowY === "auto" || t.overflowY === "scroll") && x.scrollHeight > x.clientHeight + 40; })) {
      const oben = e.getBoundingClientRect().top;
      const teil = [...e.querySelectorAll("input[type=search], [role=search], [data-filter]")]
        .find((x) => x.getBoundingClientRect().height && x.getBoundingClientRect().top - oben < 240);
      if (!teil) continue;
      const vor = teil.getBoundingClientRect().top, alt = e.scrollTop;
      e.scrollTop = e.scrollHeight;
      const imKopf = teil.closest("[data-seitenkopf]");      // im klebenden Seitenkopf: wandert höchstens bis zur Oberkante mit
      const klebt = imKopf && stil(imKopf).position === "sticky" && Math.abs(imKopf.getBoundingClientRect().top - oberkante(e)) <= 1.5;
      if (Math.abs(teil.getBoundingClientRect().top - vor) > 2 && !klebt)
        kopfweg.push(weg(teil) + " (Bedienteil rollt mit dem Inhalt in " + weg(e) + "; in den Baustein Seitenkopf)");
      e.scrollTop = alt;
    }
  }
  // Fester Tabellenkopf deckt ab (HELF-151): Rollfelder mit einem klebenden Tabellenkopf ein Stück rollen; der Kopf muss
  // dann bündig an der Oberkante des Rollfelds stehen (keine Lücke, durch die gerollter Inhalt scheint, nicht abgeschnitten) und zuoberst
  // liegen (keine Zelle oder Marke malt darüber)
  const kopfluecke = [];
  for (const e of [...document.querySelectorAll("body *")].filter((x) => {
    const t = stil(x); return (t.overflowY === "auto" || t.overflowY === "scroll") && x.scrollHeight > x.clientHeight + 120; })) {
    const th = [...e.querySelectorAll("thead th")].find((x) => stil(x).position === "sticky" && x.getBoundingClientRect().height);
    if (!th) continue;
    // so weit rollen, dass die Tabelle die Oberkante noch deckt; eine kurze Tabelle, deren Kopf mit ihr wegrollt, zählt nicht
    const alt = e.scrollTop, oben = e.getBoundingClientRect().top + (parseFloat(stil(e).borderTopWidth) || 0);
    const tab = th.closest("table").getBoundingClientRect(), kopf = th.getBoundingClientRect();
    const start = kopf.top - oben + alt, ende = tab.bottom - oben + alt - 2 * kopf.height;
    const ziel = Math.min(e.scrollHeight - e.clientHeight, start + 160, ende);
    if (ziel < start + 40) continue;
    e.scrollTop = ziel;
    const r = th.getBoundingClientRect();
    // klebt im selben Rollfeld ein Seitenkopf (data-seitenkopf) an der Oberkante, gehört der Tabellenkopf bündig darunter
    // (GSP-16: Reiterzeile der Produktseite, Tabellenkopf um ihre Höhe tiefer)
    const sk = e.querySelector("[data-seitenkopf]");
    const skr = sk && stil(sk).position === "sticky" ? sk.getBoundingClientRect() : null;
    const rand = skr && Math.abs(skr.top - oben) <= 1.5 ? skr.bottom : oben;
    if (r.top - rand > 1.5 && r.top - rand < 60)
      kopfluecke.push(weg(th) + " (klebt " + Math.round(r.top - rand) + " px unter der Oberkante von " + weg(e) + "; gerollter Inhalt scheint durch)");
    if (r.top - rand < -1.5)
      kopfluecke.push(weg(th) + " (klebt " + Math.round(rand - r.top) + " px über der Oberkante von " + weg(e) + "; oben abgeschnitten)");
    const oberst = document.elementFromPoint(r.left + Math.min(20, r.width / 2), r.top + r.height / 2);
    if (oberst && !th.closest("thead").contains(oberst))
      kopfluecke.push(weg(th) + " (wird beim Rollen überdeckt von " + weg(oberst) + ")");
    e.scrollTop = alt;
  }
  return { seitlich: document.documentElement.scrollWidth > breite + 1, ueber: [...new Set(ueber)].slice(0, 5), kontrast: [...new Set(kontrast)].slice(0, 5),
           unerreichbar: [...new Set(unerreichbar)].slice(0, 5),
           geschnitten: [...new Set(geschnitten)].slice(0, 5), flucht: [...new Set(flucht)].slice(0, 5),
           ungekennzeichnet: [...new Set(ungekennzeichnet)].slice(0, 5), spalten: [...new Set(spalten)].slice(0, 8), kopfweg, kopfluecke: [...new Set(kopfluecke)].slice(0, 5) };
})()`;

// Rahmen am Telefon (stil/rahmen.css): die Sollwerte (Kopf- und Fußhöhe) misst die Prüfung am Rahmen selbst aus, die
// sicheren Ränder aus env() wie das Gerät sie meldet. Eine eigene Telefonform der App (Schale `telefon`) trägt dieselben
// Marken und erklärt ihre Kopfhöhe mit --rahmen-kopf an ihrer Wurzel, auch in em (wächst mit der Schrift).
const RAHMEN = `(() => {
  const b = [];
  const px = (v) => parseFloat(v) || 0;
  const weg = (e) => { const t = []; for (let x = e; x && x !== document.body && t.length < 3; x = x.parentElement)
    t.unshift(x.tagName.toLowerCase() + (x.classList.length ? "." + [...x.classList].slice(0, 2).join(".") : "")); return t.join(" > "); };
  const probe = document.createElement("div");
  probe.style.cssText = "position:fixed;visibility:hidden;padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom);"
    + "padding-left:env(safe-area-inset-left);padding-right:env(safe-area-inset-right)";
  document.body.append(probe);
  const oben = px(getComputedStyle(probe).paddingTop);
  const seitlich = px(getComputedStyle(probe).paddingLeft) + px(getComputedStyle(probe).paddingRight);   // quer: Kamera-Insel
  probe.remove();
  const meta = (n) => document.querySelector('meta[name="' + n + '"]')?.getAttribute("content") ?? null;
  if (!/viewport-fit\\s*=\\s*cover/.test(meta("viewport") ?? "")) b.push("index.html: viewport ohne viewport-fit=cover");
  if (meta("apple-mobile-web-app-status-bar-style") === "black-translucent") b.push("index.html: Statusleiste black-translucent");
  if (meta("apple-mobile-web-app-capable") !== "yes") b.push("index.html: apple-mobile-web-app-capable fehlt");
  const wurzeln = [...document.querySelectorAll('[data-rahmen="app"]')].filter((e) => e.getClientRects().length);
  if (wurzeln.length !== 1) { b.push(wurzeln.length ? "mehr als ein Rahmen (data-rahmen=app)" : "keine Telefonansicht mit data-rahmen=app"); return b; }
  const app = wurzeln[0];
  const H = innerHeight;
  // Sollhöhe aus der Marke, aufgelöst im Rahmen (em, rem, calc gelten dort wie am Kopf); fehlt die Marke, 0
  const soll = (n) => { const p = document.createElement("div");
    p.style.cssText = "position:absolute;visibility:hidden;margin:0;padding:0;border:0;height:var(" + n + ")";
    app.append(p); const h = p.getBoundingClientRect().height; p.remove(); return h; };
  if (!soll("--rahmen-kopf")) { b.push("stil/rahmen.css nicht geladen (keine Marke --rahmen-kopf)"); return b; }
  for (const e of [document.documentElement, document.body]) {
    const s = getComputedStyle(e);
    if (s.overflowY !== "hidden") b.push(e.tagName.toLowerCase() + " kann rollen (overflow " + s.overflowY + "); die Seite muss fest stehen");
  }
  if (document.scrollingElement.scrollHeight > H + 1) b.push("Seite höher als der Schirm (" + document.scrollingElement.scrollHeight + " statt " + H + " px)");
  const a = app.getBoundingClientRect();
  if (Math.abs(a.top) > 1 || Math.abs(a.bottom - H) > 1) b.push("App nicht schirmhoch (" + Math.round(a.top) + " bis " + Math.round(a.bottom) + " statt 0 bis " + H + " px)");
  const kopf = app.querySelector('[data-rahmen="kopf"]');
  const seite = app.querySelector('[data-rahmen="seite"]');      // quer: Reiter links, der Kopf ist dann entbehrlich (UEB-5)
  if (!kopf && !seite) b.push("kein Kopf mit data-rahmen=kopf");
  else if (kopf) {
    const k = kopf.getBoundingClientRect();
    const hoehe = soll("--rahmen-kopf") + oben;
    if (Math.abs(k.top) > 1) b.push("Kopf beginnt " + Math.round(k.top) + " px unter dem oberen Rand (seine Fläche gehört unter die Statusleiste)");
    if (Math.abs(px(getComputedStyle(kopf).paddingTop) - oben) > 1) b.push("Kopf: Abstand oben " + getComputedStyle(kopf).paddingTop + " statt des sicheren Rands " + oben + " px");
    if (k.height > hoehe + 1) b.push("Kopf zu hoch (" + Math.round(k.height) + " statt " + hoehe + " px)");
    if (k.height < hoehe - 1) b.push("Kopf zu niedrig (" + Math.round(k.height) + " statt " + hoehe + " px)");
    for (const e of kopf.querySelectorAll("*")) {
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height || getComputedStyle(e).visibility === "hidden") continue;
      if (r.top < oben - 1) { b.push("Kopf unter der Statusleiste: " + weg(e) + " beginnt bei " + Math.round(r.top) + " px, sicherer Rand " + oben + " px"); break; }
      if (r.bottom > k.bottom + 1) { b.push("Kopf: " + weg(e) + " ragt " + Math.round(r.bottom - k.bottom) + " px unter den Kopf"); break; }
    }
    const t = document.elementFromPoint(k.left + k.width / 2, oben + (k.bottom - oben) / 2);
    if (t && !kopf.contains(t)) b.push("Kopf verdeckt von " + weg(t));
  }
  const fuss = app.querySelector('[data-rahmen="fuss"]');
  if (fuss && fuss.getClientRects().length) {
    const f = fuss.getBoundingClientRect();
    if (f.bottom > H + 1) b.push("Fußleiste verdeckt: ragt " + Math.round(f.bottom - H) + " px unter den Schirm");
    if (f.bottom < H - 1) b.push("Fußleiste zu hoch: " + Math.round(H - f.bottom) + " px Luft darunter");
    if (px(getComputedStyle(fuss).paddingBottom) > 0) b.push("Fußleiste: Abstand unten " + getComputedStyle(fuss).paddingBottom + " (unten gehört nichts hin)");
    if (f.height > soll("--rahmen-fuss") + 1) b.push("Fußleiste zu hoch (" + Math.round(f.height) + " statt " + soll("--rahmen-fuss") + " px)");
    for (const e of fuss.children) {
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      if (t && !fuss.contains(t)) { b.push("Fußleiste verdeckt von " + weg(t)); break; }
    }
  }
  if (seite) {
    const s = seite.getBoundingClientRect();
    if (Math.abs(s.top) > 1 || Math.abs(s.bottom - H) > 1) b.push("Leiste links nicht schirmhoch (" + Math.round(s.top) + " bis " + Math.round(s.bottom) + " statt 0 bis " + H + " px)");
    if (seite.scrollHeight > seite.clientHeight + 1 || seite.scrollWidth > seite.clientWidth + 1) b.push("Leiste links läuft über");
    for (const e of seite.querySelectorAll("button")) {
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      if (!t || !seite.contains(t)) { b.push("Leiste links verdeckt von " + (t ? weg(t) : "dem Rand")); break; }
    }
  }
  // Nutzbare Breite (HELF-70): der breiteste sichtbare Teil des Inhalts (Fläche mit Grund, Rand oder Schatten, Text,
  // Eingabe) gegen die Schirmbreite; Seitenrand plus Kartenrand plus Innenrand darf nicht zu viel verschenken
  const inhalt = app.querySelector('[data-rahmen="inhalt"]');
  if (!inhalt) b.push("kein Inhalt mit data-rahmen=inhalt");
  else {
    const W = innerWidth - seitlich - (seite?.getBoundingClientRect().width ?? 0);          // die sicheren Ränder quer zählen nicht als verschenkt (KINO-57)
    let breitest = 0, welches = null;
    for (const e of inhalt.querySelectorAll("*")) {
      const s = getComputedStyle(e);
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height || s.visibility === "hidden" || r.bottom < 0 || r.top > H) continue;
      const flaeche = (s.backgroundColor !== "rgba(0, 0, 0, 0)" && s.backgroundColor !== "transparent") || s.boxShadow !== "none"
        || px(s.borderLeftWidth) > 0 || px(s.borderRightWidth) > 0;
      const text = [...e.childNodes].some((k) => k.nodeType === 3 && k.textContent.trim());
      const feld = ["INPUT", "TEXTAREA", "SELECT", "IMG", "CANVAS", "VIDEO"].includes(e.tagName);
      if (!flaeche && !text && !feld) continue;
      // eine Fläche zählt mit ihrem Kasten; Text und Felder mit dem Platz, den ihr Behälter ihnen gibt (ein kurzer,
      // mittig gesetzter Hinweis verschenkt keine Breite)
      let links = r.left, rechts = r.right;
      if (!flaeche && e.parentElement && e.parentElement !== inhalt.parentElement) {
        const v = e.parentElement, vs = getComputedStyle(v), vr = v.getBoundingClientRect();
        links = vr.left + px(vs.borderLeftWidth) + px(vs.paddingLeft);
        rechts = vr.right - px(vs.borderRightWidth) - px(vs.paddingRight);
      }
      const w = Math.min(rechts, innerWidth) - Math.max(links, 0);
      if (w > breitest) { breitest = w; welches = e; }
    }
    if (welches && breitest / W < ${NUTZBAR_MIN}) b.push("Inhalt nutzt nur " + Math.round(breitest / W * 100) + " Prozent der Breite (" + Math.round(breitest)
      + " von " + W + " px, breitester Teil " + weg(welches) + "); Seitenrand nur einmal (--rahmen-rand), Karten ohne Außenrand");
  }
  const teile = [...document.querySelectorAll("[data-rahmen]")];
  const passt = (sel) => teile.some((t) => { try { return t.matches(sel); } catch { return false; } });
  const durch = (regeln) => { for (const r of regeln) {
    const bedingung = r.conditionText ?? r.media?.mediaText ?? "";
    if (r.cssRules && /display-mode/.test(bedingung)) {
      for (const i of r.cssRules) if (i.selectorText && passt(i.selectorText)) b.push("eigene Regel für die Web-App-Ansicht am Rahmen: @media " + bedingung + " { " + i.selectorText + " }");
    } else if (r.cssRules) durch(r.cssRules);
  } };
  for (const s of document.styleSheets) { try { durch(s.cssRules); } catch { /* fremde Datei */ } }
  return [...new Set(b)];
})()`;

// Tippen am Telefon ohne Zoom (HELF-69): jedes Eingabefeld (auch Auswahl, Textfläche, bearbeitbare Flächen wie der
// Code-Editor) mindestens 16 px, sonst vergrößert iOS beim Tippen die Seite; Zoomen mit zwei Fingern bleibt erlaubt.
const TIPPEN = `(() => {
  const b = [];
  const weg = (e) => { const t = []; for (let x = e; x && x !== document.body && t.length < 3; x = x.parentElement)
    t.unshift(x.tagName.toLowerCase() + (x.classList.length ? "." + [...x.classList].slice(0, 2).join(".") : "")); return t.join(" > "); };
  const viewport = document.querySelector('meta[name="viewport"]')?.getAttribute("content") ?? "";
  if (/maximum-scale|user-scalable\\s*=\\s*(no|0)/.test(viewport)) b.push("index.html: viewport sperrt das Zoomen (" + viewport + ")");
  const ohne = ["checkbox", "radio", "range", "hidden", "file", "color", "button", "submit", "reset", "image"];
  const felder = [...document.querySelectorAll("input, textarea, select, [contenteditable]:not([contenteditable=false])")]
    .filter((e) => !ohne.includes(e.type));
  const klein = felder.map((e) => [e, parseFloat(getComputedStyle(e).fontSize)]).filter(([, g]) => g < 16);
  for (const [e, g] of klein.slice(0, 3)) b.push("Eingabe " + weg(e) + " mit " + g + " px (unter 16 vergrößert iOS beim Tippen die Seite)");
  if (klein.length > 3) b.push("... und " + (klein.length - 3) + " weitere Eingaben unter 16 px");
  return b;
})()`;

// Telefon wie am iPhone: sichere Ränder und Fingerbedienung; am Rechner beides aus
// Ein Telefon quer (höchstens 500 Pixel hoch, KINO-57): Finger wie hoch, sichere Ränder links und rechts (Kamera-Insel)
// und unten (Home-Balken), oben keiner; so bekommt die App quer dieselbe Schale wie am iPhone
const QUER_RAENDER = { top: 0, bottom: 21, left: 59, right: 59 };
const geraetSetzen = async (b, h) => {
  const telefon = TELEFONE.find(([tb, th]) => tb === b && th === h);
  const quer = !telefon && h <= 500 && b > h;
  const raender = quer ? QUER_RAENDER : { top: telefon?.[2] ?? 0, bottom: telefon?.[3] ?? 0, left: 0, right: 0 };
  await rufe("Emulation.setSafeAreaInsetsOverride", { insets: raender });
  await rufe("Emulation.setTouchEmulationEnabled", { enabled: !!telefon || quer, maxTouchPoints: telefon || quer ? 5 : 1 });
  return !!telefon || quer;
};

// Den befundfreien Rahmenlauf für den Stand von frontend/ festhalten (nur ohne ungesicherte Änderungen dort)
const stempeln = () => {
  try {
    if (execFileSync("git", ["status", "--porcelain", "--", "frontend"], { encoding: "utf8" }).trim()) {
      console.log("Rahmen nicht festgehalten: frontend/ hat ungesicherte Änderungen (erst committen, dann prüfen)");
      return;
    }
    const baum = execFileSync("git", ["rev-parse", "HEAD:frontend"], { encoding: "utf8" }).trim();
    fs.mkdirSync(STEMPEL, { recursive: true });
    fs.writeFileSync(path.join(STEMPEL, `${baum}.json`), JSON.stringify({ app: app.kennung, basis, zeit: new Date().toISOString(),
      telefone: TELEFONE, befunde: 0 }, null, 2));
    console.log(`Rahmen für frontend ${baum.slice(0, 7)} festgehalten`);
  } catch (f) {
    console.log(`Rahmen nicht festgehalten: ${f.message.split("\n")[0]}`);
  }
};

const lage = (fest) => werte(`JSON.stringify(${JSON.stringify(fest)}.map((s) => { const e = document.querySelector(s);
  if (!e) return null; const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; }))`);

const klicken = (ziel) => werte(`(() => { let e = null; try { e = document.querySelector(${JSON.stringify(ziel)}); } catch { /* Text */ }
  e ??= [...document.querySelectorAll("button, a, [role=button]")].find((k) => k.textContent.trim().includes(${JSON.stringify(ziel)}));
  if (!e) return false; e.click(); return true; })()`);

// Spieler an eine Stelle (wie beim Abspielen): das erste Ton- oder Videoelement, mit dem Ereignis, das der Spieler hört
const zeitSetzen = (s) => werte(`(() => { const m = document.querySelector("audio, video"); if (!m) return false;
  m.currentTime = ${Number(s)}; m.dispatchEvent(new Event("timeupdate")); return true; })()`);

// In ein Feld schreiben (wie getippt) und eine Taste drücken, wie ein Mensch erst nach dem Tippen (die App verarbeitet
// die Eingabe vorher fertig)
const tippen = async ({ feld, text = "", taste = "Enter" }) => {
  const da = await werte(`(() => { const e = document.querySelector(${JSON.stringify(feld)});
    if (!e) return false; e.focus(); e.value = ${JSON.stringify(text)}; e.dispatchEvent(new Event("input", { bubbles: true })); return true; })()`);
  if (!da || !taste) return da;
  await warte(150);
  return werte(`(() => { const e = document.querySelector(${JSON.stringify(feld)}); if (!e) return false;
    e.dispatchEvent(new KeyboardEvent("keydown", { key: ${JSON.stringify(taste)}, bubbles: true })); return true; })()`);
};

// Die Marke nach einem Sprung (HELF-91): ganz im Fenster und an jedem Rand von nichts verdeckt (elementFromPoint trifft
// sie selbst, nicht einen festen Kopf, eine klebende Leiste oder den abschneidenden Rand des Rollfelds). Steht dieselbe
// Stelle mehrfach da (etwa in beiden Fassungen eines Vergleichs), genügt eine davon; liefert den Befund oder null
const markePruefen = (sel) => werte(`((sel) => {
  const marken = [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length);
  if (!marken.length) return "fehlt";
  const befund = (m) => {
    const r = m.getBoundingClientRect();
    const lage = Math.round(r.top) + " bis " + Math.round(r.bottom) + " von " + innerHeight + " px";
    if (r.top < 0 || r.bottom > innerHeight) return "außerhalb des Fensters (" + lage + ")";
    const x = r.left + Math.min(r.width / 2, 8);
    for (const y of [r.top + 1, r.top + r.height / 2, r.bottom - 1]) {
      const e = document.elementFromPoint(x, y);
      if (e !== m && !m.contains(e)) return "verdeckt von " + (e ? e.tagName.toLowerCase() + [...e.classList].slice(0, 2).map((k) => "." + k).join("") : "nichts")
        + " (" + lage + ")";
    }
    return null;
  };
  const alle = marken.map(befund);
  return alle.includes(null) ? null : alle[0] + (alle.length > 1 ? " (und " + (alle.length - 1) + " weitere ebenso)" : "");
})(${JSON.stringify(sel)})`);

// Wischen quer über die Mitte ("links" oder "rechts"), als Maus mit gedrückter Taste: kommt als Pointer-Ereignisse an
const wischen = async (richtung, breite, hoehe) => {
  const [von, nach] = richtung === "links" ? [0.7, 0.3] : [0.3, 0.7];
  const y = Math.round(hoehe / 2);
  const maus = (type, x) => rufe("Input.dispatchMouseEvent", { type, x: Math.round(x * breite), y, button: "left", buttons: 1, clickCount: 1 });
  await maus("mousePressed", von);
  for (let s = 1; s <= 5; s++) await maus("mouseMoved", von + (nach - von) * (s / 5));
  await maus("mouseReleased", nach);
};

fs.mkdirSync(ausgabe, { recursive: true });
await rufe("Page.enable");
// Gemessen wird die Web-App vom Startbildschirm, wie die sicheren Ränder (geraetSetzen) sie zeigen: dort behält die
// Startseite viewport-fit=cover; das Vorab-Skript des Rahmens (lib/rahmen-vorab.ts) nimmt es nur in Safari selbst heraus
// und gälte hier sonst als fehlend (KINO-50)
await rufe("Page.addScriptToEvaluateOnNewDocument", { source: "Object.defineProperty(navigator, 'standalone', { get: () => true });" });
await rufe("Runtime.enable");
await rufe("Page.navigate", { url: `${basis}/` });
await warte(800);
for (const seite of einstellung.seiten.filter((s) => s.abfrage)) {
  try {
    const antwort = await fetch(basis + seite.abfrage, { headers: { "X-Kellerwolke-Sitzung": token } });
    if (!antwort.ok) throw new Error(`Antwort ${antwort.status}`);
    const daten = await antwort.json();
    seite.pfad = seite.pfad.replace(/\{([^}]+)\}/g, (_, weg) => {
      const w = weg.split(".").reduce((o, k) => o?.[k], daten);
      if (w == null) throw new Error(`kein Wert für {${weg}}`);
      return encodeURIComponent(String(w));
    });
  } catch (f) {
    // ohne Daten im Probebetrieb fehlt die Seite; beim Rahmen ein Hinweis (der Rahmen ist auf jeder Seite derselbe)
    if (nurRahmen) console.log(`Hinweis: ${seite.name} ausgelassen, Pfad aus ${seite.abfrage} nicht ermittelbar (${f.message})`);
    else befunde.push(`${seite.name}: Pfad aus ${seite.abfrage} nicht ermittelbar (${f.message})`);
    seite.auslassen = true;
  }
}
await rufe("Runtime.enable");
await rufe("Log.enable");
await rufe("Audits.enable");
// Apps mit eigenem Schlüssel für das Thema (statt appkern_anzeige): "thema": {"schluessel": "...", "hell": "...", "dunkel": "..."}
const eigenesThema = einstellung.thema;
for (const thema of themen) {
  if (eigenesThema?.schluessel) {
    await werte(`localStorage.setItem(${JSON.stringify(eigenesThema.schluessel)}, ${JSON.stringify(eigenesThema[thema] ?? thema)}); true`);
  }
  await werte(`${token ? `localStorage.setItem(${JSON.stringify(`${app.kennung}_sitzung`)}, ${JSON.stringify(token)});` : ""}
    localStorage.setItem("appkern_anzeige", JSON.stringify({ schrift: "normal", thema: ${JSON.stringify(thema)} }));
    ${vorlage ? `localStorage.setItem("appkern_vorlage", ${JSON.stringify(vorlage)});` : `localStorage.removeItem("appkern_vorlage");`} true`);
  for (const [b, h] of BREITEN) {
    const telefon = b < 600 || h <= 500;   // auch ein Telefon quer
    await rufe("Emulation.setDeviceMetricsOverride", { width: b, height: h, deviceScaleFactor: telefon ? 2 : 1, mobile: telefon });
    const iphone = await geraetSetzen(b, h);
    for (const seite of einstellung.seiten) {
      if (seite.auslassen || (nur && seite.name !== nur) || (seite.nur && !seite.nur.includes(b))) continue;
      const name = `${seite.name}-${b}${h <= 500 ? `x${h}` : ""}-${thema}${vorlage ? `-${vorlage}` : ""}`;
      ansicht = name;
      try {
      // "speicher": feste Einträge im localStorage vor dem Laden (etwa ein gewähltes Layout), damit jede Seite gleich beginnt
      if (seite.speicher) await werte(`${Object.entries(seite.speicher).map(([k, v]) => `localStorage.setItem(${JSON.stringify(k)}, ${JSON.stringify(v)});`).join("")} true`);
      await rufe("Page.navigate", { url: basis + seite.pfad });
      await warte(seite.warten_ms ?? 1800);
      if (iphone && einstellung.rahmen !== false) for (const r of await werte(RAHMEN)) befunde.push(`${name}: Rahmen: ${r}`);
      if (iphone) for (const r of await werte(TIPPEN)) befunde.push(`${name}: Tippen: ${r}`);
      const m = await werte(MESSEN);
      if (m.seitlich) befunde.push(`${name}: rollt seitlich`);
      for (const u of m.ueber) befunde.push(`${name}: läuft rechts über: ${u}`);
      for (const u of m.unerreichbar ?? []) befunde.push(`${name}: nicht erreichbar, schneidet ab statt zu rollen: ${u}`);
      for (const k of m.kontrast) befunde.push(`${name}: Kontrast unter ${KONTRAST_MIN}: ${k}`);
      for (const g of m.geschnitten) befunde.push(`${name}: breiter als sein Rahmen: ${g}`);
      for (const f of m.flucht) befunde.push(`${name}: Karten einer Reihe, Fußzeilen nicht auf einer Linie: ${f}`);
      for (const f of m.ungekennzeichnet ?? []) befunde.push(`${name}: Kartenraster ohne Kennzeichen: ${f}`);
      for (const f of m.spalten ?? []) befunde.push(`${name}: Flucht: ${f}`);
      for (const f of m.kopfweg ?? []) befunde.push(`${name}: Seitenkopf bleibt beim Rollen nicht stehen: ${f}`);
      for (const f of m.kopfluecke ?? []) befunde.push(`${name}: fester Tabellenkopf deckt nicht ab: ${f}`);
      const bild = await rufe("Page.captureScreenshot", { format: "png" });
      fs.writeFileSync(path.join(ausgabe, `${name}.png`), Buffer.from(bild.result.data, "base64"));
      for (const [i, w] of (seite.wechsel ?? []).entries()) {
        const vorher = await lage(w.fest ?? []);
        const was = w.wischen ? `wischen ${w.wischen}` : w.zeit != null ? `Zeit ${w.zeit} s` : w.tippen ? `tippen in ${w.tippen.feld}` : w.klick;
        const getan = w.wischen ? (await wischen(w.wischen, b, h), true)
          : w.zeit != null ? await zeitSetzen(w.zeit) : w.tippen ? await tippen(w.tippen) : await klicken(w.klick);
        if (!getan) {
          // beim Rahmen fehlt dem Probebetrieb oft nur der Inhalt für den Wechsel: Hinweis statt Befund
          if (nurRahmen) console.log(`Hinweis: ${name}: Wechsel ${i + 1}: "${was}" nicht gefunden`);
          else befunde.push(`${name}: Wechsel ${i + 1}: "${was}" nicht gefunden`);
          break;
        }
        await warte(w.warten_ms ?? 1200);
        if (w.marke && !nurRahmen) {
          const m = await markePruefen(w.marke);
          if (m) befunde.push(`${name}: Wechsel ${i + 1} (${was}): Marke ${w.marke} ${m}`);
        }
        const nachher = await lage(w.fest ?? []);
        (w.fest ?? []).forEach((s, j) => {
          if (vorher[j] && nachher[j] && JSON.stringify(vorher[j]) !== JSON.stringify(nachher[j]))
            befunde.push(`${name}: Wechsel ${i + 1} (${was}) verschiebt ${s}: ${vorher[j]} -> ${nachher[j]}`);
        });
        const mw = await werte(MESSEN);
        if (mw.seitlich) befunde.push(`${name}-wechsel${i + 1}: rollt seitlich`);
        for (const u of mw.ueber) befunde.push(`${name}-wechsel${i + 1}: läuft rechts über: ${u}`);
        for (const u of mw.unerreichbar ?? []) befunde.push(`${name}-wechsel${i + 1}: nicht erreichbar, schneidet ab statt zu rollen: ${u}`);
        for (const k of mw.kontrast) befunde.push(`${name}-wechsel${i + 1}: Kontrast unter ${KONTRAST_MIN}: ${k}`);
        for (const g of mw.geschnitten) befunde.push(`${name}-wechsel${i + 1}: breiter als sein Rahmen: ${g}`);
        for (const f of mw.flucht) befunde.push(`${name}-wechsel${i + 1}: Karten einer Reihe, Fußzeilen nicht auf einer Linie: ${f}`);
        for (const f of mw.spalten ?? []) befunde.push(`${name}-wechsel${i + 1}: Flucht: ${f}`);
        const nach = await rufe("Page.captureScreenshot", { format: "png" });
        fs.writeFileSync(path.join(ausgabe, `${name}-wechsel${i + 1}.png`), Buffer.from(nach.result.data, "base64"));
      }
      } catch (f) {
        befunde.push(`${name}: ${f.message}`);
      }
    }
  }
}
await browser.schliesse();
if (nurRahmen && !befunde.length && !nur) stempeln();
for (const b of befunde) console.log(b);
console.log(befunde.length ? `${befunde.length} Befunde; Bilder in ${ausgabe}` : `Keine Befunde; Bilder in ${ausgabe}`);
process.exit(befunde.length ? 1 : 0);
