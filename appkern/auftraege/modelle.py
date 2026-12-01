"""Aufträge, wie sie nach außen gehen (Schnittstelle, Ereignisstrom)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Zustand = Literal["wartet", "laeuft", "fertig", "fehler", "abgebrochen", "unterbrochen"]
OFFEN: tuple[Zustand, ...] = ("wartet", "laeuft")
BEENDET: tuple[Zustand, ...] = ("fertig", "fehler", "abgebrochen", "unterbrochen")
WIEDERHOLBAR: tuple[Zustand, ...] = ("fehler", "abgebrochen", "unterbrochen")


class Phase(BaseModel):
    """Ein Abschnitt eines Auftrags für die Schrittanzeige. `schluessel` ist ein technischer Bezeichner (ASCII),
    `titel` die Beschriftung, `symbol` ein Symbolname ohne Vorsilbe."""

    model_config = ConfigDict(frozen=True)

    schluessel: str
    titel: str
    symbol: str = ""


class Angabe(BaseModel):
    """Eine Zeile über Eingabe oder Ergebnis eines Auftrags in Worten, für Menschen: `titel` ("Regale"), `text`
    ("Sammlung"). Die Art beschreibt sie (`Art.beschreiben`); ohne Beschreibung zeigt die Oberfläche die Rohwerte."""

    model_config = ConfigDict(frozen=True)

    abschnitt: Literal["eingabe", "ergebnis"]
    titel: str
    text: str


class Herkunft(BaseModel):
    """Woher ein Auftrag kommt, als Verweis in der App: `titel` beschriftet ihn ("Zum Artikel"), `ziel` ist der Weg in
    der Oberfläche wie für `gehe` ("lesen/<buch>/<pfad>")."""

    model_config = ConfigDict(frozen=True)

    titel: str
    ziel: str


class Auftrag(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    art: str
    titel: str
    zustand: Zustand
    eingabe: dict[str, Any]
    ergebnis: dict[str, Any] | None = None
    fehler: str | None = None             # für Menschen; nie leer, wenn zustand "fehler" ist
    fortschritt: float | None = None      # 0 bis 1; None heißt: unbestimmt
    schritt: str = ""                     # was gerade geschieht, in Worten
    phase: str | None = None              # Schlüssel der laufenden Phase
    phasen: list[Phase] = Field(default_factory=list)
    abbruch_gewuenscht: bool = False
    fortsetzbar: bool = False             # Wiederholen setzt am Zwischenstand an
    wiederholbar: bool = True             # False: kommt von außen, die Oberfläche bietet kein Wiederholen (KINO-47)
    neu_beginnbar: bool = False           # die Art kennt "Neu laden": von vorn statt fortsetzen (KINO-121)
    quittiert: bool = False               # ein Fehler, als erledigt vermerkt; zählt nicht mehr (KINO-121)
    stapel: str | None = None
    wiederholung_von: str | None = None
    von: str = ""                         # wer oder was ihn angestoßen hat (Konto, App, Zeitplan); leer: unbekannt
    zurueckgestellt: str = ""             # wartend, aber von der App zurückgehalten, mit Grund; leer: darf beginnen
    herkunft: Herkunft | None = None      # Verweis dorthin, woher er kommt (Regel der Art aus der Eingabe); leer: keiner
    angaben: list[Angabe] = Field(default_factory=list)   # Eingabe und Ergebnis in Worten (Regel der Art); leer: Rohwerte
    uebernommen_von: str | None = None    # beendet ohne Erfolg, und ein anderer offener arbeitet am selben Gegenstand (WIKI-73)
    erstellt_am: datetime
    begonnen_am: datetime | None = None
    beendet_am: datetime | None = None


class Seite(BaseModel):
    eintraege: list[Auftrag]
    gesamt: int


class Aufraeumen(BaseModel):
    """Vorschau oder Ergebnis des Aufräumens: wie viele Einträge es trifft oder traf."""

    anzahl: int = 0


class Zahlen(BaseModel):
    """Wie viele Aufträge in jedem Zustand sind (für Kopf und Navigation, eine Abfrage statt einer je Zustand)."""

    wartet: int = 0
    laeuft: int = 0
    fertig: int = 0
    fehler: int = 0
    abgebrochen: int = 0
    unterbrochen: int = 0
