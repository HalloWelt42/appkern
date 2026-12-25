<script lang="ts">
  // Tafel des Werkhefts (UEB-5, HELF-630): schwebt über dem Blatt; Escape oder ein Tipp daneben schließt sie. Die Taste,
  // die sie öffnet, trägt data-tafeltaste und schaltet selbst um. Wo sie steht, sagt die Klasse der App (`klasse`).
  import type { Snippet } from "svelte";

  let { titel, zeigen = true, klasse = "", onschliessen, children }: {
    titel: string; zeigen?: boolean; klasse?: string; onschliessen: () => void; children: Snippet } = $props();
  let wurzel: HTMLElement;

  // was beim Klick aus der Tafel verschwindet, ist schon nicht mehr in der Seite: es zählt der Weg des Ereignisses
  function draussen(e: MouseEvent): void {
    const weg = e.composedPath();
    if (!weg.includes(wurzel) && !weg.some((k) => k instanceof HTMLElement && "tafeltaste" in k.dataset)) onschliessen();
  }
</script>

<svelte:window onclick={draussen} onkeydown={(e) => e.key === "Escape" && onschliessen()} />

<div class="wh-tafel {klasse}" role="dialog" aria-label={titel} bind:this={wurzel}>
  {#if zeigen}<h2 class="wh-tafel-titel">{titel}</h2>{/if}
  {@render children()}
</div>
