// Aufgehobener Ton beim Vorlesen (HELF-537, wie in Klartext): Ist "Aufnahme behalten" an (Taste der Vorleseleiste),
// bleibt jeder gesprochene Satz im Gerät. Liest der Vorleser denselben Text mit derselben Stimme, demselben Tempo und
// derselben Sprache noch einmal, spielt das Aufgehobene sofort, und nur das Fehlende wird neu gesprochen.
//
// Gespeichert wird je Satz unter dem Schlüssel des Laufs (SHA-256 über Weg, Auftrag, Stimme und Tempo) und seiner
// Nummer im ganzen Text: Ändert sich ein Wort, passt der Schlüssel nicht mehr, und der Text wird neu gesprochen. Dazu
// ein Kopf je Lauf (Zahl der Sätze im ganzen Text, was der Weg kann), damit Vorab und Leiste den Anteil kennen, ohne
// Ton zu lesen. Jeder Satz trägt außerdem die Prüfsumme nur des Textes: so zählt und löscht die Leiste die Aufnahme
// eines Textes in jeder Stimme und jedem Tempo. Nichts verschwindet von selbst.
import type { VorlesePlan, VorleseSatz } from "./vorlesen.svelte";

const NAME = "appkern-vorlesen";
const SAETZE = "saetze";
const KOEPFE = "koepfe";

/** Was einen Lauf eindeutig macht: Weg, Inhalt des Auftrags ohne Stelle und Tempo (Text, Sprache), Stimme, Tempo */
export interface TonAuftrag { pfad: string; inhalt: Record<string, unknown>; stimme: string; tempo: number }

/** Ein aufgehobener Satz */
export interface SatzTon { satz: VorleseSatz; ton: ArrayBuffer }

interface SatzEintrag { id: string; lauf: string; text: string; nr: number; satz: VorleseSatz; ton: ArrayBuffer; bytes: number }
interface Kopf { lauf: string; text: string; plan: VorlesePlan }

/** Umfang der Aufnahme eines Textes auf diesem Gerät (alle Stimmen und Tempi) */
export interface TonStand { saetze: number; bytes: number }

async function summe(wert: unknown): Promise<string> {
  const roh = new TextEncoder().encode(JSON.stringify(wert));
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", roh)), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Schlüssel eines Laufs und Prüfsumme nur des Textes (samt Weg) */
export async function tonSchluessel(a: TonAuftrag): Promise<{ lauf: string; text: string }> {
  const [lauf, text] = await Promise.all([summe([a.pfad, a.inhalt, a.stimme, a.tempo]), summe([a.pfad, a.inhalt])]);
  return { lauf, text };
}

/** Ist der Speicher im Gerät da (privates Fenster, alte Browser)? Ohne ihn wird einfach nichts aufgehoben. */
export function tonablageMoeglich(): boolean {
  return typeof indexedDB !== "undefined" && !!globalThis.crypto?.subtle;
}

let offen: Promise<IDBDatabase> | null = null;

function oeffnen(): Promise<IDBDatabase> {
  offen ??= new Promise((fertig, fehler) => {
    const anfrage = indexedDB.open(NAME, 1);
    anfrage.onupgradeneeded = () => {
      const db = anfrage.result;
      const saetze = db.createObjectStore(SAETZE, { keyPath: "id" });
      saetze.createIndex("lauf", "lauf");
      saetze.createIndex("text", "text");
      db.createObjectStore(KOEPFE, { keyPath: "lauf" }).createIndex("text", "text");
    };
    anfrage.onsuccess = () => fertig(anfrage.result);
    anfrage.onerror = () => {
      offen = null;
      fehler(anfrage.error);
    };
  });
  return offen;
}

function warten<T>(anfrage: IDBRequest<T>): Promise<T> {
  return new Promise((fertig, fehler) => {
    anfrage.onsuccess = () => fertig(anfrage.result);
    anfrage.onerror = () => fehler(anfrage.error);
  });
}

async function speicher(name: string, modus: IDBTransactionMode = "readonly"): Promise<IDBObjectStore> {
  return (await oeffnen()).transaction(name, modus).objectStore(name);
}

export const tonablage = {
  /** Ein aufgehobener Satz des Laufs, sonst null */
  async holen(lauf: string, nr: number): Promise<SatzTon | null> {
    try {
      const e = await warten((await speicher(SAETZE)).get(`${lauf}:${nr}`)) as SatzEintrag | undefined;
      return e ? { satz: e.satz, ton: e.ton } : null;
    } catch {
      return null;
    }
  },

  /** Hebt einen Satz auf. Scheitert das (Speicher voll), bleibt nur dieser Satz ungespeichert. */
  async ablegen(schluessel: { lauf: string; text: string }, satz: VorleseSatz, ton: ArrayBuffer): Promise<void> {
    try {
      const e: SatzEintrag = { id: `${schluessel.lauf}:${satz.nr}`, lauf: schluessel.lauf, text: schluessel.text, nr: satz.nr, satz, ton, bytes: ton.byteLength };
      await warten((await speicher(SAETZE, "readwrite")).put(e));
    } catch {
      // ohne Ablage liest der Vorleser wie bisher
    }
  },

  /** Merkt, was der Weg über den ganzen Text sagt (Zahl der Sätze, Springen, Tempo) */
  async planMerken(schluessel: { lauf: string; text: string }, plan: VorlesePlan): Promise<void> {
    try {
      await warten((await speicher(KOEPFE, "readwrite")).put({ lauf: schluessel.lauf, text: schluessel.text, plan: { ...plan, ab: 0 } } satisfies Kopf));
    } catch {
      // ohne Kopf zählt die Leiste nur, was sie sieht
    }
  },

  /** Der gemerkte Plan eines Laufs, sonst null */
  async plan(lauf: string): Promise<VorlesePlan | null> {
    try {
      return ((await warten((await speicher(KOEPFE)).get(lauf))) as Kopf | undefined)?.plan ?? null;
    } catch {
      return null;
    }
  },

  /** Die Nummern der aufgehobenen Sätze eines Laufs */
  async nummern(lauf: string): Promise<Set<number>> {
    try {
      const schluessel = await warten((await speicher(SAETZE)).index("lauf").getAllKeys(lauf)) as string[];
      return new Set(schluessel.map((s) => Number(s.slice(s.lastIndexOf(":") + 1))));
    } catch {
      return new Set();
    }
  },

  /** Umfang der Aufnahme eines Textes (alle Stimmen und Tempi) */
  async stand(text: string): Promise<TonStand> {
    try {
      const alle = await warten((await speicher(SAETZE)).index("text").getAll(text)) as SatzEintrag[];
      return { saetze: alle.length, bytes: alle.reduce((n, e) => n + e.bytes, 0) };
    } catch {
      return { saetze: 0, bytes: 0 };
    }
  },

  /** Löscht die Aufnahme eines Textes (alle Stimmen und Tempi). Der Text selbst bleibt, wie er ist. */
  async entfernen(text: string): Promise<void> {
    const db = await oeffnen();
    const t = db.transaction([SAETZE, KOEPFE], "readwrite");
    for (const [name, index] of [[SAETZE, "text"], [KOEPFE, "text"]] as const) {
      const s = t.objectStore(name);
      for (const k of await warten(s.index(index).getAllKeys(text))) s.delete(k);
    }
    await new Promise<void>((fertig, fehler) => {
      t.oncomplete = () => fertig();
      t.onerror = () => fehler(t.error);
    });
  },
};
