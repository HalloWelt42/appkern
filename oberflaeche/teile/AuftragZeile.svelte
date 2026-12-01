<script lang="ts">
  // Ein Auftrag in der Liste: Titel, Zeit, Schritte, Fortschritt, Fehler, Abbrechen oder Wiederholen, und woher er
  // kommt (Verweis dorthin, etwa zum Artikel). Hat ein anderer offener Auftrag die Arbeit übernommen (gleicher
  // Gegenstand, WIKI-73), steht statt Wiederholen der Sprung dorthin: Wiederholen hieße sonst doppelt arbeiten.
  import { abbrechen, auftraege, quittieren, wiederholen } from "../lib/auftraege.svelte";
  import { seit, wann } from "../lib/format";
  import { leisteOeffnen } from "../lib/leiste.svelte";
  import { adresse, gehe } from "../lib/navigation.svelte";
  import type { Auftrag } from "../lib/typen";
  import Schritte from "./Schritte.svelte";

  let { auftrag: a }: { auftrag: Auftrag } = $props();
  const ZUSTAND: Record<string, string> = {
    wartet: "wartet", laeuft: "läuft", fertig: "fertig", fehler: "Fehler", abgebrochen: "abgebrochen", unterbrochen: "unterbrochen",
  };
  const zeit = $derived(
    a.zustand === "laeuft" ? seit(a.begonnen_am) : a.zustand === "wartet" ? `eingereiht ${wann(a.erstellt_am)}` : wann(a.beendet_am),
  );
  let fehler = $state("");

  async function tun(e: Event, arbeit: () => Promise<void>) {
    e.stopPropagation();
    fehler = "";
    try {
      await arbeit();
    } catch (f) {
      fehler = (f as Error).message;
    }
  }

  // Wählen zeigt den Auftrag in der Leiste; ist sie eine Tafel (schmale Fenster), fährt sie auf.
  function waehlen() {
    auftraege.gewaehlt = a.id;
    leisteOeffnen();
  }
</script>

<div class="auftrag" class:gewaehlt={auftraege.gewaehlt === a.id} class:quittiert={a.quittiert} role="button" tabindex="0"
     onclick={() => waehlen()} onkeydown={(e) => e.key === "Enter" && waehlen()}>
  <span class="art"><i class="fa-solid fa-gears"></i></span>
  <div style="min-width:0">
    <div class="titel"><span class="name">{a.titel}</span><span class="wann">{zeit}</span></div>
    <Schritte auftrag={a} />
    {#if a.zustand === "laeuft"}
      <div class="balken"><span style="width:{Math.round((a.fortschritt ?? 0) * 100)}%"></span></div>
      <div class="unterzeile">
        <span>{a.schritt}</span>{#if a.fortschritt != null}<span class="rechts">{Math.round(a.fortschritt * 100)} %</span>{/if}
      </div>
    {:else if a.zustand === "wartet"}
      <div class="unterzeile"><span>{a.zurueckgestellt ? `zurückgestellt: ${a.zurueckgestellt}` : a.schritt || "wartet auf einen freien Platz"}</span></div>
    {/if}
    {#if a.von || a.herkunft}
      <div class="unterzeile">
        {#if a.von}<span>angestoßen von {a.von}</span>{/if}
        {#if a.herkunft}
          {@const h = a.herkunft}
          <a class="herkunft" href={adresse(h.ziel)} onclick={(e) => { e.preventDefault(); e.stopPropagation(); gehe(h.ziel); }}
             onkeydown={(e) => e.stopPropagation()}><i class="fa-solid fa-arrow-right"></i>{h.titel}</a>
        {/if}
      </div>
    {/if}
    {#if a.fehler && a.zustand !== "fertig"}<div class="fehlertext">{a.fehler}</div>{/if}
    {#if fehler}<div class="fehlerzeile">{fehler}</div>{/if}
  </div>
  <div class="aktionen">
    <span class="zustand {a.zustand}">{a.zurueckgestellt ? "zurückgestellt" : ZUSTAND[a.zustand]}</span>
    {#if a.zustand === "laeuft" || a.zustand === "wartet"}
      <button class="knopf still" title={a.zustand === "laeuft" ? "Abbrechen (am nächsten Haltepunkt)" : "Abbrechen"}
              disabled={a.abbruch_gewuenscht} onclick={(e) => tun(e, () => abbrechen(a.id))}>
        <i class="fa-solid {a.zustand === 'laeuft' ? 'fa-stop' : 'fa-xmark'}"></i>
      </button>
    {:else if a.uebernommen_von}
      <button class="knopf still" title="Ein anderer Auftrag arbeitet schon daran; Wiederholen ist nicht nötig"
              onclick={(e) => { e.stopPropagation(); auftraege.gewaehlt = a.uebernommen_von ?? null; leisteOeffnen(); }}>
        <i class="fa-solid fa-arrow-right"></i> Übernommen</button>
    {:else if a.zustand !== "fertig" && a.wiederholbar !== false}
      <button class="knopf" title={a.fortsetzbar ? "Setzt am Zwischenstand an; Erledigtes bleibt" : "Beginnt von vorn"}
              onclick={(e) => tun(e, () => wiederholen(a.id))}><i class="fa-solid fa-rotate-right"></i> {a.fortsetzbar ? "Fortsetzen" : "Wiederholen"}</button>
      {#if a.neu_beginnbar}
        <button class="knopf" title="Beginnt von vorn; Reste des letzten Versuchs gehen vorher weg"
                onclick={(e) => tun(e, () => wiederholen(a.id, true))}><i class="fa-solid fa-arrows-rotate"></i> Neu laden</button>
      {/if}
    {/if}
    {#if !a.quittiert && (a.zustand === "fehler" || a.zustand === "abgebrochen" || a.zustand === "unterbrochen")}
      <button class="knopf still" title="Erledigt: bleibt in der Liste, zählt nicht mehr als Fehler"
              onclick={(e) => tun(e, async () => void (await quittieren(a.id)))}><i class="fa-solid fa-check"></i> Erledigt</button>
    {/if}
  </div>
</div>
