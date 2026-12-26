// Verlustfreie Aufnahme: der Ton, wie er vom Mikrofon kommt, als 16-Bit-PCM in Stücken. Den Kopf der WAV-Datei bekommt er
// erst beim Zusammensetzen, wenn die Länge feststeht; so übersteht auch diese Aufnahme einen Absturz.

export interface PcmArt { rate: number; kanaele: number }

const MITSCHNITT = `class Mitschnitt extends AudioWorkletProcessor {
  constructor(o) { super(); this.k = o.processorOptions.kanaele; this.n = 0; this.p = new Int16Array(4096 * this.k);
    this.port.onmessage = () => { this.senden(); this.port.postMessage("ende"); }; }
  senden() { if (!this.n) return; const s = this.p.slice(0, this.n * this.k); this.port.postMessage(s, [s.buffer]); this.n = 0; }
  process(eingaenge) { const e = eingaenge[0]; if (!e || !e[0]) return true;
    for (let i = 0; i < e[0].length; i++) {
      for (let k = 0; k < this.k; k++) { const w = Math.max(-1, Math.min(1, (e[k] || e[0])[i])); this.p[this.n * this.k + k] = w < 0 ? w * 32768 : w * 32767; }
      if (++this.n === 4096) this.senden();
    }
    return true; }
}
registerProcessor("mitschnitt", Mitschnitt);`;

/** Der Knoten für die Weiche; `leeren` schickt den Rest und wartet, bis er da ist */
export async function mitschnitt(t: AudioContext, kanaele: number, beiTon: (s: Int16Array<ArrayBuffer>) => void): Promise<{ knoten: AudioWorkletNode; leeren: () => Promise<void> }> {
  const adresse = URL.createObjectURL(new Blob([MITSCHNITT], { type: "text/javascript" }));
  await t.audioWorklet.addModule(adresse);
  URL.revokeObjectURL(adresse);
  const knoten = new AudioWorkletNode(t, "mitschnitt", { numberOfInputs: 1, numberOfOutputs: 1, channelCount: kanaele, channelCountMode: "explicit", processorOptions: { kanaele } });
  let ende: (() => void) | null = null;
  knoten.port.onmessage = (e: MessageEvent<Int16Array<ArrayBuffer> | "ende">) => (e.data === "ende" ? ende?.() : beiTon(e.data));
  // stumm an den Ausgang: so verarbeitet der Browser den Knoten sicher, zu hören ist nichts
  const stumm = t.createGain();
  stumm.gain.value = 0;
  knoten.connect(stumm).connect(t.destination);
  return { knoten, leeren: () => new Promise((ok) => { ende = ok; setTimeout(ok, 1000); knoten.port.postMessage("ende"); }) };
}

/** Der Kopf einer WAV-Datei mit so vielen Bytes Ton */
export function wavKopf(bytes: number, { rate, kanaele }: PcmArt): ArrayBuffer {
  const puffer = new ArrayBuffer(44);
  const v = new DataView(puffer);
  const text = (o: number, s: string) => [...s].forEach((z, i) => v.setUint8(o + i, z.charCodeAt(0)));
  text(0, "RIFF");
  v.setUint32(4, Math.min(0xffffffff, 36 + bytes), true);
  text(8, "WAVE");
  text(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true);
  v.setUint16(22, kanaele, true);
  v.setUint32(24, rate, true);
  v.setUint32(28, rate * kanaele * 2, true);
  v.setUint16(32, kanaele * 2, true);
  v.setUint16(34, 16, true);
  text(36, "data");
  v.setUint32(40, Math.min(0xffffffff, bytes), true);
  return puffer;
}
