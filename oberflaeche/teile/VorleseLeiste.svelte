<script lang="ts">
  // Leiste beim Vorlesen (HELF-537, wie in Klartext), schwebend unten in der Mitte: Satz zurück, Anhalten oder Weiter,
  // nächster Satz, "Satz n von m", Stimme, Tempo (tippen schaltet weiter) und Beenden. Am Telefon zwei feste Zeilen,
  // ohne die Satzzählung. Die Schale zeigt sie für jede App, solange etwas vorgelesen wird (auch angehalten).
  // Springen und Tempo nur, wenn der Weg der App es kann (Zeile `plan`); die Stimme nur, wenn die App das Feld der
  // Vorlesestimme nennt. Die Stimmenliste zeigt die eigenen zuerst, dann die eingebauten, ab einigen mit Suchfeld; die
  // Wahl ist die Einstellung und gilt auch fürs nächste Mal. Apps mit eigener Leiste unten heben sie mit
  // --vorleseleiste-unten an.
  import { tick } from "svelte";
  import { gehe } from "../lib/navigation.svelte";
  import { stimmeName, stimmenHolen, stimmeWaehlen, stimmwahl, TEMPI, vorlesbar, vorleser, type Stimmoption } from "../lib/vorlesen.svelte";

  /** Ab so vielen Stimmen steht ein Suchfeld über der Liste */
  const SUCHE_AB = 8;

  const plan = $derived(vorleser.plan);
  const nr = $derived(vorleser.nummer);
  const springbar = $derived(!!plan?.springbar);
  const mitStimme = $derived(!!vorlesbar.stimmeFeld);
  const tempoText = $derived(`${vorleser.tempo.toLocaleString("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} x`);

  let listeOffen = $state(false);
  let suche = $state("");
  let suchfeld = $state<HTMLInputElement | null>(null);
  let liste = $state<HTMLDivElement | null>(null);

  const passt = (o: Stimmoption) => !suche.trim() || o.titel.toLocaleLowerCase("de").includes(suche.trim().toLocaleLowerCase("de"));
  /** die Stimmen nach Gruppen, in der Reihenfolge des Angebots (die eigenen zuerst) */
  const gruppen = $derived.by(() => {
    const aus: { titel: string; stimmen: Stimmoption[] }[] = [];
    for (const o of (stimmwahl.optionen ?? []).filter(passt)) {
      const g = aus.find((x) => x.titel === (o.gruppe ?? "")) ?? aus[aus.push({ titel: o.gruppe ?? "", stimmen: [] }) - 1];
      g.stimmen.push(o);
    }
    return aus;
  });

  function zurueck(): void {
    // am Anfang eines Satzes zum vorigen, sonst an den Anfang dieses Satzes (wie beim Hören üblich)
    const s = vorleser.stelle();
    vorleser.springen(s && s.zeit > 2 ? nr : nr - 1);
  }

  function tempoWeiter(): void {
    const i = (TEMPI as readonly number[]).indexOf(vorleser.tempo);
    vorleser.tempoSetzen(TEMPI[(i + 1) % TEMPI.length]);
  }

  async function listeUmschalten(): Promise<void> {
    listeOffen = !listeOffen;
    if (!listeOffen) return;
    suche = "";
    void stimmenHolen();
    await tick();
    liste?.querySelector('[aria-checked="true"]')?.scrollIntoView({ block: "nearest" });
    suchfeld?.focus();
  }

  function waehlen(wert: string): void {
    listeOffen = false;
    void stimmeWaehlen(wert);
  }

  /** Enter im Suchfeld wählt die erste passende Stimme */
  function sucheTaste(e: KeyboardEvent): void {
    const erste = gruppen[0]?.stimmen[0];
    if (e.key === "Enter" && erste) {
      e.preventDefault();
      waehlen(erste.wert);
    }
  }

  function taste(e: KeyboardEvent): void {
    if (e.key === "Escape" && listeOffen) {
      e.stopPropagation();
      listeOffen = false;
    }
  }

  function einstellen(): void {
    listeOffen = false;
    gehe("einstellungen");
  }

  // den Namen der gewählten Stimme kennt die Leiste, sobald jemand vorliest
  $effect(() => {
    if (vorleser.kennung && mitStimme && stimmwahl.optionen === null) void stimmenHolen();
  });
  $effect(() => {
    if (!vorleser.kennung) listeOffen = false;
  });
</script>

{#if vorleser.kennung}
  <div class="ak-vorleseleiste" class:mit-stimme={mitStimme} role="toolbar" aria-label="Vorlesen" tabindex="-1" onkeydown={taste}>
    <button type="button" class="rund zurueck" title="Satz zurück" aria-label="Satz zurück" disabled={!springbar || nr <= 0 && !vorleser.satz} onclick={zurueck}>
      <i class="fa-solid fa-backward-step"></i></button>
    <button type="button" class="spiel" title={vorleser.pausiert ? "Weiter vorlesen" : "Anhalten"} aria-label={vorleser.pausiert ? "Weiter vorlesen" : "Anhalten"}
            onclick={() => (vorleser.pausiert ? vorleser.weiter() : vorleser.pause())}>
      <i class="fa-solid {vorleser.wartet && !vorleser.pausiert ? 'fa-spinner fa-spin' : vorleser.pausiert ? 'fa-play' : 'fa-pause'}"></i></button>
    <button type="button" class="rund vor" title="Nächster Satz" aria-label="Nächster Satz" disabled={!springbar || !plan || nr >= plan.saetze - 1}
            onclick={() => vorleser.springen(nr + 1)}>
      <i class="fa-solid fa-forward-step"></i></button>
    {#if plan}<span class="stand" aria-live="polite">Satz {(nr + 1).toLocaleString("de-DE")} von {plan.saetze.toLocaleString("de-DE")}</span>{/if}
    <span class="trenn" aria-hidden="true"></span>
    {#if mitStimme}
      <div class="stimmwahl">
        <button type="button" class="wahlknopf" class:an={listeOffen} title="Stimme: {stimmeName(stimmwahl.gewaehlt)}" aria-haspopup="menu"
                aria-expanded={listeOffen} onclick={() => void listeUmschalten()}>
          <i class="fa-solid fa-user-large leise"></i><span class="name">{stimmeName(stimmwahl.gewaehlt)}</span><i class="fa-solid fa-chevron-up winzig leise"></i></button>
        {#if listeOffen}
          <div class="stimmliste">
            {#if (stimmwahl.optionen?.length ?? 0) >= SUCHE_AB}
              <input bind:this={suchfeld} bind:value={suche} class="suche" type="search" placeholder="Stimme suchen" aria-label="Stimme suchen" onkeydown={sucheTaste} />
            {/if}
            <div class="eintraege" role="menu" aria-label="Stimme" bind:this={liste}>
              {#if stimmwahl.optionen === null}
                <div class="leer"><i class="fa-solid fa-spinner fa-spin"></i> Stimmen werden geholt ...</div>
              {:else if !gruppen.length}
                <div class="leer">{stimmwahl.fehler || "Keine Stimme passt."}</div>
              {/if}
              {#each gruppen as g (g.titel)}
                {#if g.titel}<div class="gruppe" role="presentation">{g.titel}</div>{/if}
                {#each g.stimmen as s (s.wert)}
                  {@const gewaehlt = s.wert === stimmwahl.gewaehlt}
                  <button type="button" class="eintrag" class:an={gewaehlt} role="menuitemradio" aria-checked={gewaehlt} title={s.hinweis || undefined}
                          onclick={() => waehlen(s.wert)}>
                    <i class="haken {gewaehlt ? 'fa-solid fa-check' : ''}"></i><span>{s.titel}</span></button>
                {/each}
              {/each}
            </div>
            <span class="linie" aria-hidden="true"></span>
            <button type="button" class="eintrag weitere" role="menuitem" onclick={einstellen}><i class="fa-solid fa-sliders"></i><span>Vorlesen einstellen</span></button>
          </div>
        {/if}
      </div>
    {/if}
    <button type="button" class="wahlknopf tempo" title="Tempo" aria-label="Tempo {tempoText}" disabled={!(plan?.tempo && springbar)} onclick={tempoWeiter}>{tempoText}</button>
    <span class="trenn" aria-hidden="true"></span>
    <button type="button" class="rund schluss" title="Vorlesen beenden" aria-label="Vorlesen beenden" onclick={() => vorleser.anhalten()}>
      <i class="fa-solid fa-xmark"></i></button>
  </div>
{/if}

<style>
  .ak-vorleseleiste {
    position: fixed; left: 50%; transform: translateX(-50%); z-index: 60;
    bottom: calc(var(--vorleseleiste-unten, var(--a5)) + env(safe-area-inset-bottom));
    display: flex; align-items: center; gap: var(--a1); padding: var(--a1) var(--a2); border-radius: var(--r2);
    max-width: calc(100vw - 1.25rem);
    background: var(--flaeche); color: var(--text); box-shadow: var(--schatten-schwebend);
  }
  :global([data-rahmen="app"]) .ak-vorleseleiste { bottom: calc(var(--rahmen-fuss) + var(--a2)); }
  :global([data-rahmen="app"][data-eingeklappt]) .ak-vorleseleiste { bottom: var(--a3); }
  button { border: 0; background: transparent; color: var(--text); font: inherit; cursor: pointer; }
  button:disabled { opacity: .4; cursor: default; }
  .trenn { width: 1px; height: 1.4rem; background: var(--rand); margin: 0 var(--a1); flex: none; }
  /* Größen aus der Knopfhöhe: sie wächst mit der Schrift, kein Symbol ragt heraus */
  .spiel { width: calc(var(--knopf-hoehe) + .375rem); height: calc(var(--knopf-hoehe) + .375rem); border-radius: 50%; flex: none;
           background: var(--akzent-flaeche); color: var(--auf-akzent); font-size: 1.05em; }
  .rund { width: var(--knopf-hoehe); height: var(--knopf-hoehe); border-radius: var(--r1); flex: none; }
  .wahlknopf { min-height: var(--knopf-hoehe); padding: 0 var(--a2); border-radius: var(--r1); display: inline-flex; align-items: center; gap: var(--a2); }
  .wahlknopf:hover:not(:disabled), .rund:hover:not(:disabled), .wahlknopf.an { background: var(--flaeche-2); }
  .tempo { font-family: var(--schrift-zahl); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .stand { font-size: var(--klein); color: var(--text-3); padding: 0 var(--a2); font-variant-numeric: tabular-nums; white-space: nowrap; }
  /* lange Namen brechen um, gekürzt wird nichts */
  .name { max-width: 12em; white-space: normal; overflow-wrap: break-word; text-align: left; line-height: 1.15; }
  .leise { color: var(--text-3); }
  .winzig { font-size: .7em; }
  .stimmwahl { position: relative; }
  .stimmliste {
    position: absolute; bottom: calc(100% + var(--a3)); left: 50%; transform: translateX(-30%); width: 18.75rem; max-width: calc(100vw - 1.25rem);
    padding: var(--a1); display: flex; flex-direction: column; gap: var(--a1); white-space: normal;
    background: var(--flaeche); border-radius: var(--r2); box-shadow: var(--schatten-schwebend);
  }
  /* Platz bis zum Kopf der Seite, nie höher: die Liste rollt, Suchfeld und Einstellen bleiben stehen */
  .eintraege { max-height: min(26rem, calc(100dvh - 11rem)); overflow-y: auto; overscroll-behavior: contain; }
  .suche { width: 100%; min-height: var(--knopf-hoehe); padding: 0 var(--a2); border: 0; border-radius: var(--r1); background: var(--flaeche-2); color: var(--text); font: inherit; }
  .leer { padding: var(--a2); font-size: var(--klein); color: var(--text-3); }
  .gruppe { font-size: var(--klein); font-weight: 600; color: var(--text-3); padding: var(--a2) var(--a2) var(--a1); }
  .eintrag { display: flex; width: 100%; align-items: center; gap: var(--a2); min-height: var(--knopf-hoehe); padding: 0 var(--a2); border-radius: var(--r1); text-align: left; }
  .eintrag:hover { background: var(--flaeche-2); }
  .eintrag.an { background: var(--flaeche-2); font-weight: 600; }
  .haken { width: .9rem; flex: none; }
  .linie { height: 1px; background: var(--rand); }
  .weitere { font-size: var(--klein); font-weight: 600; color: var(--text-3); }
  .weitere:hover { color: var(--text); }
  @media (max-width: 37.5rem) {
    /* Am Telefon zwei feste Zeilen: oben Zurück, Abspielen, Weiter, Beenden; unten Stimme und Tempo */
    .ak-vorleseleiste {
      left: var(--a2); right: var(--a2); transform: none; max-width: none;
      display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: var(--a1); align-items: center; justify-items: center;
      grid-template-areas: "zurueck zurueck zurueck spiel spiel spiel vor vor vor schluss schluss schluss"
                           "tempo tempo tempo tempo tempo tempo tempo tempo tempo tempo tempo tempo";
    }
    .ak-vorleseleiste.mit-stimme { grid-template-areas: "zurueck zurueck zurueck spiel spiel spiel vor vor vor schluss schluss schluss"
                                                        "stimme stimme stimme stimme stimme stimme stimme tempo tempo tempo tempo tempo"; }
    .zurueck { grid-area: zurueck; } .spiel { grid-area: spiel; } .vor { grid-area: vor; } .schluss { grid-area: schluss; }
    .stimmwahl { grid-area: stimme; justify-self: stretch; } .stimmwahl .wahlknopf { width: 100%; justify-content: center; }
    .tempo { grid-area: tempo; }
    .stand, .trenn { display: none; }
    .stimmliste { left: 0; transform: none; }
  }
</style>
