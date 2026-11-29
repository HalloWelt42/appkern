<script lang="ts">
  // Aufräumen (KINO-40) für Vorgänge und Protokoll, eine Gestalt für beide: wählen, was weg soll (Zustände oder Stufen
  // und Alter), sehen, wie viele es trifft, dann ausdrücklich bestätigen. Offene Vorgänge trifft es nie. Die tägliche
  // Pflege räumt nach den Fristen unter Einstellungen, Pflege, von selbst auf.
  import { hole, seitenFehler } from "../lib/api.svelte";
  import Rueckfrage from "./Rueckfrage.svelte";

  let {
    pfad,
    feld,
    wahl,
    einheit,
    onfertig,
    onschliessen,
  }: {
    pfad: "/auftraege/aufraeumen" | "/protokoll/aufraeumen";
    feld: "zustand" | "stufen";                // Name des Filters in der Schnittstelle
    wahl: [string, string][];                  // Wert, Anzeige
    einheit: [string, string];                 // Einzahl, Mehrzahl, etwa ["Vorgang", "Vorgänge"]
    onfertig: (anzahl: number) => void;
    onschliessen: () => void;
  } = $props();

  const ALTER: [number | null, string][] = [[null, "jedes Alter"], [7, "älter als 7 Tage"], [30, "älter als 30 Tage"], [90, "älter als 90 Tage"]];
  let gewaehlt = $state<string[]>(wahl.map(([w]) => w));
  let alter = $state<number | null>(null);
  let anzahl = $state<number | null>(null);
  let fehler = $state("");
  let fragen = $state(false);
  let beschaeftigt = $state(false);

  const abfrage = $derived.by(() => {
    const p = new URLSearchParams();
    for (const w of gewaehlt) p.append(feld, w);
    if (alter !== null) p.set("aelter_als_tage", String(alter));
    return p.toString();
  });
  const name = (n: number) => `${n.toLocaleString("de-DE")} ${n === 1 ? einheit[0] : einheit[1]}`;

  $effect(() => {
    const q = abfrage;
    anzahl = null;
    fehler = "";
    if (!gewaehlt.length) {
      anzahl = 0;
      return;
    }
    hole<{ anzahl: number }>(`${pfad}?${q}`).then((a) => (anzahl = a.anzahl)).catch((f) => (fehler = seitenFehler(f)));
  });

  function umschalten(w: string) {
    gewaehlt = gewaehlt.includes(w) ? gewaehlt.filter((x) => x !== w) : [...gewaehlt, w];
    fragen = false;
  }

  async function ausfuehren() {
    beschaeftigt = true;
    try {
      const a = await hole<{ anzahl: number }>(`${pfad}?${abfrage}`, { method: "POST" });
      fragen = false;
      onfertig(a.anzahl);
    } catch (f) {
      fehler = seitenFehler(f);
    } finally {
      beschaeftigt = false;
    }
  }
</script>

<div class="aufraeumen" role="region" aria-label="Aufräumen">
  <span class="segment" role="group" aria-label="Was">
    {#each wahl as [w, t] (w)}<button class:aktiv={gewaehlt.includes(w)} aria-pressed={gewaehlt.includes(w)} onclick={() => umschalten(w)}>{t}</button>{/each}
  </span>
  <span class="segment" role="group" aria-label="Alter">
    {#each ALTER as [a, t] (t)}<button class:aktiv={alter === a} aria-pressed={alter === a} onclick={() => ((alter = a), (fragen = false))}>{t}</button>{/each}
  </span>
  <span class="aufraeumen-zahl">{anzahl === null ? "zählt ..." : `trifft ${name(anzahl)}`}</span>
  <span class="aktionen">
    <button class="knopf still" onclick={onschliessen}>Schließen</button>
    <button class="knopf gefahr" disabled={!anzahl} onclick={() => (fragen = true)}><i class="fa-solid fa-broom"></i> Aufräumen</button>
  </span>
  {#if fehler}<span class="fehlertext">{fehler}</span>{/if}
  {#if fragen && anzahl}
    <Rueckfrage frage={`${name(anzahl)} endgültig entfernen?`} hinweis="Das lässt sich nicht zurücknehmen; Ergebnisse und Dateien der App bleiben."
                knopf="Entfernen" {beschaeftigt} onabbrechen={() => (fragen = false)} onja={() => void ausfuehren()} />
  {/if}
</div>

<style>
  /* wie der Seitenkopf darüber eingerückt; am Telefon setzt die Schale den Rand selbst */
  .aufraeumen { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 0 16px 10px; }
  :global(.mobil) .aufraeumen { padding: 0 0 10px; }
  .aufraeumen-zahl { color: var(--text-2); }
  .aktionen { display: flex; gap: var(--a2, 8px); margin-inline-start: auto; }
</style>
