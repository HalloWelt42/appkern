// Womit aufgenommen wird: Format, Qualität, Kanäle und was der Browser am Ton richten darf (HELF-713). Die Wahl gilt je
// Gerät und App. Hier steht auch, was sie kostet: Verbrauch je Sekunde, freier Platz und wie lange er reicht.
//
// Der Browser schreibt Opus oder AAC; WAV und FLAC entstehen aus dem unveränderten Ton (Rekorder in pcm.ts). Kann er das
// gewählte Format nicht selbst, nimmt er mit derselben Datenrate auf, und die App wandelt nach dem Hochladen um.

export type TonFormat = "opus" | "mp3" | "m4a" | "flac" | "wav";
export type TonStufe = "sprache" | "gut" | "sehr_gut";

export interface TonWahl {
  format: TonFormat;
  stufe: TonStufe;           // ohne Bedeutung für WAV und FLAC, die sind immer verlustfrei
  kanaele: 1 | 2;
  rauschen: boolean;         // Rauschen mindern
  ausgleich: boolean;        // Lautstärke ausgleichen
}

/** Was die App nach dem Hochladen daraus machen soll; ohne `kbit` verlustfrei */
export interface TonZiel { format: TonFormat; kbit: number | null; kanaele: 1 | 2 }

export const TONWAHL_VORGABE: Readonly<TonWahl> = { format: "mp3", stufe: "sprache", kanaele: 1, rauschen: false, ausgleich: true };

export const TON_FORMATE: { wert: TonFormat; titel: string }[] = [
  { wert: "opus", titel: "Opus" }, { wert: "mp3", titel: "MP3" }, { wert: "m4a", titel: "M4A" }, { wert: "flac", titel: "FLAC" }, { wert: "wav", titel: "WAV" }];
export const TON_STUFEN: { wert: TonStufe; titel: string }[] = [
  { wert: "sprache", titel: "Sprache" }, { wert: "gut", titel: "Gut" }, { wert: "sehr_gut", titel: "Sehr gut" }];

// Kilobit je Sekunde: [mono, stereo]
const KBIT: Record<"opus" | "mp3" | "m4a", Record<TonStufe, [number, number]>> = {
  opus: { sprache: [32, 48], gut: [64, 96], sehr_gut: [96, 160] },
  mp3: { sprache: [64, 96], gut: [128, 192], sehr_gut: [192, 320] },
  m4a: { sprache: [64, 96], gut: [96, 160], sehr_gut: [160, 256] },
};
export const PCM_RATE = 48000;
const PCM_BYTES = 2;         // 16 Bit

export const verlustfrei = (f: TonFormat): boolean => f === "wav" || f === "flac";

export function tonZiel(w: TonWahl): TonZiel {
  return { format: w.format, kanaele: w.kanaele, kbit: verlustfrei(w.format) ? null : KBIT[w.format as "mp3"][w.stufe][w.kanaele - 1] };
}

/** Bytes je Sekunde; bei FLAC die Obergrenze, denn wie viel es spart, hängt vom Ton ab */
export function tonVerbrauch({ kbit, kanaele }: TonZiel, rate = PCM_RATE): number {
  return kbit === null ? rate * PCM_BYTES * kanaele : (kbit * 1000) / 8;
}

/** Die gespeicherte Wahl über der Vorgabe; Unbekanntes nimmt die Vorgabe */
export function tonwahlLesen(roh: unknown): TonWahl {
  const g = (roh && typeof roh === "object" ? roh : {}) as Partial<Record<keyof TonWahl, unknown>>;
  const v = TONWAHL_VORGABE;
  return {
    format: TON_FORMATE.some((f) => f.wert === g.format) ? (g.format as TonFormat) : v.format,
    stufe: TON_STUFEN.some((s) => s.wert === g.stufe) ? (g.stufe as TonStufe) : v.stufe,
    kanaele: g.kanaele === 1 || g.kanaele === 2 ? g.kanaele : v.kanaele,
    rauschen: typeof g.rauschen === "boolean" ? g.rauschen : v.rauschen,
    ausgleich: typeof g.ausgleich === "boolean" ? g.ausgleich : v.ausgleich,
  };
}

/** Die Wahl einer App, auf dem Gerät gemerkt */
export class Tonwahl {
  wahl = $state<TonWahl>({ ...TONWAHL_VORGABE });
  /** freier Platz für diese App auf dem Gerät in Bytes; null, wenn der Browser ihn nicht nennt */
  frei = $state<number | null>(null);
  readonly verbrauch = $derived(tonVerbrauch(tonZiel(this.wahl)));
  readonly reicht_s = $derived(this.frei === null ? null : this.frei / this.verbrauch);
  readonly #merker: string;

  constructor(app: string) {
    this.#merker = `${app}_tonwahl`;
    try {
      this.wahl = tonwahlLesen(JSON.parse(localStorage.getItem(this.#merker) ?? "null"));
    } catch {
      // ohne Speicher gilt die Vorgabe
    }
  }

  setzen(teil: Partial<TonWahl>): void {
    this.wahl = { ...this.wahl, ...teil };
    try {
      localStorage.setItem(this.#merker, JSON.stringify(this.wahl));
    } catch {
      // nur für diese Seite
    }
  }

  async messen(): Promise<void> {
    try {
      const { quota, usage } = await navigator.storage.estimate();
      this.frei = quota === undefined ? null : Math.max(0, quota - (usage ?? 0));
    } catch {
      this.frei = null;
    }
  }
}
