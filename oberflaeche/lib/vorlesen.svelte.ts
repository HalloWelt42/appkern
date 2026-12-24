// Vorlesen in der Oberfläche jeder App. Die App reicht den Strom der Vertonung durch (Baustein `appkern.vorlesen`, der
// eine Weg zur Sprachausgabe): ein POST an einen Weg der App, je Zeile ein JSON (`satz` mit dem Ton als
// Base64-WAV und dem Text, `ende`, `fehler`). Hier wird Satz für Satz lückenlos gespielt (ein AudioContext, die Sätze
// vorausgeplant, nie ein Tonelement je Satz) und der laufende Satz gemeldet. Gespielt wird mit Vorlauf (vorlauf.ts):
// erst, wenn genug Ton bereitliegt; ist der Sprechdienst ausgelastet, mehr, und reißt der Ton ab, wartet der Vorleser,
// bis wieder genug da ist. Gestartet wird im Tippen (`umschalten`), sonst bleibt der Ton am iPhone stumm; ein zweites
// Tippen auf dieselbe Kennung hält an. Immer nur eines spielt: beginnt das Vorlesen, hält der Einzelton an, und beginnt
// ein Ton- oder Videoelement der Seite, endet das Vorlesen. Ob die App eine Vertonung eingetragen hat, sagt
// `vorlesbar.da` (einmal geholt mit `vorlesbarPruefen`).
// Steuerung wie in Klartext (HELF-537, Leiste teile/VorleseLeiste.svelte): Pause und Weiter halten die Uhr des Tons an.
// Kann der Weg der App ab einem Satz beginnen und im Tempo sprechen, sagt er es in der Zeile `plan` (`springbar`,
// `tempo`, dazu `saetze` gesamt und `ab`); dann springt der Vorleser Satz für Satz und wechselt das Tempo ab dem
// laufenden Satz, indem er den Strom ab dort neu holt. Ohne diese Angaben zeigt die Leiste nur, was geht.
// Die Stimme wählt die Leiste aus dem Angebot der Einstellung, die `GET /vorlesen` als `stimme_feld` nennt (die
// eigenen zuerst, dann die eingebauten); die Wahl ist die Einstellung selbst und gilt damit auch fürs nächste Mal.
// Aufnahme behalten und Vorab vertonen (wie in Klartext, tonablage.ts): Ist Behalten an (je Gerät), bleibt jeder
// gesprochene Satz im Gerät; derselbe Text in derselben Stimme und demselben Tempo spielt dann sofort aus der Ablage,
// und nur ab dem ersten fehlenden Satz wird neu gesprochen. Vorab vertonen holt den ganzen Text im Hintergrund, ohne zu
// spielen; holt der Vorleser denselben Text gerade selbst, wartet es auf ihn, statt ihn doppelt sprechen zu lassen.
// Andere Stimme, anderes Tempo oder das Ende der Leiste halten es an; Fertiges bleibt.
import { hole, json, token } from "./api.svelte";
import { tonablage, tonablageMoeglich, tonSchluessel, type TonStand } from "./tonablage";
import { toast } from "./toast.svelte";
import { Vorlauf } from "./vorlauf";
import { einzelton } from "./wiedergabe.svelte";

export interface VorleseSatz {
  nr: number;
  text: string;
  /** wie er gesprochen wird (Zahlen und Abkürzungen ausgeschrieben), wenn die Vertonung es nennt */
  gesprochen?: string;
  /** seine Stelle im vorgelesenen Text, wenn die Vertonung sie nennt (bei langen Texten je Teil gezählt) */
  von?: number;
  bis?: number;
}

/** Was der Weg der App über den ganzen Text sagt (Zeile `plan`) */
export interface VorlesePlan {
  /** Sätze im ganzen Text (nicht erst ab `ab`) */
  saetze: number;
  /** erster Satz dieses Laufs */
  ab: number;
  /** der Weg kann ab einem Satz beginnen (`ab` im Auftrag) */
  springbar: boolean;
  /** der Weg spricht im Tempo (`tempo` im Auftrag) */
  tempo: boolean;
}

/** Tempi der Leiste; gemerkt je Gerät */
export const TEMPI = [0.8, 1, 1.2, 1.5] as const;
const TEMPO_SCHLUESSEL = "appkern.vorlesen.tempo";
const BEHALTEN_SCHLUESSEL = "appkern.vorlesen.behalten";

/** Eine Zeile des Stroms */
interface Zeile { art: string; nr?: number; text?: string; ton?: string; meldung?: string; zeichen?: number; gesprochen?: string;
  von_zeichen?: number; bis_zeichen?: number; saetze?: number; ab?: number; springbar?: boolean; tempo?: boolean }

/** Der Strom endete mit Grund, bevor etwas kam (Antwort mit Fehler) */
class StromFehler extends Error {}

/** Liest den Strom von `pfad` Zeile für Zeile; wirft `StromFehler` mit dem Grund, wenn die App ablehnt. */
async function* strom(pfad: string, auftrag: Record<string, unknown>, signal: AbortSignal): AsyncGenerator<Zeile> {
  const antwort = await fetch(`/api/v1${pfad}`, {
    method: "POST", body: JSON.stringify(auftrag), signal,
    headers: { "Content-Type": "application/json", "X-Kellerwolke-Sitzung": token() },
  });
  if (!antwort.ok || !antwort.body) throw new StromFehler(await grundAus(antwort));
  const leser = antwort.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { value, done } = await leser.read();
    if (done) return;
    rest += value;
    for (let i = rest.indexOf("\n"); i >= 0; i = rest.indexOf("\n")) {
      const zeile = rest.slice(0, i).trim();
      rest = rest.slice(i + 1);
      if (zeile) yield JSON.parse(zeile) as Zeile;
    }
  }
}

const satzAus = (z: Zeile): VorleseSatz => ({ nr: z.nr ?? 0, text: z.text ?? "", gesprochen: z.gesprochen, von: z.von_zeichen, bis: z.bis_zeichen });
const planAus = (z: Zeile): VorlesePlan => ({ saetze: z.saetze ?? 0, ab: z.ab ?? 0, springbar: !!z.springbar, tempo: !!z.tempo });

function behaltenGemerkt(): boolean {
  try {
    return localStorage.getItem(BEHALTEN_SCHLUESSEL) === "1";
  } catch {
    return false;
  }
}

function tempoGemerkt(): number {
  try {
    const t = Number(localStorage.getItem(TEMPO_SCHLUESSEL));
    return (TEMPI as readonly number[]).includes(t) ? t : 1;
  } catch {
    return 1;
  }
}

/** Ein eingeplanter Satz auf der Uhr des Tons */
interface Platz { beginn: number; dauer: number; puffer: AudioBuffer; satz: VorleseSatz }

/** So oft sieht der Vorleser nach, wo der Ton gerade ist */
const NACHSEHEN_MS = 40;
/** Pause zwischen zwei Sätzen (wie beim Sprechen am Stück) */
const PAUSE_S = 0.3;

function tonAus(basis64: string): ArrayBuffer {
  const roh = atob(basis64);
  const bytes = new Uint8Array(roh.length);
  for (let i = 0; i < roh.length; i++) bytes[i] = roh.charCodeAt(i);
  return bytes.buffer;
}

async function grundAus(antwort: Response): Promise<string> {
  try {
    const daten = (await antwort.json()) as { detail?: unknown };
    if (typeof daten.detail === "string") return daten.detail;
  } catch {
    // kein JSON
  }
  return `Vorlesen ging nicht (${antwort.status})`;
}

class Vorleser {
  /** Was gerade vorgelesen wird (Kennung, die die App vergibt), sonst null */
  kennung = $state<string | null>(null);
  /** Der erste Satz ist noch nicht da (er wird gerade gesprochen) */
  wartet = $state(false);
  /** Der Satz, der gerade klingt */
  satz = $state<VorleseSatz | null>(null);
  /** Warum das letzte Vorlesen nicht ging oder abbrach; leer, wenn alles gut ging */
  fehler = $state("");
  /** angehalten mit `pause`, weiter mit `weiter` */
  pausiert = $state(false);
  /** was der Weg über den ganzen Text sagt; null, solange er nichts sagte */
  plan = $state<VorlesePlan | null>(null);
  /** Tempo (1 normal), gemerkt je Gerät; gilt nur, wenn der Weg es kann (`plan.tempo`) */
  tempo = $state(tempoGemerkt());
  /** Aufnahme behalten (je Gerät): gesprochene Sätze bleiben im Gerät */
  behalten = $state(behaltenGemerkt());
  /** Umfang der Aufnahme des laufenden Texts im Gerät (alle Stimmen und Tempi) */
  aufnahme = $state<TonStand>({ saetze: 0, bytes: 0 });
  /** Vorab vertonen: läuft es, und welcher Anteil des Texts ist in Stimme und Tempo schon aufgehoben */
  vorab = $state({ laeuft: false, anteil: 0 });
  #vorabSteuerung: AbortController | null = null;
  /** der Lauf, den der Vorleser gerade selbst holt (Vorab wartet dann auf ihn) */
  #holtLauf: string | null = null;
  /** der letzte Auftrag, für Springen und Tempo */
  #auftrag: { kennung: string; pfad: string; daten: Record<string, unknown> } | null = null;
  #ctx: AudioContext | null = null;
  #steuerung: AbortController | null = null;
  #quellen: AudioBufferSourceNode[] = [];
  #lauf = 0;
  #plaetze: Platz[] = [];
  #platz: Platz | null = null;
  #uhr: ReturnType<typeof setInterval> | null = null;
  #wacht = false;
  /** Vorlauf über die Läufe gemerkt: nach einem Abriss mehr, nach Läufen ohne langsam wieder weniger */
  #vorlauf = new Vorlauf();

  /** Liest den Strom von `pfad` (unter /api/v1, POST mit `daten`) unter `kennung` vor; liest dieselbe Kennung schon,
   *  hält es an. Im Klick aufrufen. */
  umschalten(kennung: string, pfad: string, daten: unknown): void {
    if (this.kennung === kennung) this.anhalten();
    else void this.starten(kennung, pfad, daten);
  }

  /** Schaltet den Ton im Tippen frei, wenn der Text erst danach geladen wird (am iPhone bleibt Ton sonst stumm, der
   *  nicht im Tippen beginnt); dann `starten`. */
  entsperren(): AudioContext {
    const ctx = (this.#ctx ??= new AudioContext());
    void ctx.resume().catch(() => undefined);
    return ctx;
  }

  async starten(kennung: string, pfad: string, daten: unknown): Promise<void> {
    // springt derselbe Text weiter, bleibt der Plan stehen (die Leiste flackert nicht), bis der neue kommt
    const alterPlan = this.kennung === kennung ? this.plan : null;
    this.anhalten();
    if (alterPlan) this.plan = { ...alterPlan, ab: Number((daten as { ab?: number }).ab ?? 0) };
    let auftrag: Record<string, unknown> = { ...(daten as Record<string, unknown>), tempo: this.tempo };
    this.#auftrag = { kennung, pfad, daten: auftrag };
    einzelton.anhalten();
    this.#wachen();
    const ctx = this.entsperren();                          // noch im Tippen, sonst bleibt es am iPhone stumm
    const lauf = ++this.#lauf;
    const steuerung = new AbortController();
    this.#steuerung = steuerung;
    Object.assign(this, { kennung, wartet: true, satz: null, fehler: "" });
    let zeitpunkt = 0;
    let offen = 0;
    let fertig = false;
    /** angekommene Sätze, die noch auf den Vorlauf warten */
    let bereit: { puffer: AudioBuffer; satz: VorleseSatz }[] = [];
    let spielt = false;
    const jetzt = (): number => performance.now() / 1000;
    const vorlauf = this.#vorlauf;
    vorlauf.beginnen(jetzt());
    const einplanen = (puffer: AudioBuffer, satz: VorleseSatz): void => {
      const quelle = ctx.createBufferSource();
      quelle.buffer = puffer;
      quelle.connect(ctx.destination);
      zeitpunkt = Math.max(zeitpunkt, ctx.currentTime + 0.05);
      const beginn = zeitpunkt;
      quelle.start(beginn);
      zeitpunkt += puffer.duration + PAUSE_S;
      offen++;
      this.#quellen.push(quelle);
      this.#plaetze.push({ beginn, dauer: puffer.duration, puffer, satz });
      this.#verfolgen();
      quelle.onended = () => {
        offen--;
        vorbei();
      };
    };
    /** Spielt, was bereitliegt, sobald der Vorlauf es erlaubt (oder der Text zu Ende ist) */
    const weiter = (): void => {
      if (!spielt) {
        const bereitS = bereit.reduce((s, b) => s + b.puffer.duration, 0);
        if (!bereit.length || !vorlauf.genug(bereitS, jetzt(), fertig)) return;
        spielt = true;
      }
      for (const b of bereit) einplanen(b.puffer, b.satz);
      bereit = [];
    };
    const vorbei = (): void => {
      if (lauf !== this.#lauf || !fertig || offen > 0 || bereit.length) return;
      vorlauf.beenden();
      this.#beenden(lauf);
    };
    // Aufgehobenes zuerst: ab `ab` die Sätze, die schon im Gerät liegen, sofort; geholt wird erst ab dem ersten fehlenden
    const ablage = this.behalten && tonablageMoeglich() ? await tonSchluessel(this.#tonAuftrag(pfad, auftrag)) : null;
    if (lauf !== this.#lauf) return;
    let ueberspringenBis = 0;
    if (ablage) {
      const gemerkt = await tonablage.plan(ablage.lauf);
      const ab = Number(auftrag.ab ?? 0);
      let nr = ab;
      while (!gemerkt || nr < gemerkt.saetze) {
        const s = await tonablage.holen(ablage.lauf, nr);
        if (!s || lauf !== this.#lauf) break;
        bereit.push({ puffer: await ctx.decodeAudioData(s.ton.slice(0)), satz: s.satz });
        nr++;
      }
      if (lauf !== this.#lauf) return;
      if (gemerkt) this.plan = { ...gemerkt, ab };
      void this.#aufnahmeZaehlen(ablage.text);             // erst mit dem Plan kennt die Leiste den vertonten Anteil
      if (nr > ab) {
        spielt = true;                                     // Aufgehobenes spielt ohne Vorlauf
        weiter();
        if (gemerkt && nr >= gemerkt.saetze) {
          fertig = true;
          vorbei();
          return;
        }
        if (gemerkt?.springbar) auftrag = { ...auftrag, ab: nr };
        else ueberspringenBis = nr;                        // ohne Springen kommt der Anfang noch einmal: nicht doppelt
      }
    }
    if (ablage) this.#holtLauf = ablage.lauf;
    try {
      for await (const z of strom(pfad, auftrag, steuerung.signal)) {
        if (lauf !== this.#lauf) break;
        if (z.art === "satz" && z.ton) {
          if ((z.nr ?? 0) < ueberspringenBis) continue;
          const roh = tonAus(z.ton);
          const satz = satzAus(z);
          if (ablage) void tonablage.ablegen(ablage, satz, roh.slice(0)).then(() => this.#aufnahmeZaehlen(ablage.text, true));
          const puffer = await ctx.decodeAudioData(roh);
          if (lauf !== this.#lauf) return;
          vorlauf.angekommen(puffer.duration, (z.text ?? "").length);
          // abgerissen: alles Eingeplante ist verklungen, bevor dieser Satz kam; dann erst wieder mit Vorlauf
          if (spielt && offen === 0 && ctx.currentTime > zeitpunkt) {
            vorlauf.abgerissen();
            spielt = false;
            this.wartet = true;
          }
          bereit.push({ puffer, satz });
          weiter();
        } else if (z.art === "plan") {
          if (typeof z.zeichen === "number") vorlauf.plan(z.zeichen);   // der Vorlauf rechnet den Rest in Ton um (WIKI-104)
          if (typeof z.saetze === "number") {
            this.plan = planAus(z);
            if (ablage) void tonablage.planMerken(ablage, this.plan);
          }
        } else if (z.art === "fehler") {
          this.fehler = z.meldung || "Vorlesen brach ab";
          fertig = true;
        } else if (z.art === "ende") {
          fertig = true;
        }
      }
      // ohne Zeile `ende` oder `fehler` ist der Strom unterwegs abgerissen (HELF-107: ein Vorschaltdienst kappte ihn
      // still nach 60 Sekunden); das Gesprochene klingt aus, gemeldet wird es trotzdem
      if (!fertig && lauf === this.#lauf && !steuerung.signal.aborted) this.fehler = "Vorlesen brach ab: die Verbindung endete vor dem Schluss";
      fertig = true;
      weiter();
      vorbei();
    } catch (f) {
      if (lauf === this.#lauf && !steuerung.signal.aborted) {
        this.fehler = f instanceof StromFehler ? f.message : "Vorlesen brach ab: keine Verbindung zur App";
        if (f instanceof StromFehler && !bereit.length && offen === 0) this.#beenden(lauf);
        else {
          fertig = true;
          weiter();
          vorbei();
        }
      }
    } finally {
      if (ablage && this.#holtLauf === ablage.lauf) this.#holtLauf = null;
      if (ablage) void this.#aufnahmeZaehlen(ablage.text);   // die gedrosselte Zählung verpasst sonst die letzten Sätze
    }
  }

  /** Was einen Lauf in der Ablage ausmacht: Weg, Inhalt des Auftrags (Text, Sprache), Stimme und Tempo */
  #tonAuftrag(pfad: string, auftrag: Record<string, unknown>) {
    // der ganze Auftrag außer Stelle und Tempo: so passt der Schlüssel zu jedem Weg, wie er den Text auch nennt
    const { ab: _ab, tempo: _tempo, ...inhalt } = auftrag;
    return { pfad, inhalt, stimme: stimmwahl.gewaehlt, tempo: this.tempo };
  }

  /** Zählt die Aufnahme des Texts im Gerät neu (alle Stimmen und Tempi) und den Anteil für Vorab; gedrosselt. */
  #gezaehlt = 0;
  async #aufnahmeZaehlen(text: string, gedrosselt = false): Promise<void> {
    if (gedrosselt && performance.now() - this.#gezaehlt < 1500) return;
    this.#gezaehlt = performance.now();
    this.aufnahme = await tonablage.stand(text);
    const a = this.#auftrag;
    if (a && this.plan?.saetze) {
      const s = await tonSchluessel(this.#tonAuftrag(a.pfad, a.daten));
      this.vorab.anteil = Math.min(1, (await tonablage.nummern(s.lauf)).size / this.plan.saetze);
    }
  }

  /** Schaltet Aufnahme behalten (je Gerät gemerkt) */
  behaltenSetzen(an: boolean): void {
    this.behalten = an;
    try {
      localStorage.setItem(BEHALTEN_SCHLUESSEL, an ? "1" : "0");
    } catch {
      // ohne Speicher gilt es nur jetzt
    }
    if (!an) this.#vorabAnhalten();
    else void this.aufnahmeNeuZaehlen();
  }

  /** Zählt die Aufnahme des laufenden Texts neu (die Leiste fragt beim Öffnen) */
  async aufnahmeNeuZaehlen(): Promise<void> {
    const a = this.#auftrag;
    if (!a || !tonablageMoeglich()) return;
    const s = await tonSchluessel(this.#tonAuftrag(a.pfad, a.daten));
    await this.#aufnahmeZaehlen(s.text);
  }

  /** Löscht die Aufnahme des laufenden Texts im Gerät (alle Stimmen und Tempi); der Text bleibt. */
  async aufnahmeLoeschen(): Promise<void> {
    const a = this.#auftrag;
    if (!a) return;
    this.#vorabAnhalten();
    const s = await tonSchluessel(this.#tonAuftrag(a.pfad, a.daten));
    await tonablage.entfernen(s.text);
    this.aufnahme = { saetze: 0, bytes: 0 };
    this.vorab.anteil = 0;
  }

  /** Vorab vertonen an oder aus: holt den ganzen Text in Stimme und Tempo und hebt ihn auf, ohne zu spielen. */
  vorabUmschalten(): void {
    if (this.vorab.laeuft) {
      this.#vorabAnhalten();
      toast("Vorab-Vertonen angehalten. Was schon vertont ist, bleibt.");
      return;
    }
    const a = this.#auftrag;
    if (!a || !this.plan?.springbar || !tonablageMoeglich()) return;
    if (!this.behalten) {
      this.behaltenSetzen(true);
      toast("Aufnahme behalten ist jetzt an, damit der vertonte Text im Gerät bleibt.");
    }
    void this.#vorab(a.pfad, { ...a.daten, tempo: this.tempo });
  }

  async #vorab(pfad: string, daten: Record<string, unknown>): Promise<void> {
    const steuerung = new AbortController();
    this.#vorabSteuerung = steuerung;
    this.vorab.laeuft = true;
    const ablage = await tonSchluessel(this.#tonAuftrag(pfad, daten));
    const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
    try {
      while (!steuerung.signal.aborted) {
        const plan = (await tonablage.plan(ablage.lauf)) ?? this.plan;
        if (!plan?.saetze) return;
        const da = await tonablage.nummern(ablage.lauf);
        this.vorab.anteil = Math.min(1, da.size / plan.saetze);
        let fehlt = 0;
        while (fehlt < plan.saetze && da.has(fehlt)) fehlt++;
        if (fehlt >= plan.saetze) {
          toast("Der ganze Text ist vertont und bleibt im Gerät. Er spielt jetzt am Stück.");
          return;
        }
        if (this.#holtLauf === ablage.lauf) {               // der Vorleser holt ihn gerade selbst und legt ab
          await pause(1000);
          continue;
        }
        const teil = new AbortController();
        const ende = () => teil.abort();
        steuerung.signal.addEventListener("abort", ende);
        try {
          for await (const z of strom(pfad, { ...daten, ab: fehlt }, teil.signal)) {
            if (z.art === "plan" && typeof z.saetze === "number") await tonablage.planMerken(ablage, planAus(z));
            if (z.art === "fehler") throw new StromFehler(z.meldung || "Vorlesen brach ab");
            if (z.art !== "satz" || !z.ton) continue;
            await tonablage.ablegen(ablage, satzAus(z), tonAus(z.ton));
            da.add(z.nr ?? 0);
            this.vorab.anteil = Math.min(1, da.size / plan.saetze);
            if (da.has((z.nr ?? 0) + 1)) break;            // der nächste liegt schon da: weiter beim nächsten fehlenden
          }
        } finally {
          steuerung.signal.removeEventListener("abort", ende);
          teil.abort();
        }
      }
    } catch (f) {
      if (!steuerung.signal.aborted) toast(f instanceof StromFehler ? f.message : "Vorab-Vertonen brach ab: keine Verbindung zur App", "warn");
    } finally {
      if (this.#vorabSteuerung === steuerung) this.#vorabSteuerung = null;
      this.vorab.laeuft = false;
      const a = this.#auftrag;
      if (a) void this.#aufnahmeZaehlen(ablage.text);
    }
  }

  #vorabAnhalten(): void {
    this.#vorabSteuerung?.abort();
    this.#vorabSteuerung = null;
    this.vorab.laeuft = false;
  }

  /** Beendet das Vorlesen ganz (Leiste zu): hält an und auch Vorab vertonen. */
  beenden(): void {
    this.#vorabAnhalten();
    this.anhalten();
  }

  /** Hält den Ton an der Stelle an (die Uhr des Tons steht, nichts geht verloren). */
  pause(): void {
    if (!this.kennung || this.pausiert || !this.#ctx) return;
    this.pausiert = true;
    void this.#ctx.suspend().catch(() => undefined);
  }

  /** Spielt nach `pause` weiter; im Tippen aufrufen (am iPhone). */
  weiter(): void {
    if (!this.pausiert) return;
    this.pausiert = false;
    void this.#ctx?.resume().catch(() => undefined);
  }

  /** Der Satz, der gerade klingt, im ganzen Text gezählt (ab 0); vor dem ersten Satz der Anfang des Laufs */
  get nummer(): number {
    return this.satz?.nr ?? this.plan?.ab ?? 0;
  }

  /** Liest ab Satz `nr` des ganzen Texts weiter, wenn der Weg es kann (`plan.springbar`); im Tippen aufrufen. */
  springen(nr: number): void {
    const a = this.#auftrag;
    if (!a || !this.plan?.springbar) return;
    const ziel = Math.max(0, Math.min(nr, this.plan.saetze - 1));
    void this.starten(a.kennung, a.pfad, { ...a.daten, ab: ziel });
  }

  /** Andere Stimme: Vorab hält an; liest gerade etwas, ab dem laufenden Satz neu (ohne Springen von vorn). */
  stimmeGewechselt(): void {
    this.#vorabAnhalten();
    const a = this.#auftrag;
    if (!a || !this.kennung) return;
    if (this.plan?.springbar) this.springen(this.nummer);
    else void this.starten(a.kennung, a.pfad, a.daten);
  }

  /** Wechselt das Tempo; liest gerade etwas, ab dem laufenden Satz neu (wenn der Weg Tempo und Springen kann). */
  tempoSetzen(t: number): void {
    this.#vorabAnhalten();
    this.tempo = t;
    try {
      localStorage.setItem(TEMPO_SCHLUESSEL, String(t));
    } catch {
      // ohne Speicher gilt es nur jetzt
    }
    if (this.kennung && this.plan?.tempo && this.plan.springbar) this.springen(this.nummer);
  }

  /** Hält an: was noch klingt, verstummt; was noch kommt, wird nicht mehr gelesen. */
  anhalten(): void {
    if (this.pausiert) void this.#ctx?.resume().catch(() => undefined);   // der nächste Lauf beginnt mit laufender Uhr
    this.#lauf++;
    this.#steuerung?.abort();
    this.#steuerung = null;
    for (const q of this.#quellen) {
      try {
        q.stop();
      } catch {
        // schon zu Ende
      }
    }
    this.#quellen = [];
    this.#vergessen();
    Object.assign(this, { kennung: null, wartet: false, satz: null, pausiert: false, plan: null });
  }

  /** Was man jetzt hört, auf der Uhr des Tons: sie steht, wenn der Ton steht (gesperrter Schirm, Anruf, stummer Start),
   *  und die Verzögerung bis zum Lautsprecher ist abgezogen. */
  #gehoert(): number {
    const ctx = this.#ctx;
    return ctx ? ctx.currentTime - (ctx.outputLatency || ctx.baseLatency || 0) : 0;
  }

  /** Stellt den laufenden Satz nach der Uhr des Tons, nie nach einem Wecker: sonst läuft die Anzeige dem Ton davon. */
  #verfolgen(): void {
    this.#uhr ??= setInterval(() => {
      const t = this.#gehoert();
      let platz: Platz | null = null;               // der letzte begonnene (ohne findLast: Apps prüfen gegen ES2022)
      for (const p of this.#plaetze) if (p.beginn <= t) platz = p;
      if (!platz || platz === this.#platz) return;
      this.#platz = platz;
      this.satz = platz.satz;
      this.wartet = false;
    }, NACHSEHEN_MS);
  }

  #vergessen(): void {
    if (this.#uhr) clearInterval(this.#uhr);
    this.#uhr = null;
    this.#plaetze = [];
    this.#platz = null;
  }

  /** Wie weit der laufende Satz ist, in Sekunden, samt Dauer und Ton (für die Stelle im Satz); null, wenn keiner klingt.
   *  Nicht reaktiv: wer mitläuft, fragt im eigenen Takt. */
  stelle(): { satz: VorleseSatz; zeit: number; dauer: number; puffer: AudioBuffer } | null {
    const p = this.#platz;
    return p ? { satz: p.satz, zeit: Math.max(0, Math.min(p.dauer, this.#gehoert() - p.beginn)), dauer: p.dauer, puffer: p.puffer } : null;
  }

  #beenden(lauf: number): void {
    if (lauf !== this.#lauf) return;
    this.#steuerung = null;
    this.#quellen = [];
    this.#vergessen();
    Object.assign(this, { kennung: null, wartet: false, satz: null, pausiert: false, plan: null });
  }

  /** Beginnt ein Ton- oder Videoelement der Seite (auch der Einzelton), endet das Vorlesen. */
  #wachen(): void {
    if (this.#wacht) return;
    this.#wacht = true;
    document.addEventListener("play", (e) => {
      if (e.target instanceof HTMLMediaElement && this.kennung) this.anhalten();
    }, true);
  }
}

export const vorleser = new Vorleser();

/** Ist in dieser App eine Vertonung zum Vorlesen eingetragen? `null`: noch nicht gefragt. `stimmeFeld`: die
 *  Einstellung der Vorlesestimme, wenn die App sie nennt (dann wählt die Leiste die Stimme) */
export const vorlesbar = $state<{ da: boolean | null; stimmeFeld: string }>({ da: null, stimmeFeld: "" });
let gefragt: Promise<void> | null = null;

/** Fragt den Weg `GET /vorlesen` der App (aus `appkern.vorlesen`); ohne Weg gilt: nicht da. Gemerkt wird nur ein Ja: war
 *  die Vertonung gerade nicht bereit oder die App nicht erreichbar, fragt der nächste Aufruf neu (WIKI-113). */
export function vorlesbarPruefen(neu = false): Promise<void> {
  if (!gefragt || neu) {
    gefragt = hole<{ da: boolean; stimme_feld?: string }>("/vorlesen")
      .then((a) => { vorlesbar.da = a.da; vorlesbar.stimmeFeld = a.stimme_feld ?? ""; })
      .catch(() => { vorlesbar.da ??= false; })            // ein Aussetzer nimmt einen Knopf, der schon da ist, nicht weg
      .finally(() => { if (!vorlesbar.da) gefragt = null; });
  }
  return gefragt;
}

/** Eine Stimme zur Wahl, aus dem Angebot der Einstellung */
export interface Stimmoption { wert: string; titel: string; hinweis?: string; gruppe?: string }

/** Die Stimmwahl der Leiste: `optionen` null, solange nicht geholt; `gewaehlt` der Wert der Einstellung */
export const stimmwahl = $state<{ optionen: Stimmoption[] | null; gewaehlt: string; fehler: string }>({ optionen: null, gewaehlt: "", fehler: "" });

/** Holt die Stimmen (jedes Mal neu: die Vertonung kann Stimmen dazubekommen) und die gewählte. */
export async function stimmenHolen(): Promise<void> {
  const feld = vorlesbar.stimmeFeld;
  if (!feld) return;
  try {
    const [angebot, felder] = await Promise.all([
      hole<{ optionen: Stimmoption[]; stand?: string }>(`/einstellungen/angebot/${encodeURIComponent(feld)}`),
      hole<{ name: string; wert: unknown }[]>("/einstellungen"),
    ]);
    Object.assign(stimmwahl, { optionen: angebot.optionen, gewaehlt: String(felder.find((f) => f.name === feld)?.wert ?? ""), fehler: "" });
  } catch (f) {
    Object.assign(stimmwahl, { optionen: stimmwahl.optionen ?? [], fehler: f instanceof Error ? f.message : String(f) });
  }
}

/** Der Name einer Stimme (ihr Titel im Angebot), sonst der Wert */
export function stimmeName(wert: string): string {
  return stimmwahl.optionen?.find((o) => o.wert === wert)?.titel ?? (wert || "Stimme");
}

/** Wählt die Stimme (setzt die Einstellung); liest gerade etwas, ab dem laufenden Satz mit der neuen Stimme. Im
 *  Tippen aufrufen (am iPhone). */
export async function stimmeWaehlen(wert: string): Promise<void> {
  const feld = vorlesbar.stimmeFeld;
  if (!feld || wert === stimmwahl.gewaehlt) return;
  const vorher = stimmwahl.gewaehlt;
  stimmwahl.gewaehlt = wert;
  vorleser.entsperren();
  try {
    await hole("/einstellungen", { method: "PATCH", ...json({ werte: { [feld]: wert } }) });
  } catch (f) {
    stimmwahl.gewaehlt = vorher;
    vorleser.fehler = `Stimme nicht gewechselt: ${f instanceof Error ? f.message : String(f)}`;
    return;
  }
  vorleser.stimmeGewechselt();
}
