<script lang="ts">
  // Die kurzen Meldungen der Schale (KINO-234): rechts direkt unter dem Kopf (am Telefon über den Reitern unten), schweben über der Seite und verschieben
  // nichts; ein Klick schließt eine Meldung vorzeitig. Jede Schale setzt den Anker gleich hinter ihren Kopf (ein
  // Streifen ohne Höhe), damit die Meldungen nie über Kopf, Navigation oder Fuß liegen; die Apps rufen nur `toast(...)`.
  import { toasts, toastSchliessen } from "../lib/toast.svelte";

  // `unten`: der Anker steht vor einer Leiste unten (Telefon), die Meldungen wachsen von dort nach oben
  let { unten = false }: { unten?: boolean } = $props();

  const SYMBOL = { info: "fa-circle-info", gut: "fa-circle-check", warn: "fa-triangle-exclamation" } as const;
</script>

<div class="ak-toast-anker" class:unten><div class="ak-toasts" role="status" aria-live="polite">
  {#each toasts as t (t.nr)}
    <button type="button" class="ak-toast {t.art}" title="Meldung schließen" onclick={() => toastSchliessen(t.nr)}>
      <i class="fa-solid {SYMBOL[t.art]}" aria-hidden="true"></i><span>{t.text}</span>
    </button>
  {/each}
</div></div>

<style>
  .ak-toast-anker { position: relative; block-size: 0; z-index: 60; }
  .ak-toast-anker.unten .ak-toasts { inset-block-start: auto; inset-block-end: 8px; inset-inline: 16px; justify-items: stretch; max-inline-size: none; }
  .ak-toasts { position: absolute; inset-block-start: calc(var(--ak-ueberstand, 0px) + 8px); inset-inline-end: 16px; display: grid; gap: 6px;
    justify-items: end; max-inline-size: min(420px, calc(100vw - 32px)); pointer-events: none; }
  .ak-toast { pointer-events: auto; display: flex; align-items: center; gap: 8px; padding: 8px 12px; border: 0;
    border-radius: var(--r2); background: var(--flaeche); color: var(--text); font: inherit;
    font-size: var(--klein); text-align: start; cursor: pointer; box-shadow: var(--schatten-schwebend);
    animation: ak-toast-rein .18s ease-out; }
  .ak-toast i { flex: none; color: var(--text-3); }
  .ak-toast.gut i { color: var(--gut); }
  .ak-toast.warn i { color: var(--warn); }
  @keyframes ak-toast-rein { from { opacity: 0; transform: translateY(-6px); } }
  @media (prefers-reduced-motion: reduce) { .ak-toast { animation: none; } }
</style>
