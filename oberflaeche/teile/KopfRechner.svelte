<script lang="ts">
  // Ansicht am Rechner in der Form "kopf" (KINO-2): Kopf mit Pillen-Navigation, Band (App antwortet nicht oder neue
  // Fassung; gestörte Verbindungen zeigt allein der Kopf, KINO-227), Seite, unten was die App dort zeigt (`fuss`, etwa
  // eine Spieler- oder Betriebsleiste). Die Navigation ragt in den Inhalt; die Seite rollt nie selbst, nur ihre Felder.
  // Mit der Navigation "zeile" (HELF-537): `kopfMitte` oben in der Mitte, unten die Fußleiste des Hauses (Aufträge,
  // Verbindungen, Fassung; `fuss` steht dort rechts). `einklappen`: der Kopf weicht beim Rollen nach unten und kommt beim
  // kurzen Hochrollen wieder (lib/einklappen.svelte.ts).
  import { onMount, type Snippet } from "svelte";
  import AnfrageOeffnen from "./AnfrageOeffnen.svelte";
  import { verfolgen } from "../lib/auftraege.svelte";
  import { navigation } from "../lib/navigation.svelte";
  import type { Anfrage, Bereich, EinstellungsReiter } from "../lib/typen";
  import { verbindungenVerfolgen } from "../lib/verbindungen.svelte";
  import Auftraege from "./Auftraege.svelte";
  import Einstellungen from "./Einstellungen.svelte";
  import Toasts from "./Toasts.svelte";
  import Kopfleiste from "./Kopfleiste.svelte";
  import Protokoll from "./Protokoll.svelte";
  import Fuss from "./Fuss.svelte";
  import { einklappenVerfolgen, kopfZeigen, kopfZustand } from "../lib/einklappen.svelte";

  let { bereiche, oeffnen, einstellungen = [], kopf, fuss, schriftzug, unterzeile, praegung, zeichen, marke, auftraegeTitel, kopfNavigation = "pillen", auftraegeReiter = true, kopfMitte, einklappen = false, hilfe = false }: {
    bereiche: Bereich[]; oeffnen?: (a: Anfrage) => Promise<string> | string; einstellungen?: EinstellungsReiter[];
    kopf?: Snippet; fuss?: Snippet; schriftzug?: string; unterzeile?: string; praegung?: "silber" | "gold" | "schlicht"; zeichen?: string[]; marke?: string; auftraegeTitel?: string;
    kopfNavigation?: "pillen" | "schlicht" | "zeile" | "flach"; auftraegeReiter?: boolean; kopfMitte?: Snippet; einklappen?: boolean; hilfe?: boolean } = $props();
  let mitte = $state<HTMLElement>();
  onMount(() => (einklappen ? einklappenVerfolgen(() => mitte) : undefined));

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
  // ein Seitenwechsel zeigt den Kopf wieder
  $effect(() => { void seite; void navigation.teile.join("/"); kopfZeigen(); });
</script>

<div class="fenster-voll ak-kopfschale" data-navigation={kopfNavigation}>
  <Kopfleiste {bereiche} {seite} {schriftzug} {unterzeile} {praegung} {zeichen} {marke} {auftraegeTitel} navigation={kopfNavigation} rechts={kopf} mitte={kopfMitte} {auftraegeReiter} mitHilfe={hilfe}
             eingeklappt={einklappen && kopfZustand.eingeklappt} />
  <!-- keine Verbindung zur App zeigt nur der Kopf mit Neuversuch; ein Band darunter sagte dasselbe (KINO-229) -->
  <!-- eine neue Fassung zeigt die Fassungsmarke im Kopf, dazu kurz ein Toast; kein Band mehr (KINO-234). Die zweite
       Zeile des Rasters ist der Anker der Toasts, ohne eigene Höhe -->
  <Toasts />
  <main class="ak-kopfschale-mitte" bind:this={mitte}>
    {#if bereich}
      <section class="seite"><bereich.seite /></section>
    {:else if seite === "anfrage" && oeffnen}
      <section class="seite"><AnfrageOeffnen {oeffnen} /></section>
    {:else if seite === "protokoll"}
      <Protokoll />
    {:else if seite === "einstellungen"}
      <Einstellungen reiter={einstellungen} />
    {:else}
      <Auftraege titel={auftraegeTitel} />
    {/if}
  </main>
  {#if kopfNavigation === "zeile"}<div class="ak-kopfschale-fuss"><Fuss rechts={fuss} /></div>
  {:else if fuss}<div class="ak-kopfschale-fuss">{@render fuss()}</div>{/if}
</div>
