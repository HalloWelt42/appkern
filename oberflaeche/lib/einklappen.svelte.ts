// Kopf einklappen beim Rollen (HELF-537, Nutzer 21.12.2026: "beim Scrollen einklappen und wenn man nur etwas nach oben
// scrollt ausklappen"): rollt ein Feld der Seite nach unten, klappt der Kopf ein; schon ein kurzes Stück nach oben holt
// ihn zurück, ebenso der Anfang des Feldes. Gilt für jedes senkrecht rollende Feld unter der Wurzel (die Seite rollt in
// der Schale nie selbst, nur ihre Felder). Apps lesen `kopfZustand`, um eigene haftende Leisten mitzuführen.

/** ob der Kopf gerade eingeklappt ist (nur mit der Option `einklappen` der Schale) */
export const kopfZustand = $state({ eingeklappt: false });

const AB = 120;          // erst ab dieser Tiefe im Feld klappt etwas ein (px)
const RUNTER = 8;        // so weit nach unten, bis er einklappt
const HOCH = 6;          // so weit nach oben, bis er wiederkommt
const RUHE = 260;        // nach einem Wechsel: so lange zählt kein Rollen (die Höhe des Feldes ändert sich dabei)
const MINDEST = 240;     // Felder, die kaum über ihr Fenster hinausragen (Menüs, kurze Listen), zählen nicht

let ruheBis = 0;

function setzen(wert: boolean): void {
  if (kopfZustand.eingeklappt === wert) return;
  kopfZustand.eingeklappt = wert;
  ruheBis = performance.now() + RUHE;
}

/** `wurzel`: liefert das Element, in dem die Felder rollen (es darf beim Seitenwechsel neu entstehen) */
export function einklappenVerfolgen(wurzel: () => HTMLElement | undefined): () => void {
  const anker = new WeakMap<Element, number>();
  function rollt(e: Event): void {
    const feld = e.target;
    if (!(feld instanceof Element) || !wurzel()?.contains(feld) || feld.scrollHeight - feld.clientHeight < MINDEST) return;
    const y = feld.scrollTop;
    const vorher = anker.get(feld) ?? 0;     // ein neues Feld zählt vom Anfang (ein einziger großer Sprung klappt ein)
    if (y < AB) { anker.set(feld, y); setzen(false); return; }
    if (performance.now() < ruheBis) { anker.set(feld, y); return; }
    const d = y - vorher;
    if (d > RUNTER) { anker.set(feld, y); setzen(true); }
    else if (d < -HOCH) { anker.set(feld, y); setzen(false); }
    // weiter in die Richtung, in der er schon steht: der Anker zieht nach, damit erst die Umkehr zählt
    else if ((d > 0 && kopfZustand.eingeklappt) || (d < 0 && !kopfZustand.eingeklappt)) anker.set(feld, y);
  }
  document.addEventListener("scroll", rollt, { capture: true, passive: true });
  return () => {
    document.removeEventListener("scroll", rollt, { capture: true });
    kopfZustand.eingeklappt = false;
  };
}

/** Zeigt den Kopf wieder: bei einem Seitenwechsel und vor einem Sprung in der Seite (Inhaltsverzeichnis); das Rollen, das
 *  der Sprung auslöst, klappt ihn dann nicht gleich wieder ein (WIKI-109). */
export function kopfZeigen(): void {
  kopfZustand.eingeklappt = false;
  ruheBis = performance.now() + RUHE;
}
