// Wo man in der App ist, als echter Pfad in der Adresse (/transkripte/<kennung>), damit Links, Lesezeichen und
// Zurück und Vor im Browser funktionieren. Der erste Teil wählt den Bereich (`seite`), die übrigen (`teile`) lesen die
// Seiten selbst; ein Zusatz (`?karte=haus-12`) bleibt erhalten und steht in `suche`. Das Backend liefert für jeden Pfad außerhalb von /api die Oberfläche aus. Alte Anker (#/seite)
// werden beim Start in Pfade umgeschrieben.
import type { Snippet } from "svelte";
import { vielleichtNeuLaden } from "./fassung.svelte";
import { leisteSchliessen } from "./leiste.svelte";

// `titel`: setzt eine Seite, die einen Teil zeigt (etwa ein Transkript), für den Kopf am Telefon; `kennzeichen` daneben
// sagt, woher das Gezeigte kommt (etwa "Kellerwolke"); `aktionen`: Knöpfe der Seite in derselben Zeile des Kopfs am
// Telefon (der Titel wird dann kleiner und kürzt sich). Jeder Ortswechsel leert alles wieder.
export const navigation = $state<{ seite: string; teile: string[]; suche: string; titel: string;
  kennzeichen: { symbol: string; text: string } | null; aktionen: Snippet | null }>({ seite: "", teile: [], suche: "", titel: "",
  kennzeichen: null, aktionen: null });

function zerlegen(pfad: string): string[] {
  return pfad
    .split("/")
    .filter(Boolean)
    .map((t) => {
      try {
        return decodeURIComponent(t);
      } catch {
        return t;
      }
    });
}

// je Seite, woher man zuletzt kam (KINO-78): ein zweiter Klick auf die Taste einer Seite führt dorthin zurück
const vorher: Record<string, string> = {};
let letzte = "";

function lesen(): void {
  const [seite = "", ...teile] = zerlegen(location.pathname);
  if (seite !== navigation.seite && letzte) vorher[seite] = letzte;
  letzte = location.pathname.slice(1) + location.search;
  if (seite !== navigation.seite || teile.join("/") !== navigation.teile.join("/")) {
    navigation.titel = "";
    navigation.kennzeichen = null;
    navigation.aktionen = null;
    leisteSchliessen();
  }
  navigation.seite = seite;
  navigation.teile = teile;
  navigation.suche = location.search;
}

// Adresse zu einem Ziel ("transkripte/<kennung>", auch mit Zusatz "board/haus?karte=haus-12")
export function adresse(ziel: string): string {
  const stelle = ziel.indexOf("?");
  const pfad = stelle < 0 ? ziel : ziel.slice(0, stelle);
  const zusatz = stelle < 0 ? "" : ziel.slice(stelle + 1);
  return "/" + zerlegen(pfad).map(encodeURIComponent).join("/") + (zusatz ? "?" + zusatz : "");
}

function zurueckVor(): void {
  lesen();
  vielleichtNeuLaden("seitenwechsel");
}

export function navigationStarten(): () => void {
  if (location.hash.startsWith("#/")) history.replaceState(null, "", adresse(decodeURIComponent(location.hash.slice(2))));
  lesen();
  addEventListener("popstate", zurueckVor);
  return () => removeEventListener("popstate", zurueckVor);
}

// Zu einem Ort gehen ("transkripte" oder "transkripte/<kennung>"); `ersetzen` legt keinen neuen Eintrag in den
// Verlauf (etwa wenn eine Seite ihre Adresse nur genauer macht).
export function gehe(ziel: string, ersetzen = false): void {
  const neu = adresse(ziel);
  if (neu !== location.pathname + location.search) {
    if (ersetzen) history.replaceState(null, "", neu);
    else history.pushState(null, "", neu);
  }
  lesen();
  if (!ersetzen) vielleichtNeuLaden("seitenwechsel");
}

/** Die Taste einer Seite (Bereiche im Kopf und in den Reitern, Aufträge, Einstellungen, Protokoll): zur Seite gehen, oder
 *  ist man schon dort, zurück, woher man kam (HELF-537: der zweite Klick wechselt zurück, etwa zum Artikel). */
export function umschalten(ziel: string): void {
  if (navigation.seite === ziel) gehe(vorher[ziel] ?? "");
  else gehe(ziel);
}
