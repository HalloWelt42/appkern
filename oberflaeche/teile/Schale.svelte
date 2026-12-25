<script lang="ts">
  // Wurzel jeder App-Oberfläche: Einrichtung, Anmeldung, dann Rechner- oder Telefonansicht.
  // Entwurf (freigegeben 17.10.2026): oberflaeche/mockups/schale.html und schale-mobil.html.
  import { onMount, untrack } from "svelte";
  import { einzelton, nurEinTon } from "../lib/wiedergabe.svelte";
  import { anzeigeStarten, type AnzeigeVorgabe } from "../lib/anzeige.svelte";
  import type { Snippet } from "svelte";
  import { fassungVerfolgen } from "../lib/fassung.svelte";
  import { geraet, geraetStarten } from "../lib/geraet.svelte";
  import { navigation, navigationStarten } from "../lib/navigation.svelte";
  import { sitzung, starten } from "../lib/sitzung.svelte";
  import type { Anfrage, Bereich, EinstellungsReiter } from "../lib/typen";
  import Anmeldung from "./Anmeldung.svelte";
  import AppWeg from "./AppWeg.svelte";
  import Einrichtung from "./Einrichtung.svelte";
  import Hilfe from "./Hilfe.svelte";
  import KopfRechner from "./KopfRechner.svelte";
  import Rechner from "./Rechner.svelte";
  import MobilSchale from "./mobil/MobilSchale.svelte";
  import VorleseLeiste from "./VorleseLeiste.svelte";

  // `fassung`: mit welcher Fassung die Oberfläche gebaut wurde (aus version.json der App); weicht die des Servers ab,
  // lädt die Seite von selbst neu. `ruhig`: ob die App gerade neu laden darf (etwa nicht während einer Aufnahme).
  // `oeffnen`: wohin eine Anfrage zum Öffnen aus der Kellerwolke führt (Weg /anfrage/<id>), etwa die Ansicht der Datei.
  // `einstellungen`: eigene Reiter der App in den Einstellungen (neben den erzeugten Gruppen).
  // `ansicht`: das Thema, bis der Mensch in diesem Browser wählt. `kopf`, `kopfMitte`, `navigation`, `fuss`: eigene
  // Teile der App in Kopf (rechts und Mitte, etwa eine Suche), Seitenleiste (unter den Bereichen) und Fußleiste am Rechner.
  // `auftraegeReiter`: Aufträge als eigener Reiter unten am Telefon und als Taste im Kopf (Form "kopf"; Vorgabe); sonst
  // stehen sie am Telefon unter Mehr, im Kopf fehlt die Taste (KINO-125), die Zahl
  // laufender Aufträge oben rechts bleibt (für Apps, deren Reiter wichtigeres tragen, WIKI-74).
  // `form`: "leiste" (Vorgabe: Seitenleiste links) oder "kopf" (KINO-2, nach dem Vorbild der Radio-App: Schriftzug in
  // Prägung, Pillen-Navigation im Kopf, `fuss` als Leiste über die ganze Breite, Schriftstufen über `ansicht.schrift`);
  // dazu `schriftzug` (sonst der Name in Großbuchstaben), `unterzeile`, `praegung` und `auftraegeTitel` (etwa Vorgänge).
  // `praegung` "schlicht": fette Schrift in der Textfarbe statt Silber oder Gold, für helle Flächen; `zeichen`: bis zu
  // vier Farben (Marken der App) als kleines Zeichen vor dem Schriftzug (HELF-514); `marke`: Adresse eines Bildes, das
  // statt der Farben vor dem Schriftzug steht (HELF-516).
  // `kopfNavigation`: "pillen" (Schiene mit Tastenlicht, ragt in den Inhalt) oder "schlicht" (eine Reihe im Kopf, spart
  // Raum; KINO-29). "flach" (UEB-2): so niedrig wie die Tasten, die Bereiche gleich hinter dem Schriftzug, in normaler
  // Schreibweise.
  // `kopfNavigation` "zeile" (HELF-537): Bereiche in einer zweiten Kopfzeile, `kopfMitte` oben mittig, Fußleiste des
  // Hauses unten; `einklappen`: der Kopf der Form "kopf" weicht beim Rollen nach unten und kommt beim Hochrollen wieder.
  // `telefonEinklappen`: am Telefon weichen Kopf und Reiter so auf den genannten Seiten (Schlüssel der Bereiche).
  // `telefonQuer`: am quer gehaltenen Telefon stehen die Reiter links statt unten (UEB-5), auf allen Seiten; auf den
  // genannten (Schlüssel der Bereiche) entfällt dann auch der Kopf, Fassung und Störung stehen unter den Reitern.
  // Der Eintrag "seite/*" nimmt auch ihren Unterseiten den Kopf; sie bieten dann selbst den Weg zurück (HELF-630).
  // `hilfe`: Taste Hilfe im Kopf und Eintrag unter Mehr, das Fenster bringt die Schale mit; die Themen meldet die App mit
  // `hilfeThemen` an (HELF-630).
  // `telefonDicht`: am Telefon niedriger Kopf und niedrige Reiter nur mit Symbolen, für Seiten, die Zeilen brauchen (UEB-5).
  // `reiterNamen`: false zeigt die Reiter unten am Telefon nur mit Symbolen (HELF-313); Vorgabe mit Namen.
  // `telefon`: eigene Telefonform der App (eigener Kopf, ohne Reiterleiste; HELF-514). Sie gilt für die Seiten der App;
  // die Seiten des Hauses (Mehr, Einstellungen, Protokoll, Aufträge, Anfrage) zeigt weiter die gemeinsame Telefonform,
  // deren Reiter zurück in die App führen. Aus der eigenen Form führt gehe("mehr") dorthin. Sie trägt die Marken des
  // Rahmens (data-rahmen app, kopf, inhalt aus stil/rahmen.css: fest stehende Seite, Kopf unter der Statusleiste) und
  // erklärt eine eigene Kopfhöhe mit --rahmen-kopf an ihrer Wurzel; die Ansichtsprüfung (--rahmen) misst sie daran.
  let { bereiche = [], fassung, ruhig, oeffnen, einstellungen = [], ansicht = {}, kopf, kopfMitte, navigation: navZusatz, fuss,
        auftraegeReiter = true, reiterNamen = true, telefon, form = "leiste", schriftzug, unterzeile, praegung, zeichen, marke, auftraegeTitel, kopfNavigation = "pillen", einklappen = false, telefonEinklappen = [], telefonQuer = [], telefonDicht = false, hilfe = false }: {
    bereiche?: Bereich[]; fassung: string; ruhig?: () => boolean; oeffnen?: (a: Anfrage) => Promise<string> | string;
    einstellungen?: EinstellungsReiter[]; ansicht?: AnzeigeVorgabe; kopf?: Snippet; kopfMitte?: Snippet; navigation?: Snippet;
    fuss?: Snippet; auftraegeReiter?: boolean; reiterNamen?: boolean; telefon?: Snippet; form?: "leiste" | "kopf"; schriftzug?: string; unterzeile?: string;
    praegung?: "silber" | "gold" | "schlicht"; zeichen?: string[]; marke?: string; auftraegeTitel?: string; kopfNavigation?: "pillen" | "schlicht" | "zeile" | "flach"; einklappen?: boolean; telefonEinklappen?: string[]; telefonQuer?: string[]; telefonDicht?: boolean; hilfe?: boolean } = $props();

  const HAUSSEITEN = new Set(["mehr", "einstellungen", "protokoll", "auftraege", "anfrage"]);
  const eigeneTelefonform = $derived(!!telefon && !HAUSSEITEN.has(navigation.seite));

  anzeigeStarten(untrack(() => ansicht));     // nur die Vorgabe beim Start; danach gilt die Wahl im Browser
  // Flächenfarbe des Symbols aus der App-Angabe (Kopf, Anmeldung)
  $effect(() => {
    const farbe = sitzung.app?.farbe;
    if (farbe) {
      document.documentElement.style.setProperty("--app-farbe", farbe);
      document.documentElement.style.setProperty("--app-farbe-tief", `color-mix(in srgb, ${farbe} 72%, #000)`);
      document.documentElement.style.setProperty("--symbol-flaeche", `linear-gradient(135deg, ${farbe}, color-mix(in srgb, ${farbe} 72%, #000))`);
    }
  });
  geraetStarten(untrack(() => telefonQuer.length > 0));
  // Ein Seitenwechsel beendet kurze Wiedergaben (Abschnitt, Probe); der große Spieler hält von selbst an
  $effect(() => {
    void navigation.teile.join("/");
    void navigation.seite;
    einzelton.anhalten();
  });
  onMount(() => {
    const fassungStoppen = fassungVerfolgen(fassung, ruhig);
    starten();
    const navigationStoppen = navigationStarten();
    const tonStoppen = nurEinTon();
    return () => {
      fassungStoppen();
      navigationStoppen();
      tonStoppen();
    };
  });
</script>

{#if !sitzung.geladen}
  <div class="laden">Lädt ...</div>
{:else if !sitzung.app}
  <AppWeg ganz nochmal={starten} />
{:else if sitzung.app.einrichtung_noetig}
  <Einrichtung />
{:else if !sitzung.angemeldet}
  <Anmeldung />
{:else if geraet.mobil && eigeneTelefonform}
  {@render telefon?.()}
{:else if geraet.mobil}
  <MobilSchale bereiche={bereiche.filter((b) => b.geraete !== "rechner")} {oeffnen} {einstellungen} {auftraegeReiter} {reiterNamen} einklappen={telefonEinklappen} quer={telefonQuer} dicht={telefonDicht} {hilfe} />
{:else if form === "kopf"}
  <KopfRechner bereiche={bereiche.filter((b) => b.geraete !== "telefon")} {oeffnen} {einstellungen} {kopf} {fuss} {schriftzug} {unterzeile} {praegung} {zeichen} {marke} {auftraegeTitel} {kopfNavigation} {auftraegeReiter} {kopfMitte} {einklappen} {hilfe} />
{:else}
  <Rechner bereiche={bereiche.filter((b) => b.geraete !== "telefon")} {oeffnen} {einstellungen} {kopf} {kopfMitte} navigation={navZusatz} {fuss} />
{/if}
{#if sitzung.angemeldet}<VorleseLeiste />{#if hilfe}<Hilfe />{/if}{/if}
