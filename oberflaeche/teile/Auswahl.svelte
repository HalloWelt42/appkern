<script lang="ts" generics="T extends string | number | null">
  // Auswahl als Knopf mit aufklappender Liste (statt nativer Auswahlfelder): zeigt immer die Beschriftung, nie den
  // Wert (ohne Wahl den Platzhalter). Schließt bei Klick daneben und mit Escape. Reicht der Platz unter dem Knopf nicht
  // für die Liste (etwa in einer Leiste am unteren Rand) und ist darüber mehr, klappt sie nach oben auf (GSP-5). Die
  // Liste steht mittig unter dem Knopf, in schmalen Fenstern (Telefon) mittig im Fenster, immer mit Abstand zum Rand und
  // nie breiter als das Fenster (RAD-92).
  // `vorsatz` nennt im Knopf vor dem Wert, was hier gewählt wird; `kurz` an einer Möglichkeit ist ihr Name im Knopf (HELF-630).
  let {
    wert = $bindable(),
    optionen,
    symbol = "",
    titel = "",
    klein = false,
    platzhalter = "",
    vorsatz = "",
    onwahl,
  }: {
    wert: T;
    optionen: { wert: T; titel: string; kurz?: string; hinweis?: string; aufgabe?: string }[];
    symbol?: string;
    titel?: string;
    klein?: boolean;
    platzhalter?: string;
    vorsatz?: string;
    onwahl?: (w: T) => void;
  } = $props();

  /** Höhe der Liste höchstens (wie max-height in auswahl.css) */
  const LISTE_MAX = 340;
  let offen = $state(false);
  let oben = $state(false);
  /** Abstand der Liste zum Fensterrand; bis zu dieser Breite gilt ein Fenster als schmal (Telefon) */
  const RAND = 8;
  const SCHMAL = 600;
  let wurzel: HTMLElement;
  const gewaehlt = $derived(optionen.find((o) => o.wert === wert));
  const anzeige = $derived(gewaehlt?.kurz ?? gewaehlt?.titel ?? "");

  function waehlen(w: T) {
    wert = w;
    offen = false;
    onwahl?.(w);
  }

  function umschalten() {
    if (!offen && wurzel) {
      const r = wurzel.getBoundingClientRect();
      const darunter = window.innerHeight - r.bottom;
      oben = darunter < LISTE_MAX && r.top > darunter;
    }
    offen = !offen;
  }

  /** Liste einpassen: mittig unter dem Knopf (schmal: mittig im Fenster), innerhalb des Fensters und nie höher als der
      Platz auf ihrer Seite des Knopfs, sonst wären in flachen Fenstern (Telefon quer) Einträge unerreichbar (UEB-5) */
  function einpassen(liste: HTMLElement) {
    const fenster = window.innerWidth;
    liste.style.maxWidth = `${fenster - 2 * RAND}px`;
    const r = wurzel.getBoundingClientRect();
    liste.style.maxHeight = `${Math.min(LISTE_MAX, (oben ? r.top : window.innerHeight - r.bottom) - RAND)}px`;
    const breite = liste.getBoundingClientRect().width;
    const gewuenscht = fenster <= SCHMAL ? (fenster - breite) / 2 : r.left + r.width / 2 - breite / 2;
    const links = Math.min(Math.max(gewuenscht, RAND), fenster - RAND - breite);
    liste.style.left = `${Math.round(links - r.left)}px`;
  }

  function draussen(e: MouseEvent) {
    if (offen && wurzel && !wurzel.contains(e.target as Node)) offen = false;
  }
</script>

<svelte:window onclick={draussen} onkeydown={(e) => e.key === "Escape" && (offen = false)} />

<span class="auswahl" bind:this={wurzel}>
  <button class="auswahl-knopf" class:klein type="button" title={titel || undefined} aria-haspopup="listbox" aria-expanded={offen}
          onclick={umschalten}>
    {#if symbol}<i class="fa-solid {symbol}"></i>{/if}{#if vorsatz}<span class="auswahl-vorsatz">{vorsatz}</span>{/if}{#if anzeige}<span class="auswahl-text">{anzeige}{#if gewaehlt?.aufgabe}<span class="auswahl-aufgabe">{` · ${gewaehlt.aufgabe}`}</span>{/if}</span>{:else if platzhalter}<span class="auswahl-text platzhalter">{platzhalter}</span>{/if}<i class="fa-solid fa-chevron-down auswahl-pfeil"></i>
  </button>
  {#if offen}
    <span class="auswahl-liste" class:oben role="listbox" use:einpassen>
      {#each optionen as o (o.wert)}
        <button type="button" role="option" aria-selected={o.wert === wert} class:aktiv={o.wert === wert} onclick={() => waehlen(o.wert)}>
          {o.titel}{#if o.aufgabe}<span class="auswahl-aufgabe">{` · ${o.aufgabe}`}</span>{/if}{#if o.hinweis}<span class="auswahl-hinweis">{o.hinweis}</span>{/if}</button>
      {/each}
    </span>
  {/if}
</span>
