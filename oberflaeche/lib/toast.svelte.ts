// Kurze Meldungen der Schale (KINO-234; Nutzer: "solche braunen Balken in Zukunft nicht mehr anzeigen, eher als dezenter
// Status und kurz ein Toast, das stört das Layout"). Ein Toast schwebt über der Seite, verschiebt nichts und verschwindet
// nach seiner Dauer von selbst; der dauerhafte Stand gehört dezent an seinen Ort (Kopf, Zeile, Lampe). Dieselbe Meldung
// erscheint nicht doppelt, solange sie noch steht: sie wird nur verlängert.

export type ToastArt = "info" | "gut" | "warn";

export interface Toast {
  nr: number;
  text: string;
  art: ToastArt;
}

const DAUER_MS = 5000;

export const toasts = $state<Toast[]>([]);

let zaehler = 0;
const wecker = new Map<number, ReturnType<typeof setTimeout>>();

export function toastSchliessen(nr: number): void {
  const i = toasts.findIndex((t) => t.nr === nr);
  if (i >= 0) toasts.splice(i, 1);
  clearTimeout(wecker.get(nr));
  wecker.delete(nr);
}

function weckerStellen(nr: number, dauerMs: number): void {
  clearTimeout(wecker.get(nr));
  wecker.set(nr, setTimeout(() => toastSchliessen(nr), dauerMs));
}

// Eine Meldung kurz zeigen; `dauerMs` wie lange (Vorgabe 5 s).
export function toast(text: string, art: ToastArt = "info", dauerMs = DAUER_MS): void {
  if (!text) return;
  const steht = toasts.find((t) => t.text === text);
  if (steht) {
    weckerStellen(steht.nr, dauerMs);
    return;
  }
  const nr = ++zaehler;
  toasts.push({ nr, text, art });
  weckerStellen(nr, dauerMs);
}
