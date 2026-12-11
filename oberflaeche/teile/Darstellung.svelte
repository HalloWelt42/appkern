<script lang="ts">
  // Darstellung (HELF-439): ein Knopf im Kopf, darunter eine Tafel mit Thema (Hell, Dunkel, System) und, wenn die App
  // Schriftstufen anbietet (Schale `ansicht.schrift`), der Schrift kleiner und größer. Die eine Bauweise für beide
  // Formen der Schale (Kopfleiste und Kopf der Leiste), damit die Darstellung in jeder Breite und auch bei
  // eingeklappter Seitenleiste erreichbar ist. Klassen mit ak-kopf- (Stil in stil/kopfschale.css).
  import { anzeige, anzeigeSetzen, schriftSchritt, SCHRIFTSTUFEN, THEMEN, type Thema } from "../lib/anzeige.svelte";

  let tafel = $state(false);
  const SYMBOL: Record<Thema, string> = { hell: "fa-sun", dunkel: "fa-moon", system: "fa-circle-half-stroke" };
  const schriftIndex = $derived(SCHRIFTSTUFEN.findIndex(([s]) => s === anzeige.schrift));
  const schriftName = $derived(SCHRIFTSTUFEN[schriftIndex]?.[1] ?? "");

  function schliessen(e: MouseEvent) {
    if (tafel && !(e.target as Element).closest(".ak-kopf-darstellung")) tafel = false;
  }
</script>

<svelte:window onclick={schliessen} onkeydown={(e) => e.key === "Escape" && (tafel = false)} />

<div class="ak-kopf-darstellung">
  <button class="knopf" type="button" aria-expanded={tafel} title="Darstellung: Thema und Schrift" onclick={() => (tafel = !tafel)}>
    <i class="fa-solid fa-circle-half-stroke"></i><span class="ak-kopf-knopftext">Darstellung</span></button>
  {#if tafel}
    <div class="ak-kopf-tafel" role="dialog" aria-label="Darstellung">
      <h3>Thema</h3>
      <div class="segment" role="group" aria-label="Thema">
        {#each THEMEN as [t, name] (t)}
          <button type="button" class:aktiv={anzeige.thema === t} aria-pressed={anzeige.thema === t} onclick={() => anzeigeSetzen({ thema: t })}>
            <i class="fa-solid {SYMBOL[t]}"></i>{t === "system" ? "System" : name}</button>
        {/each}
      </div>
      {#if anzeige.schrift}
        <h3>Schrift</h3>
        <div class="ak-kopf-schrift">
          <button class="knopf" type="button" aria-label="Schrift kleiner" title="Schrift kleiner" disabled={schriftIndex <= 0} onclick={() => schriftSchritt(-1)}><i class="fa-solid fa-minus"></i></button>
          <output>{schriftName}</output>
          <button class="knopf" type="button" aria-label="Schrift größer" title="Schrift größer" disabled={schriftIndex >= SCHRIFTSTUFEN.length - 1} onclick={() => schriftSchritt(1)}><i class="fa-solid fa-plus"></i></button>
        </div>
      {/if}
    </div>
  {/if}
</div>
