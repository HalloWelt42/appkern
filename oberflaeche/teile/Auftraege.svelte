<script lang="ts">
  // Aufträge: Liste mit Filter und Suche, rechts in der Leiste der gewählte Auftrag.
  import { onDestroy } from "svelte";
  import { seitenFehler, seitenSignal } from "../lib/api.svelte";
  import { auftraege, entfernen, laden, mehrLaden, nachAufraeumen, phasenStand, quittieren, type Filter } from "../lib/auftraege.svelte";
  import { beiRueckkehr } from "../lib/erreichbar.svelte";
  import { dauer, wann } from "../lib/format";
  import { adresse, gehe } from "../lib/navigation.svelte";
  import AuftragZeile from "./AuftragZeile.svelte";
  import Aufraeumen from "./Aufraeumen.svelte";
  import Leiste from "./Leiste.svelte";
  import Nachladen from "./Nachladen.svelte";

  // `titel`: wie die App ihre Aufträge nennt (etwa Vorgänge im Kinosaal); sonst Aufträge
  let { mitLeiste = true, titel: seitenTitel = "Aufträge" }: { mitLeiste?: boolean; titel?: string } = $props();
  let fehler = $state("");
  // beim Rollen den nächsten Abschnitt holen (HELF-541: kein Knopf zum Weiterblättern)
  let nachlaedt = $state(false);
  let nachladefehler = $state("");
  async function nachladen(): Promise<void> {
    nachlaedt = true;
    try {
      await mehrLaden(signal);
      nachladefehler = "";
    } catch (f) {
      nachladefehler = seitenFehler(f);
    } finally {
      nachlaedt = false;
    }
  }
  let aufraeumen = $state(false);
  let entfernt = $state("");
  let suchTakt: ReturnType<typeof setTimeout> | null = null;
  const signal = seitenSignal();

  async function neu() {
    fehler = "";
    try {
      await laden(signal);
    } catch (f) {
      fehler = seitenFehler(f);
    }
  }
  neu();
  onDestroy(beiRueckkehr(() => void neu()));

  function filtern(f: Filter) {
    auftraege.filter = f;
    auftraege.gewaehlt = null;
    neu();
  }

  function suchen(text: string) {
    auftraege.suche = text;
    if (suchTakt) clearTimeout(suchTakt);
    suchTakt = setTimeout(neu, 300);
  }

  const gewaehlt = $derived(auftraege.liste.find((a) => a.id === auftraege.gewaehlt) ?? null);
  const stand = $derived(gewaehlt ? phasenStand(gewaehlt) : []);
  const ZEICHEN = { fertig: "fa-solid fa-circle-check", jetzt: "fa-solid fa-circle-notch fa-spin", fehler: "fa-solid fa-circle-xmark", offen: "fa-regular fa-circle" } as const;
  const FILTER: [Filter, string][] = [["alle", "Alle"], ["offen", "Offen"], ["fertig", "Fertig"], ["fehler", "Fehler"]];
  const zahl = (f: Filter) => (f === "offen" ? auftraege.laufen + auftraege.warten : f === "fehler" ? auftraege.fehler : 0);
</script>

<section class="seite">
  <div class="seiten-kopf">
    <h1>{seitenTitel}</h1>
    <span class="segment">
      {#each FILTER as [f, titel] (f)}
        <button class:aktiv={auftraege.filter === f} onclick={() => filtern(f)}>{titel}{zahl(f) ? ` ${zahl(f)}` : ""}</button>
      {/each}
    </span>
    <span class="suche"><i class="fa-solid fa-magnifying-glass"></i><input name="input" class="eingabe-roh" placeholder="Titel suchen"
          value={auftraege.suche} oninput={(e) => suchen(e.currentTarget.value)} /></span>
    {#if auftraege.fehler}
      <button class="knopf still" title="Alle Fehler erledigt: sie bleiben in der Liste, zählen aber nicht mehr"
              onclick={() => quittieren().then((n) => (entfernt = `${n.toLocaleString("de-DE")} erledigt`)).catch((f) => (fehler = seitenFehler(f)))}>
        <i class="fa-solid fa-check-double"></i>Alle erledigen</button>
    {/if}
    <button class="knopf still" class:aktiv={aufraeumen} aria-expanded={aufraeumen} title="Beendete Vorgänge entfernen"
            onclick={() => ((aufraeumen = !aufraeumen), (entfernt = ""))}><i class="fa-solid fa-broom"></i>Aufräumen</button>
    {#if entfernt}<span class="still" role="status">{entfernt}</span>{/if}
  </div>
  {#if aufraeumen}
    <Aufraeumen pfad="/auftraege/aufraeumen" feld="zustand" einheit={["Vorgang", "Vorgänge"]}
                wahl={[["fertig", "Fertig"], ["fehler", "Fehler"], ["abgebrochen", "Abgebrochen"], ["unterbrochen", "Unterbrochen"]]}
                onschliessen={() => (aufraeumen = false)}
                onfertig={(n) => ((aufraeumen = false), (entfernt = `${n.toLocaleString("de-DE")} entfernt`), void nachAufraeumen(signal).catch(() => {}))} />
  {/if}
  <div class="rollfeld">
    {#if fehler}<div class="fehlertext">{fehler}</div>{/if}
    {#each auftraege.liste as a (a.id)}
      <AuftragZeile auftrag={a} />
    {:else}
      <div class="leer">Keine {seitenTitel} {auftraege.filter === "alle" ? "" : `(${FILTER.find(([f]) => f === auftraege.filter)?.[1]})`}</div>
    {/each}
    {#if auftraege.liste.length}
      <Nachladen geladen={auftraege.liste.length} gesamt={auftraege.gesamt} laedt={nachlaedt} fehler={nachladefehler}
                 onmehr={nachladen} einheit={seitenTitel} />
    {/if}
  </div>
</section>

{#if mitLeiste}
  <Leiste>
    {#if gewaehlt}
      <div class="leiste-kopf">
        <h2>{gewaehlt.titel}</h2>
        <span class="zustand {gewaehlt.zustand}">{gewaehlt.zustand === "laeuft" ? "läuft" : gewaehlt.zustand}</span>
        <span class="fassung">{wann(gewaehlt.begonnen_am ?? gewaehlt.erstellt_am)}{#if gewaehlt.beendet_am}, {dauer(gewaehlt.begonnen_am, gewaehlt.beendet_am)}{/if}</span>
      </div>
      <div class="rollfeld">
        {#if gewaehlt.herkunft}
          {@const h = gewaehlt.herkunft}
          <div class="abschnitt">Herkunft</div>
          <a class="herkunft" href={adresse(h.ziel)} onclick={(e) => { e.preventDefault(); gehe(h.ziel); }}><i class="fa-solid fa-arrow-right"></i>{h.titel}</a>
        {/if}
        {#if gewaehlt.phasen.length}
          <div class="abschnitt">Schritte</div>
          <div class="phasen-liste">
            {#each gewaehlt.phasen as p, i (p.schluessel)}
              <div class="phase {stand[i] === 'offen' ? 'offen' : stand[i]}">
                <i class={ZEICHEN[stand[i]]}></i>{p.titel}
                {#if stand[i] === "jetzt" && gewaehlt.schritt}<span class="dauer">{gewaehlt.schritt}</span>{/if}
              </div>
            {/each}
          </div>
        {/if}
        {#if gewaehlt.fehler}
          <div class="abschnitt">Ursache</div>
          <div class="fehlertext" style="margin-top:0">{gewaehlt.fehler}</div>
        {/if}
        {#if gewaehlt.angaben?.length}
          <!-- in Worten, wie die Art sie beschreibt -->
          {#each ["eingabe", "ergebnis"] as const as abschnitt (abschnitt)}
            {@const zeilen = gewaehlt.angaben.filter((a) => a.abschnitt === abschnitt)}
            {#if zeilen.length}
              <div class="abschnitt">{abschnitt === "eingabe" ? "Auftrag" : "Ergebnis"}</div>
              <dl class="werte">{#each zeilen as a, i (i)}<dt>{a.titel}</dt><dd>{a.text}</dd>{/each}</dl>
            {/if}
          {/each}
        {:else}
          {#if Object.keys(gewaehlt.eingabe).length}
            <div class="abschnitt">Eingabe</div>
            <dl class="werte">
              {#each Object.entries(gewaehlt.eingabe) as [k, v] (k)}<dt>{k}</dt><dd>{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>{/each}
            </dl>
          {/if}
          {#if gewaehlt.ergebnis}
            <div class="abschnitt">Ergebnis</div>
            <dl class="werte">
              {#each Object.entries(gewaehlt.ergebnis) as [k, v] (k)}<dt>{k}</dt><dd>{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>{/each}
            </dl>
          {/if}
        {/if}
        <div style="display:flex; gap:8px; margin-top:20px; flex-wrap:wrap">
          {#if gewaehlt.zustand !== "laeuft" && gewaehlt.zustand !== "wartet"}
            <button class="knopf still" onclick={() => entfernen(gewaehlt.id)}><i class="fa-solid fa-trash-can"></i> Aus der Liste</button>
          {/if}
          <button class="knopf still" onclick={() => gehe("protokoll")}><i class="fa-solid fa-clock-rotate-left"></i> Protokoll</button>
        </div>
      </div>
    {:else}
      <div class="leer">Einen Auftrag wählen</div>
    {/if}
  </Leiste>
{/if}
