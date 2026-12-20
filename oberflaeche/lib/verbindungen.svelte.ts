// Verbindungen der App (Kellerwolke, Leitstelle), alle 30 s geprüft; nie zwei Prüfungen gleichzeitig, und solange
// die App selbst nicht antwortet, ruht die Prüfung (das zeigt die Schale an einer Stelle). Eine wahlweise Verbindung,
// die nicht eingerichtet ist, steht nicht in der Liste: die App kommt ohne sie aus, und die Schale zeigt nur, was gilt
// (WIKI-11); eingerichtet zählt sie wie jede andere.
import { hole } from "./api.svelte";
import { takt, type Takt } from "./takt";
import type { Verbindung } from "./typen";

const TAKT_MS = 30000;
export const verbindungen = $state<{ liste: Verbindung[]; geprueft: boolean; prueft: boolean }>(
  { liste: [], geprueft: false, prueft: false });

let laufend: Takt | null = null;
let einzeln: Promise<void> | null = null;

async function abfragen(): Promise<void> {
  verbindungen.prueft = true;
  try {
    verbindungen.liste = (await hole<Verbindung[]>("/verbindungen")).filter((v) => !(v.wahlweise && nichtEingerichtet(v)));
  } finally {
    verbindungen.prueft = false;
    verbindungen.geprueft = true;
  }
}

// Sofort prüfen (etwa "Erneut prüfen"); läuft schon eine Prüfung, gilt diese.
export function pruefen(): Promise<void> {
  if (laufend) return laufend.jetzt();
  einzeln ??= abfragen().catch(() => {}).finally(() => (einzeln = null));
  return einzeln;
}

export function verbindungenVerfolgen(): () => void {
  laufend?.stoppen();
  const dieser = takt(abfragen, TAKT_MS);
  laufend = dieser;
  return () => {
    dieser.stoppen();
    if (laufend === dieser) laufend = null;
  };
}

/** Verbindungen, die die App vermisst (nie eingetragen): ein Minisymbol im Kopf genügt, es führt zu den Einstellungen
 *  (WIKI-68). Gestörte (eingerichtet, antwortet nicht) und ausgeschaltete zeigt der Kopf mit Tastenlicht (KINO-227):
 *  gelb gestört, aus ausgeschaltet; ein eigenes Band darunter gibt es nicht mehr, es sagte dasselbe noch einmal. */
const nichtEingerichtet = (v: Verbindung): boolean => !v.ok && v.meldung === "nicht eingerichtet";
export const vermisst = (v: Verbindung): boolean => nichtEingerichtet(v);
export const abgeschaltet = (v: Verbindung): boolean => !!v.abgeschaltet;
export const gestoert = (v: Verbindung): boolean => !v.ok && !v.abgeschaltet && v.meldung !== "nicht eingerichtet";

/** Was der Kopf über gestörte und ausgeschaltete Verbindungen sagt: Text der Taste, Hinweis mit allen Meldungen,
 *  Farbe des Tastenlichts (gelb, solange eine gestört ist; sonst aus) und wohin ein Druck führt. Null: nichts zu sagen. */
export interface Stoerung {
  text: string;
  hinweis: string;
  gestoert: boolean;
  ziel: string;
}

export function stoerung(liste: Verbindung[]): Stoerung | null {
  const kaputt = liste.filter(gestoert);
  const aus = liste.filter(abgeschaltet);
  if (!kaputt.length && !aus.length) return null;
  const teile = [kaputt.length === 1 ? `${kaputt[0].name} gestört` : kaputt.length ? `${kaputt.length} gestört` : "",
                 aus.length === 1 ? `${aus[0].name} aus` : aus.length ? `${aus.length} aus` : ""].filter(Boolean);
  const betroffen = [...kaputt, ...aus];
  return {
    text: teile.join(", "),
    hinweis: betroffen.map((v) => `${v.name}: ${v.abgeschaltet ? `ausgeschaltet${v.meldung ? `, ${v.meldung}` : ""}` : v.meldung}`).join("\n"),
    gestoert: kaputt.length > 0,
    ziel: betroffen[0].ziel || "einstellungen",      // die erste gestörte geht vor
  };
}
