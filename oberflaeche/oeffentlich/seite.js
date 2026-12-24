// Ausstattung jeder öffentlichen Seite (HELF-571): Fußzeile, Teilen, Installation als App. Ohne Rahmenwerk, damit
// dieselbe Datei in Svelte, Astro und reinem HTML läuft. bauen.mjs legt sie in die gebaute Seite und lädt sie dort;
// Projekt, Name und Hintergrunddienst stehen als Angaben an ihrer Adresse.
//
//   <seiten-fuss></seiten-fuss>       GitHub, Sammelseite, Sterne, Kaffeekasse und, wo es geht, Installieren
//   <seiten-teilen></seiten-teilen>   Symboltaste: teilt die Startseite, sonst liegt der Link in der Zwischenablage
//
// Beide nehmen Schrift und Farbe der Umgebung an. Einstellbar: --seite-taste (Kantenlänge der Tasten) und
// ::part(taste) für das Aussehen der Teilen-Taste.

const HIER = new URL(import.meta.url);
/** Startseite des Projekts; auf GitHub Pages zugleich die Adresse zum Weitergeben */
const SEITE = new URL("../", HIER);
const PROJEKT = HIER.searchParams.get("projekt") ?? "";
const NAME = HIER.searchParams.get("name") ?? PROJEKT;
const MIT_DIENST = HIER.searchParams.has("dienst");

const PROFIL = "https://github.com/HalloWelt42";
/** Alle Projekte an einem Ort */
const SAMMELSEITE = "https://hallowelt42.github.io/";
const SPENDE = "https://ko-fi.com/HalloWelt42";

const TEXTE = {
  de: {
    sammelseite: SAMMELSEITE, alle: "Alle Projekte von HalloWelt42", sterne: "Sterne auf GitHub", teilen: `${NAME} teilen`, kopiert: "Link kopiert", installieren: "Installieren",
    vonHand: 'Tippe im Browser auf Teilen und dann auf "Zum Home-Bildschirm".',
  },
  en: {
    sammelseite: `${SAMMELSEITE}en/`, alle: "All projects by HalloWelt42", sterne: "Stars on GitHub", teilen: `Share ${NAME}`, kopiert: "Link copied", installieren: "Install",
    vonHand: 'Tap Share in your browser, then "Add to Home Screen".',
  },
};
/** @param {keyof typeof TEXTE.de} schluessel */
const text = (schluessel) => TEXTE[/^de\b/i.test(document.documentElement.lang) ? "de" : "en"][schluessel];

/** Zeichen aus Font Awesome Free (CC BY 4.0): Sichtfeld und Pfad. @type {Record<string, [string, string]>} */
const ZEICHEN = {
  github: ["0 0 496 512", "M165.9 397.4c0 2-2.3 3.6-5.2 3.6-3.3.3-5.6-1.3-5.6-3.6 0-2 2.3-3.6 5.2-3.6 3-.3 5.6 1.3 5.6 3.6zm-31.1-4.5c-.7 2 1.3 4.3 4.3 4.9 2.6 1 5.6 0 6.2-2s-1.3-4.3-4.3-5.2c-2.6-.7-5.5.3-6.2 2.3zm44.2-1.7c-2.9.7-4.9 2.6-4.6 4.9.3 2 2.9 3.3 5.9 2.6 2.9-.7 4.9-2.6 4.6-4.6-.3-1.9-3-3.2-5.9-2.9zM244.8 8C106.1 8 0 113.3 0 252c0 110.9 69.8 205.8 169.5 239.2 12.8 2.3 17.3-5.6 17.3-12.1 0-6.2-.3-40.4-.3-61.4 0 0-70 15-84.7-29.8 0 0-11.4-29.1-27.8-36.6 0 0-22.9-15.7 1.6-15.4 0 0 24.9 2 38.6 25.8 21.9 38.6 58.6 27.5 72.9 20.9 2.3-16 8.8-27.1 16-33.7-55.9-6.2-112.3-14.3-112.3-110.5 0-27.5 7.6-41.3 23.6-58.9-2.6-6.5-11.1-33.3 2.6-67.9 20.9-6.5 69 27 69 27 20-5.6 41.5-8.5 62.8-8.5s42.8 2.9 62.8 8.5c0 0 48.1-33.6 69-27 13.7 34.7 5.2 61.4 2.6 67.9 16 17.7 25.8 31.5 25.8 58.9 0 96.5-58.9 104.2-114.8 110.5 9.2 7.9 17 22.9 17 46.4 0 33.7-.3 75.4-.3 83.6 0 6.5 4.6 14.4 17.3 12.1C428.2 457.8 496 362.9 496 252 496 113.3 383.5 8 244.8 8zM97.2 352.9c-1.3 1-1 3.3.7 5.2 1.6 1.6 3.9 2.3 5.2 1 1.3-1 1-3.3-.7-5.2-1.6-1.6-3.9-2.3-5.2-1zm-10.8-8.1c-.7 1.3.3 2.9 2.3 3.9 1.6 1 3.6.7 4.3-.7.7-1.3-.3-2.9-2.3-3.9-2-.6-3.6-.3-4.3.7zm32.4 35.6c-1.6 1.3-1 4.3 1.3 6.2 2.3 2.3 5.2 2.6 6.5 1 1.3-1.3.7-4.3-1.3-6.2-2.2-2.3-5.2-2.6-6.5-1zm-11.4-14.7c-1.6 1-1.6 3.6 0 5.9 1.6 2.3 4.3 3.3 5.6 2.3 1.6-1.3 1.6-3.9 0-6.2-1.4-2.3-4-3.3-5.6-2z"],
  stern: ["0 0 576 512", "M316.9 18C311.6 7 300.4 0 288.1 0s-23.4 7-28.8 18L195 150.3 51.4 171.5c-12 1.8-22 10.2-25.7 21.7s-.7 24.2 7.9 32.7L137.8 329 113.2 474.7c-2 12 3 24.2 12.9 31.3s23 8 33.8 2.3l128.3-68.5 128.3 68.5c10.8 5.7 23.9 4.9 33.8-2.3s14.9-19.3 12.9-31.3L438.5 329 542.7 225.9c8.6-8.5 11.7-21.2 7.9-32.7s-13.7-19.9-25.7-21.7L381.2 150.3 316.9 18z"],
  teilen: ["0 0 448 512", "M352 224c53 0 96-43 96-96s-43-96-96-96s-96 43-96 96c0 4 .2 8 .7 11.9l-94.1 47C145.4 170.2 121.9 160 96 160c-53 0-96 43-96 96s43 96 96 96c25.9 0 49.4-10.2 66.6-26.9l94.1 47c-.5 3.9-.7 7.8-.7 11.9c0 53 43 96 96 96s96-43 96-96s-43-96-96-96c-25.9 0-49.4 10.2-66.6 26.9l-94.1-47c.5-3.9 .7-7.8 .7-11.9s-.2-8-.7-11.9l94.1-47C302.6 213.8 326.1 224 352 224z"],
  haken: ["0 0 448 512", "M438.6 105.4c12.5 12.5 12.5 32.8 0 45.3l-256 256c-12.5 12.5-32.8 12.5-45.3 0l-128-128c-12.5-12.5-12.5-32.8 0-45.3s32.8-12.5 45.3 0L160 338.7 393.4 105.4c12.5-12.5 32.8-12.5 45.3 0z"],
  laden: ["0 0 512 512", "M288 32c0-17.7-14.3-32-32-32s-32 14.3-32 32l0 242.7-73.4-73.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l128 128c12.5 12.5 32.8 12.5 45.3 0l128-128c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L288 274.7 288 32zM64 352c-35.3 0-64 28.7-64 64l0 32c0 35.3 28.7 64 64 64l384 0c35.3 0 64-28.7 64-64l0-32c0-35.3-28.7-64-64-64l-101.5 0-45.3 45.3c-25 25-65.5 25-90.5 0L165.5 352 64 352zm368 56a24 24 0 1 1 0 48 24 24 0 1 1 0-48z"],
};
/** @param {string} name */
const zeichen = (name) => `<svg viewBox="${ZEICHEN[name][0]}" aria-hidden="true"><path fill="currentColor" d="${ZEICHEN[name][1]}"/></svg>`;

// Kaffeetasse mit zwei Augen. Die Augen sind Löcher und passen auf jeden Grund; der Henkel stößt an, statt zu
// überlappen, sonst wäre er im halb durchsichtigen Ton dort heller.
const TASSE = `<svg class="tasse" viewBox="0 0 24 24" aria-hidden="true">
  <path fill="currentColor" fill-rule="evenodd" d="M2.5 8.2c0-.7.5-1.2 1.2-1.2h13.6c.7 0 1.2.5 1.2 1.2v6.6a6.2 6.2 0 0 1-6.2 6.2H8.7a6.2 6.2 0 0 1-6.2-6.2zM4.3 13a2.6 2.6 0 1 0 5.2 0a2.6 2.6 0 1 0 -5.2 0zM11.5 13a2.6 2.6 0 1 0 5.2 0a2.6 2.6 0 1 0 -5.2 0zM6.8 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0zM14 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0zM5.5 14.3a.5 .5 0 1 0 1 0a.5 .5 0 1 0 -1 0zM12.7 14.3a.5 .5 0 1 0 1 0a.5 .5 0 1 0 -1 0z"/>
  <path d="M18.5 9.6h.7a3.1 3.1 0 0 1 0 6.2h-.8" fill="none" stroke="currentColor" stroke-width="1.9"/>
  <path d="M8 4.7c-.9-1 .9-1.7 0-2.9M12.9 4.7c-.9-1 .9-1.7 0-2.9" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
</svg>`;

const TASTEN = `
  a, button { min-width: var(--seite-taste, 2.75rem); min-height: var(--seite-taste, 2.75rem); box-sizing: border-box; padding: 0 .5rem;
    display: inline-flex; align-items: center; justify-content: center; gap: .4375rem; border: 0; border-radius: .25rem; background: none;
    color: inherit; font: inherit; line-height: 1; text-decoration: none; white-space: nowrap; cursor: pointer; }
  a:focus-visible, button:focus-visible { outline: none; background: color-mix(in srgb, currentColor 16%, transparent); }
  svg { height: 1em; width: auto; flex: none; }
  [hidden] { display: none; }`;

const FUSS_STIL = `
  :host { display: flex; justify-content: center; position: relative; font-size: .8125rem; }
  nav { display: flex; flex-wrap: wrap; justify-content: center; column-gap: .375rem; }
  ${TASTEN}
  a, button { opacity: .62; pointer-events: auto; }
  a:hover, button:hover, a:focus-visible, button:focus-visible { opacity: 1; }
  /* Zeichen und Name gehören zusammen und stehen dicht beieinander */
  .name { margin-left: -.375rem; padding-left: 0; }
  /* Dampf oben, Tasse unten: ein Hauch höher, damit der Tassenkörper mit den Nachbarn fluchtet */
  .tasse { height: 1.36em; margin-top: -.29em; }
  p { position: absolute; bottom: 100%; left: 50%; transform: translateX(-50%); width: min(17rem, 90vw); box-sizing: border-box; margin: 0;
    padding: .75rem .875rem; border-radius: .25rem; background: #1b1f26; color: #fff; line-height: 1.45; text-align: center; z-index: 1; }`;

const TEILEN_STIL = `
  :host { display: inline-flex; }
  ${TASTEN}
  button { padding: 0; }`;

/** Chromium meldet sich mit einer Frage, sobald sich die Seite installieren lässt; jede gilt nur einmal. */
const installation = new (class extends EventTarget {
  /** @type {(Event & { prompt(): Promise<unknown> }) | null} */
  #frage = null;
  /** iPhone und iPad bieten nichts an, dort geht es nur von Hand über das Teilen-Menü. */
  #vonHand = /** @type {{ standalone?: boolean }} */ (navigator).standalone === false && matchMedia("(pointer: coarse)").matches;

  constructor() {
    super();
    addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      this.#setze(/** @type {any} */ (e));
    });
    addEventListener("appinstalled", () => this.#setze(null));
  }
  /** @param {any} frage */
  #setze(frage) {
    this.#frage = frage;
    this.dispatchEvent(new Event("wechsel"));
  }
  get moeglich() {
    return MIT_DIENST && (this.#frage !== null || this.#vonHand);
  }
  /** Fragt den Browser; false heißt: Es geht nur von Hand. */
  async starten() {
    const frage = this.#frage;
    if (!frage) return false;
    this.#setze(null);
    await frage.prompt();
    return true;
  }
})();

/** Die Zahl schreibt der Ablauf für GitHub Pages in die Datei, die Seite selbst fragt nirgends an. */
async function sterne() {
  try {
    const antwort = await fetch(new URL("daten/sterne.json", SEITE));
    const { sterne: zahl } = antwort.ok ? await antwort.json() : {};
    return typeof zahl === "number" ? String(zahl) : "";
  } catch {
    return "";                         // ohne Datei fehlt nur die Zahl
  }
}

/** Das Zeichen führt zum Profil, der Name zur Sammelseite. Auf ihr selbst gehört beides zum Profil. */
const absender = () => SEITE.href === SAMMELSEITE
  ? `<a href="${PROFIL}" target="_blank" rel="noopener">${zeichen("github")}HalloWelt42</a>`
  : `<a href="${PROFIL}" target="_blank" rel="noopener" title="GitHub" aria-label="GitHub">${zeichen("github")}</a>
      <a class="name" href="${text("sammelseite")}" target="_blank" rel="noopener" title="${text("alle")}">HalloWelt42</a>`;

class SeitenFuss extends HTMLElement {
  #ende = new AbortController();

  connectedCallback() {
    this.#ende = new AbortController();
    const wurzel = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    wurzel.innerHTML = `<style>${FUSS_STIL}</style><nav>
      ${absender()}
      <a href="${PROFIL}/${PROJEKT}" target="_blank" rel="noopener" title="${text("sterne")}" aria-label="${text("sterne")}">${zeichen("stern")}<span></span></a>
      <a href="${SPENDE}" target="_blank" rel="noopener" title="Ko-fi" aria-label="Ko-fi">${TASSE}</a>
      <button type="button" hidden>${zeichen("laden")}${text("installieren")}</button></nav>
      <p role="status" hidden>${text("vonHand")}</p>`;
    const zahl = /** @type {HTMLElement} */ (wurzel.querySelector("span"));
    const taste = /** @type {HTMLElement} */ (wurzel.querySelector("button"));
    const hinweis = /** @type {HTMLElement} */ (wurzel.querySelector("p"));
    void sterne().then((n) => (zahl.textContent = n));

    const bis = { signal: this.#ende.signal };
    const zeigen = () => (taste.hidden = !installation.moeglich);
    zeigen();
    installation.addEventListener("wechsel", zeigen, bis);
    taste.addEventListener("click", async () => {
      const offen = !hinweis.hidden;
      if (!(await installation.starten())) hinweis.hidden = offen;
    }, bis);
    document.addEventListener("pointerdown", (e) => { if (!e.composedPath().includes(taste)) hinweis.hidden = true; }, bis);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") hinweis.hidden = true; }, bis);
  }

  disconnectedCallback() {
    this.#ende.abort();
  }
}

const KOPIERT_MS = 2500;

/** @returns {Promise<boolean>} ob der Link in der Zwischenablage liegt */
async function teilen() {
  if (typeof navigator.share === "function") {
    try {
      await navigator.share({ title: NAME, url: SEITE.href });
      return false;
    } catch (f) {
      if (/** @type {Error} */ (f).name === "AbortError") return false;
    }
  }
  try {
    await navigator.clipboard.writeText(SEITE.href);
    return true;
  } catch {
    return false;
  }
}

class SeitenTeilen extends HTMLElement {
  connectedCallback() {
    const wurzel = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    wurzel.innerHTML = `<style>${TEILEN_STIL}</style><button type="button" part="taste"></button>`;
    const taste = /** @type {HTMLButtonElement} */ (wurzel.querySelector("button"));
    /** @param {boolean} kopiert */
    const zeigen = (kopiert) => {
      taste.innerHTML = zeichen(kopiert ? "haken" : "teilen");
      taste.title = text(kopiert ? "kopiert" : "teilen");
      taste.setAttribute("aria-label", taste.title);
    };
    zeigen(false);
    taste.addEventListener("click", async () => {
      if (!(await teilen())) return;
      zeigen(true);
      setTimeout(() => zeigen(false), KOPIERT_MS);
    });
  }
}

customElements.define("seiten-fuss", SeitenFuss);
customElements.define("seiten-teilen", SeitenTeilen);

if (MIT_DIENST && "serviceWorker" in navigator) {
  // ohne Hintergrunddienst läuft die Seite wie bisher, nur nicht ohne Netz
  void navigator.serviceWorker.register(new URL("dienst.js", SEITE)).catch(() => {});
}
