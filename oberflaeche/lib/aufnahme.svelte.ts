// Aufnehmen im Browser (gemeinsamer Baustein; die App richtet ihn mit `aufnahmeEinrichten` ein).
//
// Das Mikrofon läuft über eine Audio-Weiche (AudioContext): Quelle -> Pegel, Quelle -> Rekorder, Quelle -> Mitschrift.
// So lässt sich die Quelle auch während der Aufnahme umschalten, ohne dass die Aufnahme abreißt.
// Der Rekorder liefert alle zwei Sekunden ein Stück, das sofort in den Gerätespeicher (IndexedDB) geht: eine Aufnahme
// übersteht ein Neuladen oder einen Absturz und lässt sich danach noch hochladen. Nach dem Beenden wird sie eine Datei;
// erst wenn sie in der Kellerwolke liegt, verschwindet sie vom Gerät. Transkribiert wird nur, wenn der Nutzer es will.
// Nennt die App einen Weg (`server`), geht jedes Stück zusätzlich gleich ans Backend (stueckversand.ts): dann übersteht die
// Aufnahme auch ein verlorenes Gerät. Ohne Verbindung läuft sie weiter und das Fehlende kommt nach.
// Die Live-Mitschrift schneidet den Ton an Sprechpausen in Stücke (höchstens 15 s), wandelt sie in 16 kHz WAV und
// schickt sie nacheinander an den Hördienst der App (Feld "datei", Antwort {text}); der Text erscheint, während weiter
// aufgenommen wird. Ohne Hördienst gibt es keine Live-Mitschrift. Eine Spracheingabe (nur Text, keine Datei) beendet,
// wartet mit `mitschriftAbwarten` auf das letzte Stück und verwirft die Aufnahme danach.
// Während der Aufnahme bleibt der Bildschirm an (soweit der Browser das erlaubt) und die App lädt nicht neu.
import { token } from "./api.svelte";
import { arbeit } from "./arbeit.svelte";
import { mitschnitt, wavKopf, type PcmArt } from "./pcm";
import { abschliessen as abschliessenAufServer, Stueckversand, verwerfenAufServer, type Lesen } from "./stueckversand";
import { tonZiel, verlustfrei, type TonWahl, type TonZiel } from "./tonwahl.svelte";

const STUECK_MS = 2000;
const PEGEL = 400;            // Verlauf des Pegels (alle 100 ms ein Wert); angezeigt wird, was in die Breite passt
const ZIEL_RATE = 16000;
const LIVE_MIN_S = 5;
const LIVE_MAX_S = 15;
const STILLE_S = 0.45;
const STILLE_PEGEL = 0.012;
// so viel Hörbares braucht ein Stück, damit es an den Hördienst geht: aus reiner Stille erfindet er Sätze (UEB-2)
const GESPROCHEN_MIN_S = 0.1;
// Pegel in Dezibel wie ein Aussteuerungsmesser: -60 dB ist leer, 0 dB voll; unter -50 dB gilt als still
const PEGEL_UNTEN_DB = -60;
const STILL_DB = -50;
const STILL_MELDEN_MS = 3000;

// `name` ist der getippte ohne Endung; leer gilt der vorgeschlagene. Alles Weitere reicht der Baustein nur durch.
export type ServerAngaben = { name?: string } & Record<string, unknown>;

export interface AufnahmeEinrichtung {
  app: string;              // Name der App: Gerätespeicher "<app>-aufnahmen", gemerktes Mikrofon "<app>_mikrofon"
  hoeren: string | null;    // Hördienst der App für die Live-Mitschrift (Pfad unter /api/v1, etwa "/hoeren"); null: ohne
  name: string;             // Anfang vorgeschlagener Namen ("Sprachnotiz 2026-10-18 14-05")
  ton?: () => TonWahl;      // Format, Qualität und Kanäle (Tonwahl); ohne: wie der Browser es von sich aus macht
  // Stücke schon während der Aufnahme ans Backend: Weg unter /api/v1 und was es außer Name, Typ, Format und Marken wissen
  // muss (der getippte Name, der Ordner); ohne bleibt die Aufnahme bis zum Hochladen nur auf dem Gerät
  server?: { pfad: string; angaben: () => ServerAngaben };
}

let einrichtung: AufnahmeEinrichtung | null = null;

// Einmal beim Start der App, vor jeder Aufnahme.
export function aufnahmeEinrichten(e: AufnahmeEinrichtung): void {
  einrichtung = e;
  aufnahme.hoerbar = !!e.hoeren;
  aufnahme.live = aufnahme.live && aufnahme.hoerbar;
}

function eingerichtet(): AufnahmeEinrichtung {
  if (!einrichtung) throw new Error("Aufnehmen ist nicht eingerichtet (aufnahmeEinrichten fehlt)");
  return einrichtung;
}

const speicherName = () => `${eingerichtet().app}-aufnahmen`;
const geraetMerker = () => `${eingerichtet().app}_mikrofon`;

export interface Gespeichert {
  id: string;
  name: string;
  typ: string;
  beginn: number;
  dauer_ms: number;
  marker: { zeit: number; titel: string }[];
  groesse: number;
  pcm?: PcmArt;             // unveränderter Ton: die Stücke sind PCM, den Kopf der WAV-Datei setzt `alsDatei`
  angaben?: ServerAngaben;  // was die App dem Backend dazu sagt (`server.angaben`), Stand beim letzten Stück
  behalten?: boolean;       // beendet oder schon zum Teil beim Backend: wird von selbst nachgereicht
  ziel?: TonZiel;           // das gewählte Format; schreibt der Browser ein anderes, wandelt die App nach dem Hochladen um
}

export interface LiveStueck {
  start: number;
  ende: number;
  text: string;
}

// Nach dem Beenden: die abgelegte Aufnahme (Kennung bei der App), bis der Nutzer entschieden hat, was damit geschieht.
export interface NachDerAufnahme {
  id: string;
  name: string;
  dauer_s: number;
  mitschrift: LiveStueck[];
}

export const aufnahme = $state({
  laeuft: false,
  pausiert: false,
  dauer_ms: 0,
  groesse: 0,               // so viel liegt schon auf dem Gerät (Bytes)
  kanaele: null as number | null,   // so viele Kanäle liefert das Mikrofon; null, wenn der Browser es nicht sagt
  ziel: null as TonZiel | null,     // so wird gerade aufgenommen (Stereo nur, wenn das Mikrofon es hergibt)
  pegel: Array<number>(PEGEL).fill(0),
  marker: [] as { zeit: number; titel: string }[],
  name: "",
  fehler: "",
  // ob alles bis eben auch beim Backend liegt; null, wenn die App das nicht nutzt oder es sich noch nicht gezeigt hat
  gesichert: null as boolean | null,
  geraete: [] as { id: string; name: string; kanaele: number | null }[],   // kanaele: höchstens, null wenn unbekannt
  geraet: "",
  hoerbar: false,           // die App hat einen Hördienst: Live-Mitschrift möglich
  live: true,
  mitschrift: [] as LiveStueck[],
  liveStand: "",
  // ob Ton ankommt: ok, still (seit Sekunden nichts vom Mikrofon) oder angehalten (der Browser hält den Ton zurück)
  signal: "ok" as "ok" | "still" | "angehalten",
  // nach dem Beenden: abgelegt, wartet auf die Entscheidung des Nutzers (die App bietet sie an)
  danach: null as null | NachDerAufnahme,
});

let schreiber: Schreiber | null = null;
let strom: MediaStream | null = null;
let ton: AudioContext | null = null;
let quelle: MediaStreamAudioSourceNode | null = null;
let analyse: AnalyserNode | null = null;
let abgriff: AudioWorkletNode | null = null;
let wachbleiben: { release(): Promise<void> } | null = null;
// jede Aufnahme hat ihren Lauf; Antworten der Live-Mitschrift aus einem früheren (etwa abgebrochenen) gehen verloren
let lauf = 0;
let aktuell: Gespeichert | null = null;
let takt: ReturnType<typeof setInterval> | null = null;
let zuletzt = 0;
let schreiben: Promise<void> = Promise.resolve();
let versand: Stueckversand | null = null;
let reihe: (IDBValidKey | Blob)[] = [];         // die Stücke der laufenden Aufnahme: Schlüssel im Gerätespeicher oder sie selbst
let freigeben: (() => void) | null = null;

// --- Gerätespeicher ---------------------------------------------------------------------------------------------

function oeffnen(): Promise<IDBDatabase> {
  return new Promise((fertig, fehler) => {
    const anfrage = indexedDB.open(speicherName(), 1);
    anfrage.onupgradeneeded = () => {
      const db = anfrage.result;
      db.createObjectStore("aufnahmen", { keyPath: "id" });
      db.createObjectStore("stuecke", { autoIncrement: true }).createIndex("aufnahme", "aufnahme");
    };
    anfrage.onsuccess = () => fertig(anfrage.result);
    anfrage.onerror = () => fehler(anfrage.error);
  });
}

async function vorgang<T>(speicher: string[], modus: IDBTransactionMode, arbeit: (t: IDBTransaction) => IDBRequest<T> | void): Promise<T | undefined> {
  const db = await oeffnen();
  return new Promise((fertig, fehler) => {
    const t = db.transaction(speicher, modus);
    const anfrage = arbeit(t);
    t.oncomplete = () => {
      db.close();
      fertig(anfrage ? anfrage.result : undefined);
    };
    // jeder Fehler endet im Abbruch, auch ein voller Speicher erst beim Abschließen; nur dort steht der Grund fest
    t.onabort = () => {
      db.close();
      fehler(t.error ?? new Error("Ablegen abgebrochen"));
    };
  });
}

function merken(a: Gespeichert): Promise<unknown> {
  return vorgang(["aufnahmen"], "readwrite", (t) => t.objectStore("aufnahmen").put($state.snapshot(a)));
}

// Als Bytes, nicht als Blob: den nimmt Safari in privaten Fenstern nicht an. Ältere Aufnahmen liegen noch als Blob.
async function stueckAblegen(id: string, daten: Blob): Promise<IDBValidKey> {
  const bytes = await daten.arrayBuffer();
  return (await vorgang<IDBValidKey>(["stuecke"], "readwrite", (t) => t.objectStore("stuecke").add({ aufnahme: id, daten: bytes }))) as IDBValidKey;
}

// Nimmt das Gerät nichts mehr an (Speicher voll), bleiben dieses und alle weiteren Stücke im Arbeitsspeicher der Seite
const nurHier = new Map<string, { info: Gespeichert; stuecke: Blob[] }>();

async function sichern(a: Gespeichert, daten: Blob): Promise<void> {
  await aufsGeraet(a, daten);
  versand?.bereit(reihe.length);
}

async function aufsGeraet(a: Gespeichert, daten: Blob): Promise<void> {
  const rest = nurHier.get(a.id);
  if (rest) {
    rest.stuecke.push(daten);
    reihe.push(daten);
    return;
  }
  try {
    reihe.push(await stueckAblegen(a.id, daten));
  } catch {
    reihe.push(daten);
    nurHier.set(a.id, { info: a, stuecke: [daten] });
    aufnahme.fehler = "Dieses Gerät kann nichts mehr ablegen, vielleicht ist der Speicher voll. Die Aufnahme läuft weiter, bleibt aber nur erhalten, solange diese Seite offen ist.";
    return;
  }
  await merken(a).catch(() => undefined);
}

export async function gespeicherte(): Promise<Gespeichert[]> {
  const liste = (await vorgang(["aufnahmen"], "readonly", (t) => t.objectStore("aufnahmen").getAll()).catch(() => [])) as Gespeichert[] | undefined;
  const hier = [...nurHier.values()].map((h) => h.info);
  return [...(liste ?? []).filter((a) => !nurHier.has(a.id)), ...hier].filter((a) => a.id !== aktuell?.id).sort((a, b) => b.beginn - a.beginn);
}

export async function alsDatei(id: string): Promise<{ daten: Blob; info: Gespeichert } | null> {
  const hier = nurHier.get(id);
  const info = hier?.info ?? ((await vorgang(["aufnahmen"], "readonly", (t) => t.objectStore("aufnahmen").get(id))) as Gespeichert | undefined);
  if (!info) return null;
  const lesen = vorgang(["stuecke"], "readonly", (t) => t.objectStore("stuecke").index("aufnahme").getAll(id));
  const stuecke = ((await (hier ? lesen.catch(() => []) : lesen)) ?? []) as { daten: Blob | ArrayBuffer }[];
  const teile: (Blob | ArrayBuffer)[] = [...stuecke.map((s) => s.daten), ...(hier?.stuecke ?? [])];
  if (info.pcm) teile.unshift(wavKopf(teile.reduce((a, s) => a + (s instanceof Blob ? s.size : s.byteLength), 0), info.pcm));
  return { daten: new Blob(teile, { type: info.typ }), info };
}

export async function verwerfen(id: string): Promise<void> {
  await vomGeraet(id);
  const pfad = einrichtung?.server?.pfad;
  if (!pfad) return;
  verworfenMerken([...verworfene(), id]);              // ohne Verbindung holt es `nachreichen` nach
  void verworfeneMelden(pfad);
}

async function vomGeraet(id: string): Promise<void> {
  if (nurHier.delete(id)) return ausAblage(id).catch(() => undefined);
  return ausAblage(id);
}

const verworfenMerker = () => `${eingerichtet().app}_verworfen`;

function verworfene(): string[] {
  try {
    return JSON.parse(localStorage.getItem(verworfenMerker()) ?? "[]") as string[];
  } catch {
    return [];
  }
}

function verworfenMerken(ids: string[]): void {
  try {
    if (ids.length) localStorage.setItem(verworfenMerker(), JSON.stringify([...new Set(ids)]));
    else localStorage.removeItem(verworfenMerker());
  } catch {
    // ohne Speicher nur dieser eine Versuch
  }
}

async function verworfeneMelden(pfad: string): Promise<void> {
  for (const id of verworfene()) {
    try {
      await verwerfenAufServer(`${pfad}/${id}`);
      verworfenMerken(verworfene().filter((x) => x !== id));
    } catch {
      return;
    }
  }
}

// --- Backend (nur mit `server`) ----------------------------------------------------------------------------------

const mitEndung = (name: string | undefined, bisher: string) => (name?.trim() ? `${name.trim()}${bisher.slice(bisher.lastIndexOf("."))}` : bisher);
const kopf = (a: Gespeichert) => ({ ...a.angaben, name: mitEndung(a.angaben?.name, a.name), typ: a.typ, marker: $state.snapshot(a.marker), ...(a.pcm ? { pcm: a.pcm } : {}),
  ...(a.ziel ? { ziel: a.ziel } : {}) });

const lesenAus = (r: (IDBValidKey | Blob)[]): Lesen => async (nr) => {
  const s = r[nr];
  if (s instanceof Blob) return s;
  const satz = (await vorgang(["stuecke"], "readonly", (t) => t.objectStore("stuecke").get(s))) as { daten: Blob | ArrayBuffer } | undefined;
  if (!satz) throw new Error("Ein Stück der Aufnahme fehlt auf diesem Gerät");
  return satz.daten;
};

const unterwegs = new Map<string, Promise<string | null>>();

/** Bringt eine beendete oder liegen gebliebene Aufnahme ganz zum Backend und lässt sie dort zusammensetzen. Liefert ihre
 *  Kennung in der App; erst dann verschwindet sie vom Gerät. Läuft das für sie schon, gilt dasselbe Ergebnis. */
export function abschliessen(id: string): Promise<string | null> {
  return unterwegs.get(id) ?? einmal(id, () => gesperrt(id, {}, () => hinbringen(id)));
}

function einmal(id: string, tun: () => Promise<string | null>): Promise<string | null> {
  const lauf = tun().finally(() => unterwegs.delete(id));
  unterwegs.set(id, lauf);
  return lauf;
}

async function hinbringen(id: string): Promise<string | null> {
  const server = eingerichtet().server;
  if (!server) throw new Error("Für diese Aufnahme ist kein Backend eingerichtet");
  const hier = nurHier.get(id);
  const info = hier?.info ?? ((await vorgang(["aufnahmen"], "readonly", (t) => t.objectStore("aufnahmen").get(id))) as Gespeichert | undefined);
  if (!info) return null;
  const abgelegt = (await vorgang(["stuecke"], "readonly", (t) => t.objectStore("stuecke").index("aufnahme").getAllKeys(id)).catch(() => [])) as IDBValidKey[];
  const alle = [...(abgelegt ?? []), ...(hier?.stuecke ?? [])];
  const kennung = await abschliessenAufServer(`${server.pfad}/${id}`, kopf({ ...info, angaben: info.angaben ?? server.angaben() }), alle.length, lesenAus(alle));
  await vomGeraet(id);
  return kennung;
}

/** Holt nach, was liegen blieb: verworfene Aufnahmen beim Backend verwerfen, abgerissene und beendete ganz hinbringen.
 *  Was in einem anderen Fenster noch läuft, bleibt in Ruhe. Liefert die Kennungen der angekommenen. */
export async function nachreichen(): Promise<string[]> {
  const pfad = einrichtung?.server?.pfad;
  if (!pfad) return [];
  await verworfeneMelden(pfad);
  const da: string[] = [];
  for (const a of (await gespeicherte()).filter((x) => x.behalten)) {
    if (unterwegs.has(a.id)) continue;
    const kennung = await einmal(a.id, () => gesperrt(a.id, { ifAvailable: true }, () => hinbringen(a.id))).catch(() => null);
    if (kennung) da.push(kennung);                      // sonst bleibt sie auf dem Gerät und in der Liste
  }
  return da;
}

const sperre = (id: string) => `${eingerichtet().app}-${id}`;

/** Nur ein Fenster zugleich darf an eine Aufnahme; mit `ifAvailable` lässt es sie sonst liegen */
async function gesperrt(id: string, art: LockOptions, tun: () => Promise<string | null>): Promise<string | null> {
  if (!navigator.locks) return tun();
  return navigator.locks.request(sperre(id), art, async (frei) => (frei ? tun() : null));
}

function versandStarten(a: Gespeichert): void {
  const server = einrichtung?.server;
  if (!server) return;
  void navigator.locks?.request(sperre(a.id), () => new Promise<void>((ok) => (freigeben = ok)));
  versand = new Stueckversand(`${server.pfad}/${a.id}`, () => {
    a.angaben = server.angaben();
    return kopf(a);
  }, lesenAus(reihe), (ok) => {
    aufnahme.gesichert = ok;
    if (ok) a.behalten = true;
  });
}

async function ausAblage(id: string): Promise<void> {
  const schluessel = (await vorgang(["stuecke"], "readonly", (t) => t.objectStore("stuecke").index("aufnahme").getAllKeys(id))) as IDBValidKey[];
  await vorgang(["aufnahmen", "stuecke"], "readwrite", (t) => {
    t.objectStore("aufnahmen").delete(id);
    for (const k of schluessel ?? []) t.objectStore("stuecke").delete(k);
  });
}

// --- Mikrofone --------------------------------------------------------------------------------------------------

const kanaeleVon = (d: MediaDeviceInfo): number | null => {
  try {
    return (d as InputDeviceInfo).getCapabilities?.().channelCount?.max ?? null;      // nicht jeder Browser sagt es
  } catch {
    return null;
  }
};

export async function geraeteLaden(): Promise<void> {
  try {
    aufnahme.geraet = localStorage.getItem(geraetMerker()) ?? "";
  } catch {
    // ohne Speicher das Standardgerät
  }
  if (!navigator.mediaDevices?.enumerateDevices) return;
  const liste = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput");
  aufnahme.geraete = liste.map((d, i) => ({ id: d.deviceId, name: d.label || (d.deviceId === "default" ? "Standard" : `Mikrofon ${i + 1}`), kanaele: kanaeleVon(d) }));
}

async function mikrofon(geraet: string): Promise<MediaStream> {
  // automatische Lautstärke an: ohne sie kommt etwa am iPhone die Stimme um -30 dB an (Pegel und Erkennung leiden);
  // Echo- und Rauschunterdrückung aus, das Hörmodell bekommt den Ton möglichst unverfälscht
  const w = einrichtung?.ton?.();
  const bedingung: MediaTrackConstraints = { echoCancellation: false, noiseSuppression: w?.rauschen ?? false, autoGainControl: w?.ausgleich ?? true };
  if (w) bedingung.channelCount = { ideal: w.kanaele };
  if (geraet) bedingung.deviceId = { exact: geraet };
  return navigator.mediaDevices.getUserMedia({ audio: bedingung });
}

function anschliessen(s: MediaStream): void {
  if (!ton || !analyse || !schreiber) return;
  quelle?.disconnect();
  quelle = ton.createMediaStreamSource(s);
  quelle.connect(analyse);
  aufnahme.kanaele = s.getAudioTracks()[0]?.getSettings().channelCount ?? null;
  quelle.connect(schreiber.eingang);
  if (abgriff) quelle.connect(abgriff);
}

// Quelle wechseln, auch während der Aufnahme (die Weiche bleibt, nur der Eingang wird getauscht).
export async function quelleWechseln(geraet: string): Promise<void> {
  aufnahme.geraet = geraet;
  try {
    localStorage.setItem(geraetMerker(), geraet);
  } catch {
    // nur für diese Seite
  }
  if (!aufnahme.laeuft) return;
  try {
    const neu = await mikrofon(geraet);
    const alt = strom;
    anschliessen(neu);
    strom = neu;
    alt?.getTracks().forEach((t) => t.stop());
  } catch {
    aufnahme.fehler = "Dieses Mikrofon lässt sich nicht öffnen; die Aufnahme läuft mit dem bisherigen weiter.";
  }
}

// --- Aufnehmen --------------------------------------------------------------------------------------------------

// Wer den Ton in Stücken ablegt: der Rekorder des Browsers (Opus, AAC) oder der verlustfreie Mitschnitt
interface Schreiber {
  typ: string;
  endung: string;
  pcm?: PcmArt;
  eingang: AudioNode;
  starten(): void;
  pause(): void;
  weiter(): void;
  halt(): Promise<void>;     // danach kommt kein Stück mehr
}

const OPUS = [["audio/webm;codecs=opus", ".webm"], ["audio/ogg;codecs=opus", ".ogg"]];
const AAC = [["audio/mp4;codecs=mp4a.40.2", ".m4a"], ["audio/mp4", ".m4a"]];

function format(wunsch?: TonZiel): { mime: string; endung: string } {
  const reihe = wunsch?.format === "m4a" ? [...AAC, ...OPUS] : [OPUS[0], AAC[1], OPUS[1]];
  for (const [mime, endung] of reihe) {
    if (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(mime)) return { mime, endung };
  }
  return { mime: "", endung: ".webm" };
}

function browserSchreiber(t: AudioContext, wunsch: TonZiel | undefined, ablegen: (d: Blob) => void): Schreiber {
  const ausgang = t.createMediaStreamDestination();
  if (wunsch) {
    ausgang.channelCount = wunsch.kanaele;
    ausgang.channelCountMode = "explicit";
  }
  const { mime, endung } = format(wunsch);
  const r = new MediaRecorder(ausgang.stream, { ...(mime ? { mimeType: mime } : {}), ...(wunsch?.kbit ? { audioBitsPerSecond: wunsch.kbit * 1000 } : {}) });
  r.ondataavailable = (e) => ablegen(e.data);
  return { typ: r.mimeType || mime || "audio/webm", endung, eingang: ausgang, starten: () => r.start(STUECK_MS), pause: () => r.pause(), weiter: () => r.resume(),
    halt: () => new Promise((ok) => { r.onstop = () => ok(); r.stop(); }) };
}

async function pcmSchreiber(t: AudioContext, wunsch: TonZiel, ablegen: (d: Blob) => void): Promise<Schreiber> {
  const pcm = { rate: t.sampleRate, kanaele: wunsch.kanaele };
  let gesammelt: Int16Array<ArrayBuffer>[] = [];
  let laenge = 0;
  let laeuft = false;
  const abgeben = () => {
    if (laenge) ablegen(new Blob(gesammelt));
    gesammelt = [];
    laenge = 0;
  };
  const m = await mitschnitt(t, pcm.kanaele, (s) => {
    if (!laeuft) return;
    gesammelt.push(s);
    laenge += s.length;
    if (laenge >= (pcm.rate * pcm.kanaele * STUECK_MS) / 1000) abgeben();
  });
  return { typ: "audio/wav", endung: ".wav", pcm, eingang: m.knoten, starten: () => { laeuft = true; }, pause: () => { laeuft = false; }, weiter: () => { laeuft = true; },
    halt: async () => {
      await m.leeren();
      laeuft = false;
      abgeben();
      m.knoten.port.close();
    } };
}

export function vorschlagName(): string {
  const d = new Date();
  const z = (n: number) => String(n).padStart(2, "0");
  return `${eingerichtet().name} ${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())} ${z(d.getHours())}-${z(d.getMinutes())}`;
}

export async function starten(): Promise<void> {
  aufnahme.fehler = "";
  if (!navigator.mediaDevices?.getUserMedia) {
    aufnahme.fehler = "Aufnehmen geht hier nicht (der Browser erlaubt das Mikrofon nur über HTTPS oder am Rechner selbst).";
    return;
  }
  // noch im Klick anlegen und fortsetzen: einen später angelegten Ton-Kontext hält Safari an (Pegel flach, Aufnahme stumm)
  ton = new AudioContext();
  void ton.resume().catch(() => undefined);
  try {
    strom = await mikrofon(aufnahme.geraet);
  } catch {
    try {
      strom = await mikrofon("");          // gemerktes Gerät nicht mehr da: das Standardgerät
      aufnahme.geraet = "";
    } catch {
      aufnahme.fehler = "Kein Zugriff aufs Mikrofon (im Browser erlauben).";
      void ton.close();
      ton = null;
      return;
    }
  }
  await geraeteLaden();                     // erst nach der Erlaubnis kennt der Browser die Namen
  if (ton.state !== "running") await ton.resume().catch(() => undefined);
  analyse = ton.createAnalyser();
  analyse.fftSize = 512;
  await liveVorbereiten(ton);              // immer bereit; der Schalter entscheidet, ob Text kommt
  const w = eingerichtet().ton?.();
  const liefert = strom.getAudioTracks()[0]?.getSettings().channelCount;
  const wunsch = w && tonZiel({ ...w, kanaele: liefert === 1 ? 1 : w.kanaele });      // ein Kanal, zweimal abgelegt, wäre kein Stereo
  aufnahme.ziel = wunsch ?? null;
  const ablegen = (daten: Blob) => {
    if (!aktuell || !daten.size) return;
    const a = aktuell;
    a.groesse += daten.size;
    a.dauer_ms = aufnahme.dauer_ms;
    aufnahme.groesse = a.groesse;
    schreiben = schreiben.then(() => sichern(a, daten));
  };
  if (wunsch && verlustfrei(wunsch.format)) {
    try {
      schreiber = await pcmSchreiber(ton, wunsch, ablegen);
    } catch {
      aufnahme.fehler = "Verlustfrei aufnehmen kann dieser Browser nicht. Es läuft eine Aufnahme in seinem eigenen Format.";
    }
  }
  schreiber ??= browserSchreiber(ton, wunsch, ablegen);
  anschliessen(strom);
  const name = vorschlagName();
  aktuell = { id: crypto.randomUUID(), name: `${name}${schreiber.endung}`, typ: schreiber.typ,
    beginn: Date.now(), dauer_ms: 0, marker: [], groesse: 0, ...(schreiber.pcm ? { pcm: schreiber.pcm } : {}), ...(wunsch ? { ziel: wunsch } : {}) };
  aufnahme.groesse = 0;
  aufnahme.name = name;
  aufnahme.marker = [];
  lauf++;
  aufnahme.mitschrift = [];
  aufnahme.liveStand = "";
  reihe = [];
  aufnahme.gesichert = null;
  if (einrichtung?.server) aktuell.angaben = einrichtung.server.angaben();
  await merken(aktuell).catch(() => undefined);      // geht es nicht, meldet es das erste Stück
  versandStarten(aktuell);
  schreiber.starten();
  aufnahme.laeuft = true;
  aufnahme.pausiert = false;
  aufnahme.dauer_ms = 0;
  arbeit.aufnahme = true;
  pegelMessen();
  zuletzt = performance.now();
  takt = setInterval(() => {
    const jetzt = performance.now();
    if (!aufnahme.pausiert) aufnahme.dauer_ms += jetzt - zuletzt;
    zuletzt = jetzt;
  }, 200);
  try {
    wachbleiben = await (navigator as unknown as { wakeLock?: { request(a: string): Promise<{ release(): Promise<void> }> } })
      .wakeLock?.request("screen") ?? null;
  } catch {
    wachbleiben = null;
  }
}

function pegelMessen(): void {
  if (!analyse) return;
  const a = analyse;
  const werte = new Float32Array(a.fftSize);
  let letzte = 0;
  let stillSeit = performance.now();
  aufnahme.signal = "ok";
  const schritt = (zeit: number) => {
    if (!aufnahme.laeuft) return;
    if (zeit - letzte > 100) {
      letzte = zeit;
      a.getFloatTimeDomainData(werte);
      let spitze = 0;
      for (const w of werte) spitze = Math.max(spitze, Math.abs(w));
      const db = spitze > 0 ? 20 * Math.log10(spitze) : -Infinity;
      const anteil = Math.max(0, Math.min(100, ((db - PEGEL_UNTEN_DB) / -PEGEL_UNTEN_DB) * 100));
      aufnahme.pegel = [...aufnahme.pegel.slice(1), aufnahme.pausiert ? 0 : anteil];
      if (aufnahme.pausiert || db >= STILL_DB) stillSeit = zeit;
      aufnahme.signal = ton && ton.state !== "running" ? "angehalten" : zeit - stillSeit > STILL_MELDEN_MS ? "still" : "ok";
    }
    requestAnimationFrame(schritt);
  };
  requestAnimationFrame(schritt);
}

/** Hält der Browser den Ton zurück (Signal "angehalten"), setzt ein Tippen ihn fort. */
export async function tonFortsetzen(): Promise<void> {
  await ton?.resume().catch(() => undefined);
}

export function pause(): void {
  if (!schreiber || !aufnahme.laeuft) return;
  if (aufnahme.pausiert) schreiber.weiter();
  else {
    schreiber.pause();
    liveSchneiden(true);
  }
  aufnahme.pausiert = !aufnahme.pausiert;
}

export function markerSetzen(): void {
  if (!aktuell) return;
  const m = { zeit: Math.round(aufnahme.dauer_ms / 100) / 10, titel: `Marker ${aufnahme.marker.length + 1}` };
  aufnahme.marker = [...aufnahme.marker, m];
  aktuell.marker = $state.snapshot(aufnahme.marker);
  void merken(aktuell).catch(() => undefined);
}

// Beenden: liefert die Aufnahme als Datei (sie bleibt im Gerät, bis `verwerfen` nach dem Hochladen sie entfernt).
export async function beenden(name: string): Promise<{ daten: Blob; info: Gespeichert } | null> {
  if (!schreiber || !aktuell) return null;
  await schreiber.halt();
  await schreiben;
  liveSchneiden(true);
  const a = aktuell;
  a.dauer_ms = aufnahme.dauer_ms;
  const endung = a.name.slice(a.name.lastIndexOf("."));
  a.name = `${name.trim() || aufnahme.name}${endung}`;
  await versand?.halt();
  if (einrichtung?.server) {
    a.angaben = einrichtung.server.angaben();
    a.behalten = true;
  }
  await merken(a).catch(() => undefined);
  aufraeumen();
  return alsDatei(a.id);
}

/** Abbrechen während der Aufnahme: nichts wird gespeichert, auch die Stücke auf diesem Gerät gehen weg. */
export async function abbrechen(): Promise<void> {
  if (!schreiber || !aktuell) return;
  const a = aktuell;
  await schreiber.halt();
  await schreiben;
  await versand?.halt();
  lauf++;
  aufraeumen();
  aufnahme.mitschrift = [];
  aufnahme.marker = [];
  await verwerfen(a.id);
}

function aufraeumen(): void {
  freigeben?.();
  freigeben = null;
  versand = null;
  strom?.getTracks().forEach((t) => t.stop());
  abgriff?.port.close();
  void ton?.close();
  void wachbleiben?.release().catch(() => {});
  if (takt) clearInterval(takt);
  schreiber = null;
  strom = null;
  ton = null;
  quelle = null;
  analyse = null;
  abgriff = null;
  wachbleiben = null;
  aktuell = null;
  takt = null;
  aufnahme.laeuft = false;
  aufnahme.pausiert = false;
  aufnahme.pegel = Array<number>(PEGEL).fill(0);
  arbeit.aufnahme = false;
}

// --- Live-Mitschrift --------------------------------------------------------------------------------------------

const ABGRIFF = `class Abgriff extends AudioWorkletProcessor {
  process(eingaenge) { const k = eingaenge[0] && eingaenge[0][0]; if (k) this.port.postMessage(k.slice(0)); return true; }
}
registerProcessor("abgriff", Abgriff);`;

let puffer: Float32Array[] = [];
let pufferLaenge = 0;
let stilleSeit = 0;
let hoerbarS = 0;                       // Hörbares im laufenden Stück
let schonGesprochen = false;            // kam in dieser Aufnahme schon Deutliches an? Sonst ist das Mikrofon nur leise
let stueckBeginn = 0;                   // Sekunden ab Beginn der Aufnahme
let rate = 48000;
let warteschlange: Promise<void> = Promise.resolve();

async function liveVorbereiten(t: AudioContext): Promise<void> {
  rate = t.sampleRate;
  puffer = [];
  pufferLaenge = 0;
  stilleSeit = 0;
  hoerbarS = 0;
  schonGesprochen = false;
  stueckBeginn = 0;
  try {
    const adresse = URL.createObjectURL(new Blob([ABGRIFF], { type: "text/javascript" }));
    await t.audioWorklet.addModule(adresse);
    URL.revokeObjectURL(adresse);
    abgriff = new AudioWorkletNode(t, "abgriff");
    abgriff.port.onmessage = (e: MessageEvent<Float32Array>) => aufnehmenLive(e.data);
    // stumm an den Ausgang: so verarbeitet der Browser den Abgriff sicher, zu hören ist nichts
    const stumm = t.createGain();
    stumm.gain.value = 0;
    abgriff.connect(stumm).connect(t.destination);
  } catch {
    abgriff = null;
    aufnahme.liveStand = "Live-Mitschrift geht in diesem Browser nicht; die Aufnahme läuft.";
  }
}

function aufnehmenLive(werte: Float32Array): void {
  if (!aufnahme.hoerbar || !aufnahme.live || aufnahme.pausiert || !aufnahme.laeuft) return;
  puffer.push(werte);
  pufferLaenge += werte.length;
  let summe = 0;
  for (const w of werte) summe += w * w;
  const leise = Math.sqrt(summe / werte.length) < STILLE_PEGEL;
  stilleSeit = leise ? stilleSeit + werte.length / rate : 0;
  if (!leise) hoerbarS += werte.length / rate;
  const laenge = pufferLaenge / rate;
  if ((laenge >= LIVE_MIN_S && stilleSeit >= STILLE_S) || laenge >= LIVE_MAX_S) liveSchneiden(false);
}

function liveSchneiden(alles: boolean): void {
  if (!pufferLaenge || (!alles && pufferLaenge / rate < 1)) return;
  const roh = new Float32Array(pufferLaenge);
  let pos = 0;
  for (const p of puffer) {
    roh.set(p, pos);
    pos += p.length;
  }
  const beginn = stueckBeginn;
  const laenge = pufferLaenge / rate;
  stueckBeginn += laenge;
  puffer = [];
  pufferLaenge = 0;
  stilleSeit = 0;
  const gesprochen = hoerbarS >= GESPROCHEN_MIN_S;
  hoerbarS = 0;
  if (laenge < 0.8 || (schonGesprochen && !gesprochen)) return;
  schonGesprochen ||= gesprochen;
  const wav = alsWav(herunterrechnen(roh, rate));
  const meinLauf = lauf;
  warteschlange = warteschlange.then(() => hoeren(wav, beginn, laenge, meinLauf));
}

function herunterrechnen(roh: Float32Array, von: number): Float32Array {
  if (von === ZIEL_RATE) return roh;
  const faktor = von / ZIEL_RATE;
  const aus = new Float32Array(Math.floor(roh.length / faktor));
  for (let i = 0; i < aus.length; i++) {
    const a = Math.floor(i * faktor);
    const b = Math.min(roh.length, Math.floor((i + 1) * faktor));
    let summe = 0;
    for (let j = a; j < b; j++) summe += roh[j];
    aus[i] = summe / Math.max(1, b - a);
  }
  return aus;
}

function alsWav(werte: Float32Array): Blob {
  const ganz = Int16Array.from(werte, (w) => Math.max(-1, Math.min(1, w)) * 0x7fff);
  return new Blob([wavKopf(ganz.byteLength, { rate: ZIEL_RATE, kanaele: 1 }), ganz], { type: "audio/wav" });
}

/** Wartet, bis die Live-Mitschrift alle geschnittenen Stücke gehört hat (nach `beenden` auch das letzte): wer nur den
 *  Text will, etwa eine Spracheingabe, hat ihn danach vollständig in `aufnahme.mitschrift`. */
export function mitschriftAbwarten(): Promise<void> {
  return warteschlange;
}

async function hoeren(wav: Blob, beginn: number, laenge: number, meinLauf: number): Promise<void> {
  const form = new FormData();
  form.append("datei", wav, "live.wav");
  aufnahme.liveStand = "hört ...";
  try {
    const antwort = await fetch(`/api/v1${eingerichtet().hoeren}`, { method: "POST", body: form, headers: { "X-Kellerwolke-Sitzung": token() } });
    if (!antwort.ok) {
      let meldung = `Fehler ${antwort.status}`;
      try {
        meldung = (await antwort.json()).detail ?? meldung;
      } catch {
        // Text bleibt
      }
      aufnahme.liveStand = antwort.status === 503 ? `wartet auf den Hördienst (${meldung})` : meldung;
      return;
    }
    const daten = (await antwort.json()) as { text: string };
    if (meinLauf !== lauf) return;
    if (daten.text.trim()) aufnahme.mitschrift = [...aufnahme.mitschrift, { start: beginn, ende: beginn + laenge, text: daten.text.trim() }];
    aufnahme.liveStand = "";
  } catch {
    aufnahme.liveStand = "keine Verbindung zur App";
  }
}
