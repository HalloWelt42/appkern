<script lang="ts">
  // Die Fassung der App, winzig und immer sichtbar (KINO-63, Nutzer: "dass man die version der app nie sieht ... winzig
  // aber sichtbar"): steht in der Kopfschale unter dem Schriftzug und am Telefon im Kopf. Gezählt wird sie bei jedem
  // Commit vom Git-Haken (appkern.werkzeuge vor-dem-commit, version.json der App); gezeigt wird die des Servers, eine
  // neuere meldet die Schale ohnehin.
  import { sitzung } from "../lib/sitzung.svelte";

  const app = $derived(sitzung.app);
</script>

{#if app?.fassung}<span class="ak-fassungsmarke zahl-schrift" title="Fassung der App {app.fassung}, Appkern {app.appkern}">{app.fassung}</span>{/if}

<style>
  .ak-fassungsmarke { font-size: calc(var(--marke) * .8); line-height: 1; letter-spacing: .04em; color: var(--text-3); white-space: nowrap; }
</style>
