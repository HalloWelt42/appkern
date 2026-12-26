<script lang="ts">
  // Kopf der Schale in der Form "kopf" (KINO-2, nach dem Vorbild der Radio-App, mockups/radio-filter/rechner.html):
  // links der Schriftzug der App in Prägung (Silber oder Gold wie BASIC und PRO der Radio-App) mit Unterzeile, mittig die
  // Pillen-Navigation, die in den Inhalt ragt (Bereiche der App, dann die Aufträge der App), jede Taste mit Tastenlicht;
  // rechts Verbindungen, was die App dort zeigt (`rechts`), Darstellung (Thema und Schrift), Protokoll, Einstellungen und
  // Abmelden. Unter 700 Pixeln stehen in der Navigation nur Symbole, die gewählte mit Namen. `navigation` "schlicht"
  // (KINO-29): die Bereiche als eine Reihe im Kopf, ohne Schiene und Tastenlicht, die Wahl über Fläche und Schrift;
  // laufende Aufträge zeigt die Zahl an Aufträge. `navigation` "zeile" (HELF-537, Entwurf Lesesaal): oben Schriftzug,
  // `mitte` (etwa eine Suche) und Bedienung; darunter eine Zeile mit den Bereichen der ersten Gruppe als Wörter links und
  // denen der übrigen Gruppen als Symbole mit Zahl rechts, dazu Aufträge, Protokoll und Einstellungen. `eingeklappt`
  // schiebt den ganzen Kopf nach oben aus dem Bild (Option `einklappen` der Schale).
  import type { Snippet } from "svelte";
  import Darstellung from "./Darstellung.svelte";
  import { auftraege } from "../lib/auftraege.svelte";
  import { pruefen, verbindung } from "../lib/erreichbar.svelte";
  import { gehe, navigation as ort, umschalten } from "../lib/navigation.svelte";
  import { abmelden, ohneAnmeldung, sitzung } from "../lib/sitzung.svelte";
  import type { Bereich, Tastenlicht } from "../lib/typen";
  import { stoerung as stoerungVon, verbindungen } from "../lib/verbindungen.svelte";
  import { fest } from "../lib/stelle.svelte";
  import { hilfe } from "../lib/hilfe.svelte";
  import Fassungsmarke from "./Fassungsmarke.svelte";

  // `auftraegeReiter` false (KINO-125): keine eigene Taste für die Aufträge im Kopf; die App führt anders dorthin
  let { bereiche, seite, schriftzug, unterzeile = "", praegung = "silber", zeichen = [], marke = "", auftraegeTitel = "Aufträge", rechts, mitte, navigation = "pillen", auftraegeReiter = true, eingeklappt = false, mitHilfe = false }: {
    bereiche: Bereich[]; seite: string; schriftzug?: string; unterzeile?: string; praegung?: "silber" | "gold" | "schlicht"; zeichen?: string[]; marke?: string;
    auftraegeTitel?: string; rechts?: Snippet; mitte?: Snippet; navigation?: "pillen" | "schlicht" | "zeile" | "flach"; auftraegeReiter?: boolean; eingeklappt?: boolean; mitHilfe?: boolean } = $props();
  const zeile = $derived(navigation === "zeile");
  // in der Zeile: die erste Gruppe als Wörter, jede weitere als eigener Block mit Symbolen
  const gruppen = $derived.by(() => {
    const liste: { name: string; bereiche: Bereich[] }[] = [];
    for (const b of bereiche) {
      const name = b.gruppe ?? "";
      const g = liste.find((x) => x.name === name);
      if (g) g.bereiche.push(b); else liste.push({ name, bereiche: [b] });
    }
    return liste;
  });
  // Höhe des Kopfs für das Einklappen (er schiebt sich um sie nach oben)
  let hoehe = $state(0);

  const app = $derived(sitzung.app!);
  // Tasten ohne Wirkung zeigt der Kopf nicht als Tasten (HELF-518): der Schriftzug führt zum ersten Bereich und ist dort
  // kein Verweis; eine Navigation mit nur einem Eintrag entfällt, jede Unterseite führt selbst zurück.
  const start = $derived(bereiche[0]?.schluessel ?? "auftraege");
  const amStart = $derived(seite === start && !ort.teile.length);
  const mitNavigation = $derived(bereiche.length + (auftraegeReiter ? 1 : 0) > 1);
  const konto = $derived(sitzung.konto!);
  const offen = $derived(auftraege.laufen + auftraege.warten);
  const stoerung = $derived(stoerungVon(verbindungen.liste));


  function lichtVon(b: Bereich): Tastenlicht | null {
    return b.licht?.() ?? (seite === b.schluessel ? { farbe: "gruen" } : null);
  }
  // Eine Zeile nur, wenn die Navigation mittig zwischen Schriftzug und Bedienung passt (KINO-229). Gemessen werden die
  // eigenen Breiten der Teile (Inhalt, nicht die Spalte, in der sie gerade stehen), damit das Umstellen selbst nichts
  // ändert und der Kopf nie hin und her kippt; neu gemessen, wenn sich Fenster, Schrift oder ein Teil ändern.
  let kopf = $state<HTMLElement>();
  let eng = $state(false);
  let abstand = 0;      // zwischen den Teilen, wenn alles in einer Zeile steht; zweizeilig ist er kleiner (HELF-713)
  function messen(): void {
    if (!kopf) return;
    hoehe = kopf.offsetHeight;
    if (zeile) { eng = false; return; }
    const s = getComputedStyle(kopf);
    const platz = kopf.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
    if (!kopf.hasAttribute("data-eng")) abstand = parseFloat(s.columnGap) || 0;
    const breite = (el: Element | null) => (el instanceof HTMLElement ? el.scrollWidth : 0);
    const schiene = kopf.querySelector<HTMLElement>(".ak-pillen-schiene");
    let nav = 0;
    if (schiene) {
      const ss = getComputedStyle(schiene);
      const pillen = [...schiene.children].map((c) => c.getBoundingClientRect().width);
      nav = pillen.reduce((a, b) => a + b, 0) + (parseFloat(ss.columnGap) || 0) * Math.max(0, pillen.length - 1)
        + parseFloat(ss.paddingLeft) + parseFloat(ss.paddingRight);
    }
    const marke = breite(kopf.querySelector(".ak-kopf-marke")), rechts = breite(kopf.querySelector(".ak-kopf-rechts"));
    // "flach": die Navigation steht gleich hinter dem Schriftzug, nicht mittig; es zählt die Summe der drei Teile (UEB-2)
    const seiten = navigation === "flach" ? marke + rechts : 2 * Math.max(marke, rechts);
    eng = nav > 0 && nav + seiten + 2 * abstand > platz + 1;
  }
  $effect(() => {
    if (!kopf) return;
    const beob = new ResizeObserver(messen);
    for (const el of [kopf, ...kopf.querySelectorAll(".ak-kopf-marke, .ak-kopf-mitte, .ak-kopf-rechts, .ak-kopf-rechts > *, .ak-pillen-schiene > *")]) beob.observe(el);
    messen();
    return () => beob.disconnect();
  });
  const auftragsLicht = $derived<Tastenlicht | null>(auftraege.laufen ? { farbe: "gelb" } : seite === "auftraege" ? { farbe: "gruen" } : null);
</script>


<header class="ak-kopfleiste" data-navigation={navigation} data-eng={eng || undefined} data-eingeklappt={eingeklappt || undefined}
        style:--ak-kopf-h="{hoehe}px" inert={eingeklappt || undefined} bind:this={kopf} use:fest={"oben"}>
  <div class="ak-kopf-marke" class:mit-bild={!!marke}>
    {#if marke}<img class="ak-kopf-bild" src={marke} alt="" aria-hidden="true" />{/if}
    {#snippet zug()}{#if zeichen.length && !marke}<span class="ak-schriftzug-zeichen" aria-hidden="true">{#each zeichen.slice(0, 4) as farbe}<i style:background={farbe}></i>{/each}</span>{/if}{schriftzug ?? app.name.toUpperCase()}{/snippet}
    {#if amStart}<span class="ak-schriftzug" data-praegung={praegung} role="img" aria-label={app.name}>{@render zug()}</span>
    {:else}<a class="ak-schriftzug" data-praegung={praegung} href="/" aria-label="{app.name}, zum Anfang"
       onclick={(e) => { e.preventDefault(); gehe(start); }}>{@render zug()}</a>{/if}
    {#if unterzeile}<span class="ak-kopf-unterzeile">{unterzeile}</span>{/if}
    <Fassungsmarke />
  </div>

  {#if zeile && mitte}<div class="ak-kopf-mitte">{@render mitte()}</div>{/if}
  {#if zeile}<nav class="ak-kopf-zeile" aria-label="Bereiche">
    {#snippet gruppe(g: { name: string; bereiche: Bereich[] }, gi: number)}
      <div class={gi === 0 ? "ak-zeile-haupt" : "ak-zeile-neben"}>
        {#each g.bereiche as b (b.schluessel)}
          {@const z = b.zahl?.() ?? 0}
          {#if gi === 0}
            <button class="ak-zeile-wort" type="button" class:aktiv={seite === b.schluessel} aria-current={seite === b.schluessel ? "page" : undefined}
                    title={b.hinweis ? `${b.titel}: ${b.hinweis}` : b.titel} onclick={() => umschalten(b.schluessel)}>{b.titel}{#if z}<sup class="ak-zeile-zahl">{z}</sup>{/if}</button>
          {:else}
            <button class="rund ak-zeile-symbol" type="button" class:aktiv={seite === b.schluessel} aria-current={seite === b.schluessel ? "page" : undefined}
                    title={b.hinweis ? `${b.titel}: ${b.hinweis}` : b.titel} aria-label={b.titel} onclick={() => umschalten(b.schluessel)}>
              <i class="fa-solid {b.symbol}"></i>{#if z}<sup class="ak-zeile-zahl">{z}</sup>{/if}</button>
          {/if}
        {/each}
        {#if gi === gruppen.length - 1}
          <!-- in der Zeile stehen die Aufträge immer bei Protokoll und Einstellungen; `auftraegeReiter` gilt dann nur am Telefon -->
          {#if zeile}
            <button class="rund ak-zeile-symbol" type="button" class:aktiv={seite === "auftraege"} title="{auftraegeTitel}: was die App im Hintergrund erledigt{offen ? `, ${offen} offen` : ''}"
                    aria-label={auftraegeTitel} onclick={() => umschalten("auftraege")}><i class="fa-solid fa-list-check"></i>{#if offen}<sup class="ak-zeile-zahl">{offen}</sup>{/if}</button>
          {/if}
          <button class="rund ak-zeile-symbol" type="button" class:aktiv={seite === "protokoll"} title="Protokoll: was in der App geschah" aria-label="Protokoll" onclick={() => umschalten("protokoll")}>
            <i class="fa-solid fa-scroll"></i></button>
          <button class="rund ak-zeile-symbol" type="button" class:aktiv={seite === "einstellungen"} title="Einstellungen: Verbindungen, Zugang, Sicherung, Verhalten" aria-label="Einstellungen" onclick={() => umschalten("einstellungen")}>
            <i class="fa-solid fa-sliders"></i></button>
        {/if}
      </div>
    {/snippet}
    {#if gruppen[0]}{@render gruppe(gruppen[0], 0)}{/if}
    <div class="ak-zeile-rechts">{#each gruppen.slice(1) as g, i (g.name)}{@render gruppe(g, i + 1)}{/each}</div>
  </nav>{:else if mitNavigation}<nav class="ak-pillen" aria-label="Bereiche"><div class="ak-pillen-schiene">
    {#each bereiche as b, i (b.schluessel)}
      {@const l = lichtVon(b)}
      <button class="ak-pille" type="button" aria-current={seite === b.schluessel ? "page" : undefined}
              title={b.hinweis ? `${b.titel}: ${b.hinweis}` : b.titel} onclick={() => umschalten(b.schluessel)}>
        {#if navigation === "pillen"}<span class="ak-tastenlicht" data-farbe={l?.farbe ?? ""} class:an={!!l} class:blinkt={l?.blinkt} aria-hidden="true"></span>{/if}
        <i class="fa-solid {b.symbol}"></i><span class="ak-pille-text">{b.titel}</span>
        <span class="ak-unsichtbar">(Taste {i + 1})</span>
      </button>
    {/each}
    {#if auftraegeReiter}
      <button class="ak-pille" type="button" aria-current={seite === "auftraege" ? "page" : undefined}
              title="{auftraegeTitel}: was die App im Hintergrund erledigt{offen ? `, ${offen} offen` : ''}" onclick={() => umschalten("auftraege")}>
        {#if navigation === "pillen"}<span class="ak-tastenlicht" data-farbe={auftragsLicht?.farbe ?? ""} class:an={!!auftragsLicht} aria-hidden="true"></span>{/if}
        <i class="fa-solid fa-gears"></i><span class="ak-pille-text">{auftraegeTitel}</span>{#if (navigation === "schlicht" || navigation === "flach") && offen}<span class="ak-pille-zahl">{offen}</span>{/if}
      </button>
    {/if}
  </div></nav>{/if}

  <div class="ak-kopf-rechts">
    <!-- Störungen als Taste wie alle anderen: das Tastenlicht trägt den Zustand, ein Druck tut das Naheliegende. Nur das
         Symbol, den Wortlaut nennt der Hinweis der Taste (KINO-239, Nutzer: "alles ohne die beschriftung") -->
    {#if !verbindung.ok}
      <button class="rund ak-kopf-meldung" type="button" title="{verbindung.meldung}: erneut versuchen"
              aria-label="{verbindung.meldung}: erneut versuchen" onclick={() => pruefen()}>
        <span class="ak-tastenlicht an blinkt" data-farbe="rot" aria-hidden="true"></span>
        <i class="fa-solid fa-plug-circle-xmark" aria-hidden="true"></i></button>
    {:else if stoerung}
      <!-- gestört: gelbes Licht (KINO-227); ausgeschaltete zeigt der Kopf nicht (KINO-229). Der Druck führt dorthin, wo sie sich einstellt -->
      <button class="rund ak-kopf-meldung" type="button" title={stoerung.hinweis} aria-label="{stoerung.text}: {stoerung.hinweis}"
              onclick={() => gehe(stoerung.ziel)}>
        <span class="ak-tastenlicht an" data-farbe="gelb" aria-hidden="true"></span>
        <i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i></button>
    {/if}
    {@render rechts?.()}
    {#if mitHilfe}<button class="rund" type="button" class:aktiv={hilfe.offen} title="Hilfe" aria-label="Hilfe" aria-expanded={hilfe.offen} onclick={() => hilfe.umschalten()}>
      <i class="fa-solid fa-circle-question"></i></button>{/if}
    <Darstellung />
    {#if !zeile}<button class="rund" type="button" class:aktiv={seite === "protokoll"} title="Protokoll: was in der App geschah" aria-label="Protokoll" onclick={() => umschalten("protokoll")}>
      <i class="fa-solid fa-clock-rotate-left"></i></button>
    <button class="rund" type="button" class:aktiv={seite === "einstellungen"} title="Einstellungen: Verbindungen, Zugang, Sicherung, Verhalten" aria-label="Einstellungen" onclick={() => umschalten("einstellungen")}>
      <i class="fa-solid fa-sliders"></i></button>{/if}
    {#if !ohneAnmeldung()}
      <button class="rund" type="button" title="{konto.name}: {konto.geraet ? 'Gerät trennen' : 'Abmelden'}" aria-label={konto.geraet ? "Gerät trennen" : "Abmelden"} onclick={abmelden}>
        <i class="fa-solid {konto.geraet ? 'fa-link-slash' : 'fa-right-from-bracket'}"></i></button>
    {/if}
  </div>
</header>
