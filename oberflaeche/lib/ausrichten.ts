// Neu ausrichten nach dem Drehen am Telefon (KINO-252, Nutzer: "fast nie mehr was bedienbar, wenn man 2 mal dreht, ich
// muss dann immer per Hand neu ausrichten"). iOS behält nach dem Drehen mitunter Vergrößerung oder Verschiebung der alten
// Lage: Festes und Gerolltes sitzen versetzt, Tippen trifft daneben (WebKit 235684, offen, ohne Abhilfe dort). Der Rahmen
// (stil/rahmen.css) rollt nie, seine richtige Lage ist also immer der Ursprung. Darum stellt dieser Baustein nach jedem
// Drehen die Lage her, die sonst der Finger herstellt: Vergrößerung 1, Verschiebung 0, einmal einen Pixel hin und zurück.
//
// Gestartet mit `geraetStarten` (jede App mit der Schale); Apps mit eigener Schale rufen `ausrichtenStarten` einmal auf.
// Solange ein Feld den Fokus hat, bleibt alles stehen (iOS schiebt die Seite dann mit Absicht über die Tastatur) und wird
// nachgeholt, wenn es ihn abgibt. Was versetzt war, steht im Protokoll der App (`anzeige.drehen`), damit ein echter Fall
// auszuwerten ist; ohne Befund entsteht kein Eintrag.
import { hole } from "./api.svelte";

const STUFEN_MS = [60, 350, 900];      // iOS liefert die neuen Maße verspätet: gleich, nach der Drehung, zur Sicherheit
const RUCK_STUFE = 1;                  // auf dieser Stufe der Ruck, auch wenn nichts versetzt gemeldet wird
const BERUEHRUNG_FRIST_MS = 10_000;    // so lange zählt die erste Berührung nach dem Drehen zur Messung
const LOESEN_MS = 500;
const SPIEL_PX = 1;                    // Rundung; erst darüber gilt etwas als versetzt
const SPIEL_BERUEHRUNG_PX = 4;
// Felder, die eine Tastatur öffnen (ein Regler oder Schalter hält zwar den Fokus, aber keine Tastatur)
const TIPPFELD = "input:not([type=range], [type=checkbox], [type=radio], [type=button], [type=submit], [type=file], [type=color]), textarea, select, [contenteditable]:not([contenteditable='false'])";

type Haltung = "hoch" | "quer";
const haltung = (): Haltung => (matchMedia("(orientation: landscape)").matches ? "quer" : "hoch");
const alsApp = () => matchMedia("(display-mode: standalone)").matches || (navigator as Navigator & { standalone?: boolean }).standalone === true;
const tippt = () => !!document.activeElement?.matches(TIPPFELD);
const vergroessert = () => Math.abs((window.visualViewport?.scale ?? 1) - 1) > 0.01;
const bild = () => new Promise<void>((weiter) => requestAnimationFrame(() => weiter()));

// Teile des Rahmens, die nie rollen dürfen; iOS verschiebt auch sie, wenn es etwas in Sicht holt
const festeTeile = () => [document.documentElement, document.body, ...document.querySelectorAll<HTMLElement>("[data-rahmen]")]
  .filter((e) => (e.scrollTop || e.scrollLeft) && !/auto|scroll/.test(getComputedStyle(e).overflowY));

/** was gegenüber dem Ursprung versetzt ist, in Worten fürs Protokoll; leer heißt: alles sitzt */
function versatz(): string[] {
  const s = window.visualViewport, liste: string[] = [];
  if (s && vergroessert()) liste.push(`Vergrößerung ${s.scale.toFixed(2)}`);
  if (s && (Math.abs(s.offsetLeft) > SPIEL_PX || Math.abs(s.offsetTop) > SPIEL_PX)) liste.push(`Sicht um ${Math.round(s.offsetLeft)}/${Math.round(s.offsetTop)} px verschoben`);
  if (Math.abs(scrollX) > SPIEL_PX || Math.abs(scrollY) > SPIEL_PX) liste.push(`Seite um ${Math.round(scrollX)}/${Math.round(scrollY)} px gerollt`);
  for (const e of festeTeile()) if (e !== document.documentElement && e !== document.body) liste.push(`${e.dataset.rahmen} um ${Math.round(e.scrollLeft)}/${Math.round(e.scrollTop)} px gerollt`);
  const r = document.querySelector("[data-rahmen='app']")?.getBoundingClientRect();
  if (r && (Math.abs(r.top) > SPIEL_PX || Math.abs(r.left) > SPIEL_PX || Math.abs(r.width - innerWidth) > SPIEL_PX || Math.abs(r.height - innerHeight) > SPIEL_PX))
    liste.push(`App bei ${Math.round(r.left)}/${Math.round(r.top)}, ${Math.round(r.width)} x ${Math.round(r.height)} statt ${innerWidth} x ${innerHeight}`);
  return liste;
}

/** Rollstände an den Ursprung */
function anDenUrsprung(): void {
  for (const e of festeTeile()) { e.scrollTop = 0; e.scrollLeft = 0; }
  scrollTo(0, 0);
}

/** einen Pixel rollen und zurück: iOS gleicht dabei die Lage der Ebenen und der Berührungen ab, wie beim Schieben von Hand */
async function ruck(): Promise<void> {
  const wurzel = document.documentElement, vorher = wurzel.style.height;
  wurzel.style.height = "calc(100% + 1px)";
  scrollTo(0, 1);
  await bild();
  scrollTo(0, 0);
  wurzel.style.height = vorher;
  await bild();
}

/** Vergrößerung auf 1: die Grenzen gelten nur, bis sie gewirkt haben (der Browser braucht dafür mal eins, mal mehrere
    Bilder), höchstens LOESEN_MS; danach geht das Zoomen mit zwei Fingern wieder. */
let viewportVorher: string | null = null;
async function vergroesserungLoesen(): Promise<void> {
  const meta = document.querySelector<HTMLMetaElement>("meta[name='viewport']");
  if (!meta || viewportVorher !== null) return;
  viewportVorher = meta.content;
  meta.content = `${viewportVorher}, minimum-scale=1, maximum-scale=1`;
  const bis = performance.now() + LOESEN_MS;
  do await bild(); while (vergroessert() && performance.now() < bis);
  meta.content = viewportVorher;
  viewportVorher = null;
}

// Abstand zwischen Schirm- und Seitenpunkt einer Berührung, je Haltung vor dem Fehler gemerkt: weicht er nach dem Drehen
// ab, kommen Berührungen versetzt an. Nur als App vom Startbildschirm, in Safari wandert er mit der Adressleiste.
const abstandGemerkt: Partial<Record<Haltung, number>> = {};
let fensterGemerkt: Partial<Record<Haltung, number>> = {};

export interface Drehbefund { haltung: Haltung; als_app: boolean; vorher: string[]; nachher: string[]; beruehrung_px: number | null; fenster: string; geraet: string }

let offen: { vorher: Set<string>; nachher: string[]; uhr: ReturnType<typeof setTimeout> } | null = null;
function melden(beruehrung_px: number | null): void {
  if (!offen) return;
  const { vorher, nachher, uhr } = offen;
  clearTimeout(uhr);
  offen = null;
  if (!vorher.size && !nachher.length && beruehrung_px === null) return;
  const befund: Drehbefund = { haltung: haltung(), als_app: alsApp(), vorher: [...vorher], nachher, beruehrung_px, fenster: `${innerWidth} x ${innerHeight}`, geraet: navigator.userAgent.slice(0, 300) };
  void hole("/protokoll/drehen", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(befund) }).catch(() => { /* nur eine Messung */ });
}

let uhren: ReturnType<typeof setTimeout>[] = [];
let nachholen = false;
function gedreht(): void {
  uhren.forEach(clearTimeout);
  if (offen) clearTimeout(offen.uhr);
  offen = null;
  const gesehen = new Set<string>();
  uhren = STUFEN_MS.map((ms, stufe) => setTimeout(() => void (async () => {
    if (tippt()) { nachholen = true; return; }
    versatz().forEach((v) => gesehen.add(v));
    if (vergroessert()) await vergroesserungLoesen();
    anDenUrsprung();
    if (stufe === RUCK_STUFE) await ruck();
    if (stufe < STUFEN_MS.length - 1) return;
    await bild();
    const nachher = versatz(), h = haltung(), hoehe = fensterGemerkt[h];
    if (alsApp() && hoehe && hoehe - innerHeight > SPIEL_PX) nachher.push(`Fenster ${innerHeight} statt ${hoehe} px hoch`);
    fensterGemerkt[h] = Math.max(hoehe ?? 0, innerHeight);
    offen = { vorher: gesehen, nachher, uhr: setTimeout(() => melden(null), BERUEHRUNG_FRIST_MS) };
  })(), ms));
}

function beruehrt(e: PointerEvent): void {
  if (e.pointerType !== "touch" || !e.isPrimary || !alsApp()) return;
  const h = haltung(), abstand = e.screenY - e.clientY, soll = abstandGemerkt[h];
  if (!offen) { abstandGemerkt[h] ??= abstand; return; }
  const daneben = soll === undefined ? 0 : Math.round(abstand - soll);
  melden(Math.abs(daneben) > SPIEL_BERUEHRUNG_PX ? daneben : null);
}

/** das Feld gab den Fokus ab: nachholen, was wegen der Tastatur liegen blieb */
function losgelassen(): void {
  if (nachholen) setTimeout(() => { if (nachholen && !tippt()) { nachholen = false; gedreht(); } }, STUFEN_MS[0]);
}

let laeuft = false;
/** einmal beim Start der App; ohne Finger (Rechner) tut es nichts */
export function ausrichtenStarten(): void {
  if (laeuft || !matchMedia("(pointer: coarse)").matches) return;
  laeuft = true;
  fensterGemerkt = { [haltung()]: innerHeight };
  // iOS meldet das Drehen am Fenster, andere am Schirm; doppelte Meldungen beginnen nur von vorn
  addEventListener("orientationchange", gedreht);
  screen.orientation?.addEventListener?.("change", gedreht);
  addEventListener("focusout", losgelassen);
  addEventListener("pointerdown", beruehrt, { capture: true, passive: true });
}
