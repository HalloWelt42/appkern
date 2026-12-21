<script lang="ts">
  // Nachladen beim Rollen (IMG-16): steht am Ende einer abschnittsweise geladenen Liste. Kommt es in Sicht (auch in
  // einem Rollfeld der Schale), holt es über `onmehr` den nächsten Abschnitt; der Server bleibt abschnittsweise. Zeigt den
  // Stand ("1.240 von 5.486 geladen"), während des Ladens einen Hinweis und bei einem Fehler "Erneut versuchen". Keinen
  // Knopf zum Weiterblättern (HELF-541, Nutzer 22.12.2026: alles lädt beim Rollen von selbst nach); ein Ende, das nach
  // dem Laden noch in Sicht ist, lädt gleich weiter. Ob es mehr gibt, sagt `weiter` (eine Liste mit Fortsetzungsmarke),
  // sonst der Vergleich mit `gesamt`. Klassen mit dem Kürzel nl-.
  let { geladen, gesamt = null, weiter = undefined, laedt = false, fehler = "", onmehr, einheit = "geladen" }:
    { geladen: number; gesamt?: number | null; weiter?: boolean; laedt?: boolean; fehler?: string; onmehr: () => void;
      einheit?: string } = $props();

  const zahl = (n: number) => n.toLocaleString("de-DE");
  const mehr = $derived(weiter ?? (gesamt === null || geladen < gesamt));
  let ende = $state<HTMLDivElement>();
  // wie viele geladen waren, als zuletzt von selbst nachgeladen wurde: brachte das nichts (die Quelle verspricht mehr, als
  // sie liefert), lädt es nicht wieder und wieder von selbst (sonst fragte ein Ende in Sicht endlos dasselbe ab)
  let ausgeloest = -1;
  $effect(() => {
    void gesamt;
    void weiter;
    ausgeloest = -1;
  });

  // in Sicht: nachladen, solange es mehr gibt, nicht gerade geladen wird und kein Fehler steht. Nach jedem Laden neu
  // beobachten: ein Beobachter meldet nur Wechsel, ein Ende, das nach dem Laden noch in Sicht ist, sonst nie wieder
  $effect(() => {
    void geladen;
    void laedt;
    if (!ende) return;
    const beobachter = new IntersectionObserver((e) => {
      if (!e.some((x) => x.isIntersecting) || !mehr || laedt || fehler || geladen === ausgeloest) return;
      ausgeloest = geladen;
      onmehr();
    }, { rootMargin: "600px 0px" });
    beobachter.observe(ende);
    return () => beobachter.disconnect();
  });
</script>

<div class="nl" bind:this={ende} aria-live="polite">
  {#if fehler}
    <span class="nl-fehler"><i class="fa-solid fa-triangle-exclamation"></i>{fehler}</span>
    <button class="knopf klein" onclick={onmehr}><i class="fa-solid fa-rotate"></i>Erneut versuchen</button>
  {:else if laedt}
    <span class="nl-stand"><i class="fa-solid fa-spinner fa-spin"></i>Lädt weitere …</span>
  {:else if mehr}
    <span class="nl-stand">{zahl(geladen)}{gesamt !== null ? ` von ${zahl(gesamt)}` : ""} {einheit}</span>
  {:else if geladen}
    <span class="nl-stand">Alle {zahl(geladen)} {einheit}</span>
  {/if}
</div>

<style>
  .nl { display: flex; align-items: center; justify-content: center; gap: var(--a3); flex-wrap: wrap; min-height: var(--knopf-hoehe);
        padding: var(--a3) 0; font-size: var(--klein); color: var(--text-3); }
  .nl-stand { display: inline-flex; align-items: center; gap: var(--a2); font-variant-numeric: tabular-nums; }
  .nl-fehler { display: inline-flex; align-items: center; gap: var(--a2); color: var(--gefahr); }
</style>
