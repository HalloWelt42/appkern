<script lang="ts">
  // Ansicht am Rechner: Kopf, Band (App antwortet nicht oder neue Fassung; gestörte
  // Verbindungen zeigt allein der Kopf, KINO-227), Navigation, Seite
  // (Aufträge mit Leiste).
  import { onMount } from "svelte";
  import AnfrageOeffnen from "./AnfrageOeffnen.svelte";
  import { verfolgen } from "../lib/auftraege.svelte";
  import { navigation } from "../lib/navigation.svelte";
  import type { Anfrage, Bereich, EinstellungsReiter } from "../lib/typen";
  import { verbindungenVerfolgen } from "../lib/verbindungen.svelte";
  import Auftraege from "./Auftraege.svelte";
  import Einstellungen from "./Einstellungen.svelte";
  import Toasts from "./Toasts.svelte";
  import Kopf from "./Kopf.svelte";
  import Navigation from "./Navigation.svelte";
  import Protokoll from "./Protokoll.svelte";
  import Fuss from "./Fuss.svelte";
  import type { Snippet } from "svelte";
  import { anzeige } from "../lib/anzeige.svelte";

  // `kopf`, `kopfMitte`, `navigation`, `fuss`: was die App in Kopf (rechts und Mitte), Seitenleiste (unter den
  // Bereichen) und Fußleiste zeigt
  let { bereiche, oeffnen, einstellungen = [], kopf, kopfMitte, navigation: navZusatz, fuss }: {
    bereiche: Bereich[]; oeffnen?: (a: Anfrage) => Promise<string> | string; einstellungen?: EinstellungsReiter[];
    kopf?: Snippet; kopfMitte?: Snippet; navigation?: Snippet; fuss?: Snippet } = $props();

  onMount(() => {
    const auftraegeStoppen = verfolgen();
    const verbindungenStoppen = verbindungenVerfolgen();
    return () => {
      auftraegeStoppen();
      verbindungenStoppen();
    };
  });

  const seite = $derived(navigation.seite || bereiche[0]?.schluessel || "auftraege");
  const bereich = $derived(bereiche.find((b) => b.schluessel === seite));
</script>

<div class="fenster-voll">
  <Kopf rechts={kopf} mitte={kopfMitte} />
  <!-- keine Verbindung zur App zeigt nur der Kopf mit Neuversuch; ein Band darunter sagte dasselbe (KINO-229) -->
  <!-- eine neue Fassung zeigt die Fassungsmarke im Kopf, dazu kurz ein Toast; kein Band mehr (KINO-234). Die zweite
       Zeile des Rasters ist der Anker der Toasts, ohne eigene Höhe -->
  <Toasts />
  <div class="geruest" class:mit-leiste={!bereich && seite === "auftraege"} class:eingeklappt={anzeige.eingeklappt}>
    <Navigation {bereiche} {seite} zusatz={navZusatz} />
    {#if bereich}
      <section class="seite"><bereich.seite /></section>
    {:else if seite === "anfrage" && oeffnen}
      <section class="seite"><AnfrageOeffnen {oeffnen} /></section>
    {:else if seite === "protokoll"}
      <Protokoll />
    {:else if seite === "einstellungen"}
      <Einstellungen reiter={einstellungen} />
    {:else}
      <Auftraege />
    {/if}
  </div>
  <Fuss rechts={fuss} />
</div>
