<script lang="ts">
  // Aufträge am Telefon: Filter oben, Karten untereinander, ohne Leiste.
  import { onDestroy } from "svelte";
  import { seitenFehler, seitenSignal } from "../../lib/api.svelte";
  import { auftraege, laden, mehrLaden, nachAufraeumen, type Filter } from "../../lib/auftraege.svelte";
  import { beiRueckkehr } from "../../lib/erreichbar.svelte";
  import AuftragZeile from "../AuftragZeile.svelte";
  import Aufraeumen from "../Aufraeumen.svelte";
  import Nachladen from "../Nachladen.svelte";

  // ob die App antwortet, zeigt die Schale; sobald sie wieder antwortet, lädt die Liste neu
  const signal = seitenSignal();
  const neu = () => laden(signal).catch(() => {});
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
  neu();
  onDestroy(beiRueckkehr(() => void neu()));
  function filtern(f: Filter) {
    auftraege.filter = f;
    neu();
  }
  const FILTER: [Filter, string][] = [["offen", "Offen"], ["fertig", "Fertig"], ["fehler", "Fehler"], ["alle", "Alle"]];
  let aufraeumen = $state(false);
  let entfernt = $state("");
  const zahl = (f: Filter) => (f === "offen" ? auftraege.laufen + auftraege.warten : f === "fehler" ? auftraege.fehler : 0);
</script>

<div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:10px">
  <div class="segment">
    {#each FILTER as [f, t] (f)}<button class:aktiv={auftraege.filter === f} onclick={() => filtern(f)}>{t}{zahl(f) ? ` ${zahl(f)}` : ""}</button>{/each}
  </div>
  <button class="knopf still" class:aktiv={aufraeumen} aria-expanded={aufraeumen} aria-label="Aufräumen" title="Beendete Vorgänge entfernen"
          onclick={() => ((aufraeumen = !aufraeumen), (entfernt = ""))}><i class="fa-solid fa-broom"></i></button>
  {#if entfernt}<span class="still" role="status">{entfernt}</span>{/if}
</div>
{#if aufraeumen}
  <Aufraeumen pfad="/auftraege/aufraeumen" feld="zustand" einheit={["Vorgang", "Vorgänge"]}
              wahl={[["fertig", "Fertig"], ["fehler", "Fehler"], ["abgebrochen", "Abgebrochen"], ["unterbrochen", "Unterbrochen"]]}
              onschliessen={() => (aufraeumen = false)}
              onfertig={(n) => ((aufraeumen = false), (entfernt = `${n.toLocaleString("de-DE")} entfernt`), void nachAufraeumen(signal).catch(() => {}))} />
{/if}
{#each auftraege.liste as a (a.id)}
  <AuftragZeile auftrag={a} />
{:else}
  <div class="leer">Keine Aufträge</div>
{/each}
{#if auftraege.liste.length}
  <Nachladen geladen={auftraege.liste.length} gesamt={auftraege.gesamt} laedt={nachlaedt} fehler={nachladefehler}
             onmehr={nachladen} einheit="Aufträge" />
{/if}
