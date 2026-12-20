<script lang="ts">
  // Die App selbst antwortet beim Start nicht: eine ganze Seite mit "Erneut versuchen". Später zeigt das nur der Kopf
  // (rotes Licht mit Neuversuch); ein Band unter dem Kopf gibt es nicht mehr, es sagte dasselbe (KINO-229). Die Probe
  // fragt von selbst mit wachsender Pause nach; sobald die App antwortet, holen Kopf und Seiten nach, was fehlt.
  import { pruefen, verbindung } from "../lib/erreichbar.svelte";

  // `nochmal`: was "Erneut versuchen" tut (beim Start: den Start wiederholen); sonst die Probe.
  // `ganz` nennen bestehende Aufrufe (Schale, RadioApp, fundus, Pinnwand); seit KINO-229 gibt es nur noch die ganze Seite
  let { nochmal }: { ganz?: boolean; nochmal?: () => Promise<unknown> } = $props();
  let selbst = $state(false);
  const prueft = $derived(selbst || verbindung.prueft);
  const meldung = $derived(verbindung.ok ? "Die App antwortet gerade nicht" : verbindung.meldung);

  async function versuchen() {
    selbst = true;
    try {
      await (nochmal ?? pruefen)();
    } finally {
      selbst = false;
    }
  }
</script>

<div class="anmeldung" style="height:100vh; height:100dvh">
  <div class="anmelde-karte leer-gross" style="width:min(460px, 94vw)">
    <i class="fa-solid fa-plug-circle-xmark"></i>
    <h2>{meldung}</h2>
    <p>Sie läuft vielleicht gerade neu an. Diese Seite versucht es von selbst wieder und macht weiter, sobald die App
      antwortet.</p>
    <button class="knopf primaer" onclick={versuchen} disabled={prueft}>
      <i class="fa-solid fa-rotate"></i> {prueft ? "Prüft ..." : "Erneut versuchen"}</button>
  </div>
</div>
