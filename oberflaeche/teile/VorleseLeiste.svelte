<script lang="ts">
  // Leiste beim Vorlesen (HELF-537, wie in Klartext): Satz zurück, Pause und Weiter, Satz vor, "Satz n von m", Tempo,
  // Beenden. Sie steht unten in der Mitte, solange etwas vorgelesen wird; die Schale zeigt sie für jede App. Springen und
  // Tempo nur, wenn der Weg der App es kann (Zeile `plan`); sonst nur Pause und Beenden. Apps mit eigener Leiste unten
  // heben sie mit --vorleseleiste-unten an.
  import { TEMPI, vorleser } from "../lib/vorlesen.svelte";

  const plan = $derived(vorleser.plan);
  const nr = $derived(vorleser.nummer);
  const zahl = (t: number) => t.toLocaleString("de-DE", { maximumFractionDigits: 1 });

  function zurueck(): void {
    // im ersten Stück eines Satzes zum vorigen, sonst an den Anfang dieses Satzes (wie beim Hören üblich)
    const s = vorleser.stelle();
    vorleser.springen(s && s.zeit > 2 ? nr : nr - 1);
  }

  function tempoWeiter(): void {
    const i = (TEMPI as readonly number[]).indexOf(vorleser.tempo);
    vorleser.tempoSetzen(TEMPI[(i + 1) % TEMPI.length]);
  }
</script>

{#if vorleser.kennung}
  <div class="ak-vorleseleiste" role="toolbar" aria-label="Vorlesen">
    {#if plan?.springbar}
      <button class="rund" type="button" title="Satz zurück" aria-label="Satz zurück" onclick={zurueck}>
        <i class="fa-solid fa-backward-step"></i></button>
    {/if}
    <button class="rund ak-vorleseleiste-haupt" type="button" title={vorleser.pausiert ? "Weiter" : "Pause"} aria-label={vorleser.pausiert ? "Weiter" : "Pause"}
            onclick={() => (vorleser.pausiert ? vorleser.weiter() : vorleser.pause())}>
      <i class="fa-solid {vorleser.wartet && !vorleser.pausiert ? 'fa-spinner fa-spin' : vorleser.pausiert ? 'fa-play' : 'fa-pause'}"></i></button>
    {#if plan?.springbar}
      <button class="rund" type="button" title="Satz vor" aria-label="Satz vor" disabled={nr >= plan.saetze - 1} onclick={() => vorleser.springen(nr + 1)}>
        <i class="fa-solid fa-forward-step"></i></button>
    {/if}
    {#if plan}
      <span class="ak-vorleseleiste-stand" title="Satz {nr + 1} von {plan.saetze}"><b>{nr + 1}</b>/{plan.saetze}</span>
    {/if}
    {#if plan?.tempo && plan.springbar}
      <button class="knopf ak-vorleseleiste-tempo" type="button" title="Tempo wechseln" aria-label="Tempo {zahl(vorleser.tempo)}fach" onclick={tempoWeiter}>
        {zahl(vorleser.tempo)}×</button>
    {/if}
    <button class="rund" type="button" title="Vorlesen beenden" aria-label="Vorlesen beenden" onclick={() => vorleser.anhalten()}>
      <i class="fa-solid fa-stop"></i></button>
  </div>
{/if}

<style>
  .ak-vorleseleiste {
    position: fixed; left: 50%; transform: translateX(-50%); z-index: 60;
    bottom: calc(var(--vorleseleiste-unten, var(--a5)) + env(safe-area-inset-bottom));
    display: flex; align-items: center; gap: var(--a1); padding: var(--a1) var(--a2); border-radius: 999px;
    background: var(--flaeche); box-shadow: var(--schatten-schwebend);
  }
  :global([data-rahmen="app"]) .ak-vorleseleiste { bottom: calc(var(--rahmen-fuss) + var(--a2)); }
  :global([data-rahmen="app"][data-eingeklappt]) .ak-vorleseleiste { bottom: var(--a3); }
  .ak-vorleseleiste-haupt { background: var(--akzent-flaeche); color: var(--auf-akzent); }
  .ak-vorleseleiste-stand { font-family: var(--schrift-zahl); font-variant-numeric: tabular-nums; font-size: var(--klein); color: var(--text-3); padding: 0 var(--a2); white-space: nowrap; }
  .ak-vorleseleiste-stand b { color: var(--text); font-weight: 600; }
  .ak-vorleseleiste-tempo { min-width: 3.4em; font-family: var(--schrift-zahl); font-variant-numeric: tabular-nums; }
</style>
