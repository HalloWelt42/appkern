<script lang="ts">
  // Darstellung (HELF-439) ohne Tafel, auf Wunsch des Nutzers: ein Knopf schaltet das Thema reihum weiter, das Symbol
  // zeigt das gewählte (Rechner = wie das System, Mond = dunkel, Sonne = hell). Bietet die App Schriftstufen an (Schale
  // `ansicht.schrift`), stehen daneben Schrift kleiner und größer. Die eine Bauweise für beide Formen der Schale
  // (Kopfleiste und Kopf der Leiste), damit die Darstellung in jeder Breite und bei eingeklappter Seitenleiste
  // erreichbar ist. Klassen mit ak-kopf- (Stil in stil/kopfschale.css).
  import { anzeige, anzeigeSetzen, schriftSchritt, SCHRIFTSTUFEN, type Thema } from "../lib/anzeige.svelte";

  const REIHE: Thema[] = ["system", "dunkel", "hell"];
  const SYMBOL: Record<Thema, string> = { system: "fa-desktop", dunkel: "fa-moon", hell: "fa-sun" };
  const NAME: Record<Thema, string> = { system: "wie das System", dunkel: "dunkel", hell: "hell" };
  const naechstes = $derived(REIHE[(REIHE.indexOf(anzeige.thema) + 1) % REIHE.length]);
  const schriftIndex = $derived(SCHRIFTSTUFEN.findIndex(([s]) => s === anzeige.schrift));
  const schriftName = $derived(SCHRIFTSTUFEN[schriftIndex]?.[1] ?? "");
</script>

<div class="ak-kopf-darstellung">
  {#if anzeige.schrift}
    <button class="rund" type="button" aria-label="Schrift kleiner" title="Schrift kleiner (jetzt {schriftName})"
            disabled={schriftIndex <= 0} onclick={() => schriftSchritt(-1)}><span class="ak-kopf-schriftzeichen klein">A</span></button>
    <button class="rund" type="button" aria-label="Schrift größer" title="Schrift größer (jetzt {schriftName})"
            disabled={schriftIndex >= SCHRIFTSTUFEN.length - 1} onclick={() => schriftSchritt(1)}><span class="ak-kopf-schriftzeichen">A</span></button>
  {/if}
  <button class="rund" type="button" aria-label="Thema: {NAME[anzeige.thema]}, weiter zu {NAME[naechstes]}"
          title="Thema {NAME[anzeige.thema]}; Klick: {NAME[naechstes]}" onclick={() => anzeigeSetzen({ thema: naechstes })}>
    <i class="fa-solid {SYMBOL[anzeige.thema]}"></i></button>
</div>
