// Eine Aufnahme stückweise zum Backend der App bringen (HELF-719): schon während sie läuft und danach, was noch fehlt. Der
// Weg gehört der App (`AufnahmeEinrichtung.server`): PUT <pfad>/<id> meldet die Aufnahme und antwortet {lueckenlos,
// endgueltig, aufnahme_id}, PUT <pfad>/<id>/stuecke/<nr> bringt ein Stück, POST <pfad>/<id>/abschliessen macht eine Datei
// daraus (409 mit {fehlend}, wenn Stücke fehlen), DELETE <pfad>/<id> verwirft. Jeder Schritt darf wiederholt werden.
// Eigene Anfragen statt `hole`: ein Fehler hier (auch eine abgelaufene Anmeldung) darf die Aufnahme nie stören.
import { token } from "./api.svelte";

const LEBENSZEICHEN_MS = 30_000;
const ERSTE_PAUSE_MS = 2_000;
const LAENGSTE_PAUSE_MS = 30_000;
const ZEITGRENZE_MS = 30_000;
const NEBENEINANDER = 4;            // beim Nachreichen, wenn nichts mehr aufgenommen wird
const VERSUCHE = 3;

export type Lesen = (nr: number) => Promise<Blob | ArrayBuffer>;

interface Angekommen { lueckenlos: number; endgueltig: boolean; aufnahme_id: string | null }

class Abgelehnt extends Error {
  constructor(readonly status: number, meldung: string, readonly fehlend: number[] = []) {
    super(meldung);
  }
}

async function anfrage<T>(methode: string, weg: string, koerper?: unknown, halt?: AbortSignal): Promise<T | null> {
  const roh = koerper instanceof Blob || koerper instanceof ArrayBuffer;
  const abbruch = new AbortController();
  const uhr = setTimeout(() => abbruch.abort(), ZEITGRENZE_MS);
  halt?.addEventListener("abort", () => abbruch.abort(), { once: true });
  try {
    const antwort = await fetch(`/api/v1${weg}`, { method: methode, signal: abbruch.signal,
      headers: { "X-Kellerwolke-Sitzung": token(), ...(koerper === undefined ? {} : { "Content-Type": roh ? "application/octet-stream" : "application/json" }) },
      body: koerper === undefined ? undefined : roh ? (koerper as BodyInit) : JSON.stringify(koerper) });
    const daten = await antwort.json().catch(() => null) as (T & { detail?: unknown; fehlend?: number[] }) | null;
    if (!antwort.ok) throw new Abgelehnt(antwort.status, typeof daten?.detail === "string" ? daten.detail : `Fehler ${antwort.status}`, daten?.fehlend);
    return daten;
  } catch (f) {
    if (f instanceof Abgelehnt) throw f;
    throw new Abgelehnt(0, "Keine Verbindung zur App");
  } finally {
    clearTimeout(uhr);
  }
}

const schlafen = (ms: number) => new Promise<void>((ok) => setTimeout(ok, ms));

/** Schickt während der Aufnahme jedes neue Stück; reißt die Verbindung ab, holt er auf, sobald sie wieder da ist. */
export class Stueckversand {
  #weg: string;
  #ende = false;
  #halt = new AbortController();
  #wecken: (() => void) | null = null;
  #lauf: Promise<void>;
  #anzahl = 0;

  constructor(weg: string, private kopf: () => unknown, private lesen: Lesen, private melden: (gesichert: boolean) => void) {
    this.#weg = weg;
    addEventListener("online", this.#wach);
    this.#lauf = this.#senden();
  }

  /** So viele Stücke liegen jetzt bereit */
  bereit(anzahl: number): void {
    this.#anzahl = anzahl;
    this.#wach();
  }

  /** Hört auf zu senden, auch mitten in einer Anfrage: `abschliessen` schickt das Stück dann noch einmal */
  async halt(): Promise<void> {
    this.#ende = true;
    this.#halt.abort();
    removeEventListener("online", this.#wach);
    this.#wach();
    await this.#lauf;
  }

  #wach = (): void => {
    this.#wecken?.();
  };

  #warten(ms: number): Promise<void> {
    if (this.#ende) return Promise.resolve();
    return new Promise((ok) => {
      const uhr = setTimeout(() => this.#wecken?.(), ms);
      this.#wecken = () => {
        clearTimeout(uhr);
        this.#wecken = null;
        ok();
      };
    });
  }

  async #senden(): Promise<void> {
    let naechstes = 0;
    let gemeldet = "";
    let zuletzt = 0;
    let pause = ERSTE_PAUSE_MS;
    while (!this.#ende) {
      try {
        const kopf = this.kopf();
        const jetzt = JSON.stringify(kopf);
        if (jetzt !== gemeldet || performance.now() - zuletzt >= LEBENSZEICHEN_MS) {
          const da = await anfrage<Angekommen>("PUT", this.#weg, kopf, this.#halt.signal);
          naechstes = Math.min(da?.lueckenlos ?? 0, this.#anzahl);
          gemeldet = jetzt;
          zuletzt = performance.now();
        }
        while (naechstes < this.#anzahl && !this.#ende) {
          await anfrage("PUT", `${this.#weg}/stuecke/${naechstes}`, await this.lesen(naechstes), this.#halt.signal);
          naechstes++;
          zuletzt = performance.now();
        }
        this.melden(true);
        pause = ERSTE_PAUSE_MS;
        if (naechstes >= this.#anzahl) await this.#warten(LEBENSZEICHEN_MS);
      } catch {
        // auch "kennt der Server nicht": beim nächsten Mal neu melden, dann sagt er, ab wo er etwas braucht
        gemeldet = "";
        this.melden(false);
        const bis = performance.now() + pause;
        // neue Stücke wecken auf, ohne Verbindung soll trotzdem nicht jedes sofort anklopfen
        while (!this.#ende && performance.now() < bis) await this.#warten(bis - performance.now());
        pause = Math.min(LAENGSTE_PAUSE_MS, pause * 2);
      }
    }
  }
}

async function beharrlich<T>(tun: () => Promise<T>): Promise<T> {
  for (let versuch = 1; ; versuch++) {
    try {
      return await tun();
    } catch (f) {
      const wieder = f instanceof Abgelehnt && (f.status === 0 || f.status >= 502);
      if (!wieder || versuch >= VERSUCHE) throw f;
      await schlafen(1000 * versuch);
    }
  }
}

/** Reicht nach, was fehlt, und lässt die Aufnahme zusammensetzen; liefert ihre Kennung in der App (null: sie war leer). */
export async function abschliessen(weg: string, kopf: unknown, anzahl: number, lesen: Lesen): Promise<string | null> {
  const da = await beharrlich(() => anfrage<Angekommen>("PUT", weg, kopf));
  if (da?.endgueltig) return da.aufnahme_id;
  let offen = Array.from({ length: Math.max(0, anzahl - (da?.lueckenlos ?? 0)) }, (_, i) => (da?.lueckenlos ?? 0) + i);
  for (let runde = 1; ; runde++) {
    const reihe = offen[Symbol.iterator]();
    await Promise.all(Array.from({ length: NEBENEINANDER }, async () => {
      for (const nr of reihe) await beharrlich(async () => anfrage("PUT", `${weg}/stuecke/${nr}`, await lesen(nr)));
    }));
    try {
      return (await beharrlich(() => anfrage<{ aufnahme_id: string | null }>("POST", `${weg}/abschliessen`, { anzahl, kopf })))?.aufnahme_id ?? null;
    } catch (f) {
      if (!(f instanceof Abgelehnt) || !f.fehlend.length || runde >= VERSUCHE) throw f;
      offen = f.fehlend;
    }
  }
}

export const verwerfenAufServer = (weg: string) => anfrage("DELETE", weg);
