// Was die Schnittstellen des Appkerns liefern (Spiegel der Pydantic-Modelle) und was eine App der Schale gibt.
import type { Component } from "svelte";

export interface AppInfo {
  name: string;
  kennung: string;
  rolle: string;
  symbol: string;
  symbolbild?: string;            // freigestelltes Bild der App statt des Zeichens im Kasten (ab Appkern 0.73)
  farbe?: string;                 // Flächenfarbe des Symbols (ab Appkern 0.40)
  fassung: string;
  appkern: string;
  einrichtung_noetig: boolean;
  // Betriebsart (WIKI-11): mit dem Konto der Kellerwolke oder ohne Anmeldung (jeder ist der feste Nutzer, kein Abmelden)
  anmeldung?: "kellerwolke" | "ohne";
  ablage?: "kellerwolke" | "ordner";   // wo die App ihre Dateien ablegt: Kellerwolke oder Datenordner der App
  besitzer: string | null;
  kellerwolke: string;
  oberflaeche: string | null;
  auftraege_laufend?: number;
  // solange die erste Einrichtung nötig ist: wo der Einrichtungscode am Rechner der App liegt (nie der Code selbst)
  einrichtungscode?: string | null;
}

export interface Konto {
  id: string;
  name: string;
  kuerzel: string | null;
  rolle: string;
  geraet: boolean;
}

export interface Verbindung {
  name: string;
  ok: boolean;
  adresse: string;
  meldung: string;
  wahlweise?: boolean;    // die App kommt ohne sie aus (WIKI-11); nicht eingerichtet zeigt die Schale sie nicht
  abgeschaltet?: boolean; // zeitweise ausgeschaltet (KINO-227): weder gestört noch verbunden, die Lampe ist aus
  ziel?: string;          // Seite der App, auf der sie sich einstellen lässt; leer: Einstellungen
}

export type Zustand = "wartet" | "laeuft" | "fertig" | "fehler" | "abgebrochen" | "unterbrochen";

export interface Phase {
  schluessel: string;
  titel: string;
  symbol: string;
}

/** Eine Zeile über Eingabe oder Ergebnis eines Auftrags in Worten. */
export interface Angabe { abschnitt: "eingabe" | "ergebnis"; titel: string; text: string }

/** Woher ein Auftrag kommt: Beschriftung ("Zum Artikel") und Weg in der App wie für `gehe`. */
export interface Herkunft {
  titel: string;
  ziel: string;
}

export interface Auftrag {
  id: string;
  art: string;
  titel: string;
  zustand: Zustand;
  eingabe: Record<string, unknown>;
  ergebnis: Record<string, unknown> | null;
  fehler: string | null;
  fortschritt: number | null;
  schritt: string;
  phase: string | null;
  phasen: Phase[];
  abbruch_gewuenscht: boolean;
  fortsetzbar: boolean;
  wiederholbar?: boolean;          // false: kommt von außen, kein Wiederholen (KINO-47)
  neu_beginnbar?: boolean;         // die Art kennt "Neu laden": von vorn statt fortsetzen (KINO-121)
  quittiert?: boolean;             // ein Fehler, als erledigt vermerkt; zählt nicht mehr (KINO-121)
  stapel: string | null;
  wiederholung_von: string | null;
  von: string;                    // wer oder was ihn angestoßen hat (Konto, App, Zeitplan); leer: unbekannt
  zurueckgestellt: string;        // wartend, aber von der App zurückgehalten, mit Grund
  herkunft?: Herkunft | null;     // woher er kommt, als Verweis in der App; leer: keiner
  angaben?: Angabe[];             // Eingabe und Ergebnis in Worten (Regel der Art); leer: Rohwerte
  uebernommen_von?: string | null; // beendet ohne Erfolg, ein anderer offener arbeitet am selben Gegenstand (WIKI-73)
  erstellt_am: string;
  begonnen_am: string | null;
  beendet_am: string | null;
}

export interface Seite<T> {
  eintraege: T[];
  gesamt: number;
}

// Wie viele Aufträge in jedem Zustand sind (`/auftraege/zahlen`).
export type Zahlen = Record<Zustand, number>;

export type FeldArt = "text" | "zahl" | "schalter" | "auswahl" | "geheimnis" | "liste" | "wert";

export interface Feld {
  name: string;
  titel: string;
  beschreibung: string;
  art: FeldArt;
  optionen: string[];
  beschriftungen: Record<string, string>;
  schritt: number | null;
  kleinste: number | null;
  groesste: number | null;
  einheit: string;
  angebot: boolean;
  qr: string; // Schlüssel des Feldes im JSON eines QR-Codes; leer: kein Scan (KW-2)
  paar: Paar | null;
  wert: unknown;
  gesetzt: boolean;
  vorgabe: unknown;
  herkunft: "gespeichert" | "umgebung" | "vorgabe" | "fest";   // fest: vom Ausrollen gesetzt, nicht änderbar
  gruppe: string | null;
  bereich?: string | null;   // Abschnitt über den Gruppen (KINO-227); leer: der Name der App
}

// Liste von Paaren: je Eintrag "erster" oder "erster<trenner>zweiter"; Optionen aus dem Angebot (optionen, zweite)
export interface Paar {
  erstes: string;
  zweites: string;
  leer: string;
  trenner: string;
}

export interface Option {
  wert: string;
  titel: string;
  hinweis: string;
  aufgabe?: string;      // klein hinter dem Titel: bei Diensten der Leitstelle die Aufgabe hinter dem Modellnamen
}

export interface Angebot {
  optionen: Option[];
  zweite: Option[];
  eigener_wert: boolean;
  stand: string;
}

export type Stufe = "info" | "warnung" | "fehler";

export interface ProtokollEintrag {
  id: string;
  zeit: string;
  ereignis: string;
  stufe: Stufe;
  bezug_art: string | null;
  bezug_id: string | null;
  bezug_name: string | null;
  text: string;
  daten: Record<string, unknown> | null;
  quittiert_am?: string | null;   // erledigt vermerkt (KINO-121); bleibt im Verlauf
}

// Ein Bereich der App: eigene Seite in der Navigation (am Telefon als Reiter, wenn `reiter` gesetzt ist).
export interface Bereich {
  schluessel: string;
  titel: string;
  symbol: string;
  seite: Component;
  reiter?: boolean;
  kurz?: string;                                // Name im Reiter unten am Telefon, wo der Titel zu lang ist; sonst der Titel
  geraete?: "beide" | "rechner" | "telefon";   // wo der Bereich erscheint (Vorgabe: beide)
  zahl?: () => number;                          // kleine Zahl in der Navigation (etwa offene Vorgänge); 0 zeigt nichts
  fortschritt?: () => number | null;            // dünner Balken am Fuß des Eintrags (0 bis 1), solange etwas läuft; null zeigt nichts
  hinweis?: string;                             // wofür der Bereich da ist, ein kurzer Satz beim Überfahren in der Seitenleiste
  gruppe?: string;                              // Überschrift in der Seitenleiste am Rechner: wechselt sie von einem Bereich zum
                                                // nächsten, steht sie darüber (etwa Lesen, Meins); ohne: der Name der App
  zurueck?: string;                             // Zurück-Knopf im Kopf am Telefon geht zur vorigen Ansicht (WIKI-108); dieser Pfad
                                                // ist das Ziel, wenn die App genau hier geöffnet wurde. Ohne: zur Übersicht des Bereichs
  licht?: () => Tastenlicht | null;             // Tastenlicht in der Pillen-Navigation (Schale form="kopf"): was dort gerade
                                                // geschieht (etwa blau: spielt); null: aus
}

/** Licht einer Taste in der Pillen-Navigation: Farbe aus der Lichtsprache, an oder blinkend */
export interface Tastenlicht {
  farbe: "gruen" | "gelb" | "blau" | "rot" | "bernstein";
  blinkt?: boolean;
}

// Ein eigener Reiter der App in den Einstellungen, neben den aus der Beschreibung erzeugten Gruppen: für Einstellungen,
// die eine eigene Verwaltung brauchen (etwa Zugänge mit Schlüsseln je Gerät). Die Seite steht im Rollfeld des Reiters.
export interface EinstellungsReiter {
  schluessel: string;   // Adresse des Reiters (/einstellungen/<schluessel>), ASCII
  titel: string;
  seite: Component;
  bereich?: string;     // Abschnitt der Einstellungen (KINO-227); leer: der Name der App
  stichworte?: string;  // was die Suche der Einstellungen hier finden soll (die Seite selbst durchsucht sie nicht)
}

// --- Kellerwolke: Dateiwahl und Anfragen (Gerüst mit Angeboten, Kellerwolke ab 0.81) -----------------------------

export interface WahlEintrag {
  id: string;
  name: string;
  typ: "ordner" | "datei";
  groesse: number | null;
  inhaltstyp: string | null;
  geaendert_am: string;
  kinder_anzahl: number | null;
  haupt_id: string | null; // ein Begleiter: seine Hauptdatei
  rolle: string | null;
  begleiter_anzahl: number;
}

export interface WahlSeite {
  kette: { id: string | null; name: string }[]; // vom Konto bis zum gezeigten Ordner
  eintraege: WahlEintrag[];
}

// Wozu eine App Dateien der Kellerwolke wählen lässt (Baustein Dateiwahl): welche Dateien gehen, woran ein laufender
// Auftrag und ein fertiges Ergebnis zu erkennen sind, die Wörter der Oberfläche und das Starten.
export interface WahlZweck {
  auftrag: string;                         // Art der Aufträge, die eine gewählte Datei bearbeiten
  quelle: (a: Auftrag) => string;          // welche Datei (Knoten) ein solcher Auftrag bearbeitet
  ergebnis: string[];                      // Rollen der Begleiter, die das Ergebnis halten: dann "fertig", Zeile öffnet
  waehlbar?: (e: WahlEintrag, begleiter: WahlEintrag[]) => boolean;  // Vorgabe: Ton und Video
  einzeln?: boolean;                       // nur eine Datei auf einmal (die neue Wahl ersetzt die vorige)
  ordnerAdresse: (ordnerId: string) => string;   // Ort der App für einen Unterordner
  woerter: WahlWoerter;
  starten: (ids: string[]) => Promise<string>;   // stellt die Aufträge; zurück kommt die Meldung danach
}

export interface WahlWoerter {
  tun: string;           // Knopf zum Starten ("Transkribieren")
  symbol: string;        // Symbol der Optionsleiste
  fertig: string;        // Stand mit Ergebnis ("transkribiert")
  offen: string;         // Stand ohne Ergebnis ("ohne Transkript")
  gruppe: string;        // Überschrift der wählbaren Dateien am Telefon ("Ton und Video")
  leer: string;          // keine wählbare Datei im Ordner (Telefon)
  andere: string;        // Kennzeichen nicht wählbarer Dateien in ihrer Zeile ("kein Ton")
  nichtWaehlbar: string; // Erklärung an nicht wählbaren Dateien
  hinweis: string;       // Band oben am Rechner: was die App sieht und darf
  hinweisKurz: string;   // dasselbe am Telefon
  anleitung: string;     // unter der Liste, solange etwas wählbar ist
}

export type AnfrageZustand = "wartet" | "laeuft" | "fertig" | "fehler" | "abgebrochen";

// Eine Anfrage der Kellerwolke an diese App: Aktion auf einer Datei; solange sie offen ist, darf die App genau diese
// Datei lesen und ihre Begleiter schreiben.
export interface Anfrage {
  id: string;
  app: string;
  aktion: string;
  titel: string;
  art: "hintergrund" | "oeffnen";
  knoten_id: string;
  knoten_name: string;
  von: string;
  zustand: AnfrageZustand;
  fortschritt: number | null;
  meldung: string | null;
  ergebnis_id: string | null;
  ergebnis_name: string | null;
  erstellt_am: string;
  gueltig_bis: string;
}

// --- Vollansicht eines Bildes (IMG-15, teile/Vollansicht.svelte) ---------------------------------------------------
export interface VollansichtBild {
  adresse: string;          // Adresse des Bildes in voller Auflösung
  alt?: string;
  titel?: string;
  breite?: number;
  hoehe?: number;
}

// --- Knopfleiste mit genau einer Wahl (teile/Stufenwahl.svelte) -----------------------------------------------------
export interface Wahlstufe<W> {
  wert: W;
  titel: string;             // Name der Wahl: Hinweis beim Überfahren, Vorleser, bei Anzeige "text" sichtbar
  symbol?: string;           // Klasse eines Symbols, etwa "fa-flag"; ohne Symbol steht immer der Name
  farbe?: string;            // Name einer Farbmarke, etwa "gefahr", "honig", "minze"; ohne gilt der Akzent
  hinweis?: string;          // Satz zum Hinweis beim Überfahren: was die Wahl bewirkt
}
