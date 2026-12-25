<script lang="ts">
  // Eigene Ansicht fürs Telefon: Reiter unten (Bereiche der App, Aufträge, Mehr); gestörte und ausgeschaltete
  // Verbindungen als Pille mit Licht im Kopf (KINO-227).
  // Höhe, Kopf, Fußleiste und sichere Ränder kommen allein aus stil/rahmen.css (data-rahmen), wie in jeder Telefonansicht.
  import { onMount } from "svelte";
  import { geraet } from "../../lib/geraet.svelte";
  import { fest } from "../../lib/stelle.svelte";
  import AnfrageOeffnen from "../AnfrageOeffnen.svelte";
  import { pruefen, verbindung } from "../../lib/erreichbar.svelte";
  import { auftraege, verfolgen } from "../../lib/auftraege.svelte";
  import Toasts from "../Toasts.svelte";
  import { gehe, navigation, umschalten, zurueck } from "../../lib/navigation.svelte";
  import type { Anfrage, Bereich, EinstellungsReiter } from "../../lib/typen";
  import { stoerung as stoerungVon, verbindungen, verbindungenVerfolgen } from "../../lib/verbindungen.svelte";
  import Vermisst from "../Vermisst.svelte";
  import Fassungsmarke from "../Fassungsmarke.svelte";
  import Einstellungen from "../Einstellungen.svelte";
  import Protokoll from "../Protokoll.svelte";
  import MobilAuftraege from "./MobilAuftraege.svelte";
  import MobilMehr from "./MobilMehr.svelte";
  import { einklappenVerfolgen, kopfZeigen, kopfZustand } from "../../lib/einklappen.svelte";

  // `reiterNamen` false: die Reiter unten nur mit Symbolen, der Name bleibt für Vorleser und als Tooltip (HELF-313)
  // `einklappen`: Seiten (Schlüssel der Bereiche), auf denen Kopf und Reiter beim Rollen nach unten weichen und beim
  // Hochrollen wiederkommen, etwa im Lesefluss (HELF-537); der sichere Rand oben bleibt frei
  // `quer`: am quer gehaltenen Telefon stehen die Reiter links statt unten (UEB-5), damit die knappe Höhe dem Inhalt
  // bleibt; die genannten Seiten ("seite/*": ihre Unterseiten) kommen dann auch ohne Kopf aus, seine Marken stehen unter
  // den Reitern
  // `dicht`: niedriger Kopf und niedrige Reiter nur mit Symbolen, damit der Inhalt mehr Zeilen bekommt (UEB-5)
  let { bereiche, oeffnen, einstellungen = [], auftraegeReiter = true, reiterNamen = true, einklappen = [], quer = [], dicht = false, hilfe = false }: {
    bereiche: Bereich[]; oeffnen?: (a: Anfrage) => Promise<string> | string; einstellungen?: EinstellungsReiter[];
    auftraegeReiter?: boolean; reiterNamen?: boolean; einklappen?: string[]; quer?: string[]; dicht?: boolean; hilfe?: boolean } = $props();

  onMount(() => {
    const a = verfolgen();
    const v = verbindungenVerfolgen();
    return () => {
      a();
      v();
    };
  });

  const reiter = $derived(bereiche.some((b) => b.reiter) ? bereiche.filter((b) => b.reiter) : bereiche.slice(0, 2));
  const weitere = $derived(bereiche.filter((b) => !reiter.includes(b)));
  const seite = $derived(navigation.seite || reiter[0]?.schluessel || "auftraege");
  let inhalt = $state<HTMLElement>();
  const mitEinklappen = $derived(einklappen.includes(seite));
  const weg = $derived(mitEinklappen && kopfZustand.eingeklappt);
  $effect(() => (mitEinklappen ? einklappenVerfolgen(() => inhalt) : undefined));
  // ein Seitenwechsel zeigt Kopf und Reiter wieder
  $effect(() => { void seite; void navigation.teile.join("/"); kopfZeigen(); });
  const seitlich = $derived(geraet.quer && quer.length > 0);
  const ohneKopf = $derived(seitlich && quer.includes(navigation.teile.length ? `${seite}/*` : seite));
  const bereich = $derived(bereiche.find((b) => b.schluessel === seite));
  const unterMehr = $derived(seite === "protokoll" || seite === "einstellungen" || (seite === "auftraege" && !auftraegeReiter)
                             || weitere.some((b) => b.schluessel === seite));
  const titel = $derived(bereich?.titel ?? ({ auftraege: "Aufträge", protokoll: "Protokoll", einstellungen: "Einstellungen", mehr: "Mehr" } as Record<string, string>)[seite] ?? "");
  const stoerung = $derived(stoerungVon(verbindungen.liste));   // vermisste zeigt nur das Minisymbol im Kopf
  const offen = $derived(auftraege.laufen + auftraege.warten);

  // Mehr ist ein Menü (WIKI-76): der erste Tipp öffnet es und merkt sich, woher man kam; der zweite schließt es und
  // führt dorthin zurück (ein Schritt zurück im Verlauf, damit "Zurück" danach nicht wieder im Menü landet). Ohne
  // Herkunft (etwa nach dem Neuladen auf /mehr) geht es zum ersten Reiter.
  let vorMehr = false;
  function mehrTippen() {
    if (seite !== "mehr") {
      vorMehr = true;
      gehe("mehr");
    } else if (vorMehr) {
      vorMehr = false;
      history.back();
    } else {
      gehe(reiter[0]?.schluessel ?? "auftraege");
    }
  }
  $effect(() => {
    if (seite !== "mehr") vorMehr = false;           // anders verlassen (Eintrag gewählt, Zurück): nichts mehr zu schließen
  });
</script>

{#snippet marken()}
  <Fassungsmarke />
  <Vermisst />
  {#if !verbindung.ok}
    <!-- die App antwortet nicht: rotes Licht im Kopf, ein Druck fragt sofort nach; kein Band darunter (KINO-229) -->
    <button class="pille warn" title="{verbindung.meldung}: erneut versuchen" aria-label="{verbindung.meldung}: erneut versuchen"
            onclick={() => pruefen()}><span class="punkt"></span><i class="fa-solid fa-plug-circle-xmark" aria-hidden="true"></i></button>
  {:else if stoerung}
    <!-- schmal nur Licht und Zeichen, damit der Titel Platz behält; der Name steht im Hinweis und für Vorleser -->
    <button class="pille warn" title="{stoerung.text}: {stoerung.hinweis}"
            aria-label="{stoerung.text}: {stoerung.hinweis}" onclick={() => gehe(stoerung.ziel)}><span class="punkt"></span>
      <i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i></button>
  {/if}
  {#if offen && seite !== "auftraege"}<button class="pille aktiv" onclick={() => gehe("auftraege")}><i class="fa-solid fa-gears"></i>{offen}</button>{/if}
{/snippet}

<div class="mobil" data-rahmen="app" data-eingeklappt={weg || undefined} data-quer={seitlich || undefined} data-dicht={dicht || undefined}>
  {#if !ohneKopf}
  <div class="t-kopf" data-rahmen="kopf" use:fest={"oben"} class:mit-aktionen={!!navigation.aktionen} class:eigen={!!navigation.kopf} inert={weg || undefined}>
    {#if navigation.kopf}
      <h1 class="ak-unsichtbar">{navigation.titel || titel}</h1>
      {@render navigation.kopf(marken)}
    {:else}
    {#if bereich && navigation.teile.length}
      <button class="rund" aria-label="Zurück" onclick={() => (bereich.zurueck ? zurueck(bereich.zurueck) : gehe(seite))}><i class="fa-solid fa-chevron-left"></i></button>
    {:else if unterMehr}<button class="rund" aria-label="Zurück" onclick={() => gehe("mehr")}><i class="fa-solid fa-chevron-left"></i></button>{/if}
    <h1>{navigation.titel || titel}</h1>
    {#if navigation.kennzeichen}<span class="pille"><i class="fa-solid {navigation.kennzeichen.symbol}"></i>{navigation.kennzeichen.text}</span>{/if}
    {#if navigation.aktionen}<span class="t-aktionen">{@render navigation.aktionen()}</span>{/if}
    {@render marken()}
    {/if}
  </div>
  {/if}
  <!-- eine neue Fassung zeigt die Fassungsmarke im Kopf, dazu kurz ein Toast; kein Band mehr (KINO-234) -->
  <div class="t-inhalt" data-rahmen="inhalt" bind:this={inhalt}>
    {#if bereich}
      <bereich.seite />
    {:else if seite === "anfrage" && oeffnen}
      <AnfrageOeffnen {oeffnen} />
    {:else if seite === "protokoll"}
      <Protokoll kompakt />
    {:else if seite === "einstellungen"}
      <Einstellungen reiter={einstellungen} />
    {:else if seite === "mehr"}
      <MobilMehr {weitere} auftraege={!auftraegeReiter} {hilfe} />
    {:else}
      <MobilAuftraege />
    {/if}
  </div>
  <!-- am Telefon stehen die Toasts über den Reitern unten, oben lägen sie auf den Knöpfen der Seite -->
  <Toasts unten />
  <nav class="t-reiter" class:nur-symbole={!reiterNamen || seitlich || dicht} data-rahmen={seitlich ? "seite" : "fuss"} use:fest={"unten"} inert={(weg && !seitlich) || undefined}>
    {#each reiter as b (b.schluessel)}
      <button class:aktiv={seite === b.schluessel} aria-label={b.kurz ?? b.titel} title={b.kurz ?? b.titel} onclick={() => umschalten(b.schluessel)}><i class="fa-solid {b.symbol}"></i><span class="t-reiter-name">{b.kurz ?? b.titel}</span></button>
    {/each}
    {#if auftraegeReiter}<button class:aktiv={seite === "auftraege"} aria-label="Aufträge" title="Aufträge" onclick={() => umschalten("auftraege")}><i class="fa-solid fa-list-check"></i><span class="t-reiter-name">Aufträge</span></button>{/if}
    <button class:aktiv={seite === "mehr" || unterMehr} aria-expanded={seite === "mehr"} aria-label={seite === "mehr" ? "Menü schließen" : "Mehr"} title={seite === "mehr" ? "Menü schließen" : "Mehr"}
            onclick={mehrTippen}><i class="fa-solid {seite === 'mehr' ? 'fa-xmark' : 'fa-ellipsis'}"></i><span class="t-reiter-name">Mehr</span></button>
    {#if ohneKopf}<div class="t-seitenfuss">{@render marken()}</div>{/if}
  </nav>
</div>
