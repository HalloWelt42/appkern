<script lang="ts">
  // Die Fassung der App, winzig und immer sichtbar (KINO-63, Nutzer: "dass man die version der app nie sieht ... winzig
  // aber sichtbar"): steht in der Kopfschale unter dem Schriftzug und am Telefon im Kopf. Gezählt wird sie bei jedem
  // Commit vom Git-Haken (appkern.werkzeuge vor-dem-commit, version.json der App); gezeigt wird die des Servers.
  // Liegt eine neuere bereit, zeigt die Marke sie hier dezent mit Pfeil und lädt auf Druck neu; ein kurzer Toast sagt
  // es einmal je Fassung. Ein Band unter dem Kopf gibt es dafür nicht mehr (KINO-234: "das stört das Layout").
  import { fassung, ruhig } from "../lib/fassung.svelte";
  import { sitzung } from "../lib/sitzung.svelte";
  import { toast } from "../lib/toast.svelte";

  const app = $derived(sitzung.app);
  const wann = $derived(ruhig() ? "Lädt beim nächsten Seitenwechsel von selbst" : "Lädt von selbst, sobald die laufende Arbeit fertig ist");

  let gemeldet = "";
  $effect(() => {
    const neu = fassung.neu;
    if (!neu || neu === gemeldet) return;
    gemeldet = neu;
    toast(`Neue Fassung ${neu} ist da. ${wann}.`);
  });
</script>

{#if fassung.neu}
  <button type="button" class="ak-fassungsmarke neu zahl-schrift" title="Neue Fassung {fassung.neu} ist da. {wann}. Druck lädt jetzt neu."
          aria-label="Neue Fassung {fassung.neu}: jetzt neu laden" onclick={() => location.reload()}>
    {app?.fassung ?? fassung.eingebaut}<i class="fa-solid fa-arrow-right" aria-hidden="true"></i>{fassung.neu}<i class="fa-solid fa-rotate" aria-hidden="true"></i></button>
{:else if app?.fassung}<span class="ak-fassungsmarke zahl-schrift" title="Fassung der App {app.fassung}, Appkern {app.appkern}">{app.fassung}</span>{/if}

<style>
  .ak-fassungsmarke { font-size: calc(var(--marke) * .8); line-height: 1; letter-spacing: .04em; color: var(--text-3); white-space: nowrap; }
  .ak-fassungsmarke.neu { display: inline-flex; align-items: center; gap: .4em; padding: 0; border: 0; background: none;
    color: var(--warn); font-family: inherit; cursor: pointer; }
  .ak-fassungsmarke.neu i { font-size: .9em; }
</style>
