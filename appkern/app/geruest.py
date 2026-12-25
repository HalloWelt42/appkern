"""Gerüst einer App: verdrahtet die Bausteine des Appkerns einmal, damit jede App nur noch ihr Fachliches schreibt.

    geruest = Geruest(name="Transkription", kennung="transkription", rolle="macht aus Ton Text", fassung="0.1.0",
                      daten=Path("daten"), einstellungen=TranskriptionEinstellungen, arten=[...],
                      oberflaeche=Path("../frontend/dist"))
    app = geruest.fastapi()
    app.include_router(eigener_router)          # mit Depends(geruest.pflicht), Oberflächen-Eigenes mit geruest.mensch

Was das Gerüst übernimmt: Datenbank, Einstellungen (Grundeinstellungen plus die der App), Protokoll, Aufträge,
Anmeldung mit dem Kellerwolke-Konto (Besitzer ist das Konto des App-Schlüssels) oder, ausdrücklich gewählt, ohne
Anmeldung mit einem festen Nutzer (Betriebsart `anmeldung`, WIKI-11), Zugänge zu Kellerwolke und Leitstelle
(nach jeder Änderung der Einstellungen neu aufgebaut), die Ablage der Dateien (`ablage`: Kellerwolke oder Datenordner),
App-Verzeichnis, Prüfung der Verbindungen, regelmäßige
Sicherung der Datenbank (`appkern.app.sicherung`), erste Einrichtung (solange keine Kellerwolke eingetragen ist: vom
Rechner selbst, von anderswo mit dem Einrichtungscode aus einer Datei am Rechner, Lehre 34), tägliches Aufräumen,
Auslieferung der gebauten Oberfläche.

Die Schnittstellendoku zum Ausprobieren (/docs, /redoc, /openapi.json) gibt es nur in der Entwicklung, mit
`<KENNUNG>_SCHNITTSTELLEN_DOKU=1` in der Umgebung; sonst zeigt die App ihren Aufbau niemandem ohne Anmeldung.
`app.openapi()` liefert das Schema im Code immer (etwa für eine Ausfuhr); angemeldete Menschen lesen es über
/api/v1/schnittstelle (Seite Schnittstelle der Oberfläche).
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import os
import re
import ssl
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Generic, TypeVar

import certifi
import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import appkern
from appkern.ablage import Ablage, AblageArt, KellerwolkeAblage, OrdnerAblage
from appkern.anfragen import Abholer, Angebot as AppAngebot
from appkern.anfragen.api import anfragen_router
from appkern.anmeldung import Anmeldung, Konto
from appkern.anmeldung.api import INHALT_PFAD, angemeldet, anmeldungs_router, inhalt_cookie
from appkern.auftraege import Art, Auftraege
from appkern.auftraege.api import auftrags_router
from appkern.datenbank import LESER, Datenbank
from appkern.einstellungen import Angebot, Einstellungen, Option
from appkern.einstellungen.api import einstellungs_router
from appkern.kellerwolke import Ich, Kellerwolke, KellerwolkeFehler, NichtErreichbar, NichtGefunden, SchluesselUngueltig
from appkern.leitstelle import Einschaetzung, Leitstelle, LeitstellenFehler, geduld_setzen
from appkern.leitstelle.zugang import ARBEIT
from appkern.leitung import arbeitsleitung
from appkern.protokoll import Protokoll
from appkern.protokoll.api import protokoll_router
from appkern.verbund import Verbund
from appkern.verzeichnis import Verzeichnis

from .begleiter import Begleiter
from .einrichtungscode import Einrichtungscode, Gesperrt
from .einstellungen import MIT_KELLERWOLKE, OHNE_ANMELDUNG, Anmeldeart, Grundeinstellungen
from .sicherung import RegelmaessigeSicherung, ablage_der_app, regel_aus
from .speicher import Speicherwache
from appkern.einstellungen import umgebung_vorsilbe

logger = logging.getLogger("appkern.app")


E = TypeVar("E", bound=Grundeinstellungen)
LOKAL = {"127.0.0.1", "::1", "localhost"}
TAG_S = 24 * 3600
PRUEFEN_S = 10.0     # so lange darf die Prüfung einer Verbindung dauern (beide laufen nebeneinander)
#: so oft fragt eine App, die ihren Besitzer beim Start nicht bestimmen konnte (Kellerwolke noch nicht erreichbar, etwa
#: nach einem Neustart des Rechners), im Hintergrund nach; bis dahin weist sie jede Anmeldung ab
BESITZER_NACHFRAGEN_S = 15.0
#: so lange darf der Start dauern, bevor er meldet, welcher Schritt wie lange brauchte (Protokoll und Log): erst nach dem
#: Start nimmt der Server Anfragen an, ein langsamer Schritt hält die ganze App auf (und das Ausrollen wartet begrenzt)
START_MELDEN_S = 10.0
JA = {"1", "ja", "an", "true", "yes", "on"}
# Endet der letzte Teil eines Wegs wie ein Dateiname (Punkt, dann Buchstabe, dann Buchstaben oder Ziffern), ist es eine
# Datei und nie eine Seite; Zahlen wie /transkripte/<kennung>/12.5 bleiben Seiten.
DATEIENDUNG = re.compile(r"\.[A-Za-z][A-Za-z0-9]*$")
# Dateitypen der Oberfläche, die nicht jedes System kennt (schlanke Python-Abbilder ohne /etc/mime.types lieferten etwa WebP
# als application/octet-stream aus, Atelier ATL-41): fest, damit FileResponse überall denselben Typ sendet
for _endung, _typ in {".webp": "image/webp", ".avif": "image/avif", ".webmanifest": "application/manifest+json",
                      ".woff2": "font/woff2", ".svg": "image/svg+xml", ".mjs": "text/javascript"}.items():
    mimetypes.add_type(_typ, _endung)


def schnittstellen_doku(kennung: str) -> bool:
    """Ob die App ihre Schnittstellendoku zeigt: nur mit `<KENNUNG>_SCHNITTSTELLEN_DOKU=1` (Entwicklung)."""
    return os.environ.get(f"{umgebung_vorsilbe(kennung)}_SCHNITTSTELLEN_DOKU", "").strip().lower() in JA


def hausstelle() -> Path | None:
    """Wurzelzertifikat der Hausstelle dieses Rechners (die lokale Zertifikatsstelle, von der Kellerwolke und Leitstelle
    im Heimnetz ihre HTTPS-Zertifikate haben), wenn es eines gibt: `$CAROOT`, sonst der übliche Ort auf Mac und Linux."""
    orte = [Path(os.environ["CAROOT"]) / "rootCA.pem"] if os.environ.get("CAROOT") else []
    orte += [Path.home() / "Library" / "Application Support" / "mkcert" / "rootCA.pem",
             Path.home() / ".local" / "share" / "mkcert" / "rootCA.pem"]
    return next((o for o in orte if o.is_file()), None)


class AppInfo(BaseModel):
    name: str
    kennung: str
    rolle: str
    symbol: str
    symbolbild: str = ""        # freigestelltes Bild der App (Pfad, etwa /favicon.svg); statt des Zeichens im Kasten
    farbe: str = "#2f7ce0"      # Flächenfarbe des Symbols (Kopf, Startbild, Telefon)
    fassung: str
    appkern: str
    einrichtung_noetig: bool
    anmeldung: Anmeldeart = MIT_KELLERWOLKE   # Betriebsart: mit dem Konto der Kellerwolke oder ohne Anmeldung
    ablage: AblageArt = "kellerwolke"          # wo die App ihre Dateien ablegt (Kellerwolke oder Datenordner)
    besitzer: str | None = None
    kellerwolke: str = ""       # Adresse, gegen die angemeldet und gekoppelt wird (nie der Schlüssel)
    oberflaeche: str | None = None  # Fassung der gebauten Oberfläche, die der Server gerade ausliefert
    auftraege_laufend: int = 0      # nur die Zahl (für das Ausrollen ohne Abbruch), nie Inhalte
    einrichtungscode: str | None = None  # solange die Einrichtung nötig ist: wo der Code steht (nie der Code)


NICHT_EINGERICHTET = "nicht eingerichtet"


class Verbindung(BaseModel):
    name: str
    ok: bool
    adresse: str = ""
    meldung: str = ""
    # wahlweise (WIKI-11): die App kommt ohne sie aus; nicht eingerichtet fehlt sie nicht, die Oberfläche zeigt sie nicht
    wahlweise: bool = False
    # zeitweise ausgeschaltet (KINO-227): der Zugang bleibt, die App fragt dort nichts; weder gestört noch verbunden
    abgeschaltet: bool = False
    # Seite der App, auf der sie sich einstellen lässt (etwa "quellen"); leer: die Einstellungen
    ziel: str = ""


class Einrichtung(BaseModel):
    kellerwolke_adresse: str = Field(min_length=1)
    kellerwolke_schluessel: str = Field(min_length=1)
    einrichtungscode: str = Field("", max_length=64)   # nötig, wenn die Anfrage nicht vom Rechner der App kommt


class EinschaetzungsWunsch(BaseModel):
    """Die Oberfläche fragt vor einem wichtigen Auftrag (Knopf "Wichtig"), was die Leitstelle täte (Leitstelle
    docs/ARBEITSLOGIK.md Abschnitt 4 und 5); der Schlüssel bleibt im Backend."""
    modell: str = Field(min_length=1, max_length=200)
    alternativen: list[str] = Field(default_factory=list, max_length=8)
    faehigkeit: str | None = Field(default=None, max_length=40)
    wichtig: bool = True


class EinschaetzungSicht(BaseModel):
    einschaetzung: Einschaetzung
    satz: str
    bestaetigen: bool                 # Einstellung "Wichtig bestätigen" dieser App


class AdresseEingabe(BaseModel):
    adresse: str = Field(pattern=r"^https?://[^/\s?#]+$", max_length=200,
                         description="Herkunft der Seite im Browser (location.origin), ohne Pfad")


async def _begrenzt(name: str, adresse: str, pruefung: Awaitable[Verbindung]) -> Verbindung:
    try:
        return await asyncio.wait_for(pruefung, PRUEFEN_S)
    except TimeoutError:
        return Verbindung(name=name, ok=False, adresse=adresse, meldung=f"antwortet nicht binnen {PRUEFEN_S:.0f} s")


class Startzeiten:
    """Dauer jedes Schritts beim Start (Sekunden), in der Reihenfolge des Starts."""

    def __init__(self) -> None:
        self._schritte: list[tuple[str, float]] = []

    def dazu(self, name: str, sekunden: float) -> None:
        self._schritte.append((name, sekunden))

    async def messen(self, name: str, arbeit: Awaitable[object]) -> None:
        beginn = time.monotonic()
        try:
            await arbeit
        finally:
            self.dazu(name, time.monotonic() - beginn)

    @property
    def gesamt(self) -> float:
        return sum(s for _, s in self._schritte)

    def laengste(self, anzahl: int = 5) -> str:
        return ", ".join(f"{n} {s:.1f} s" for n, s in sorted(self._schritte, key=lambda x: -x[1])[:anzahl])

    def alle(self) -> list[list[str | float]]:
        return [[n, round(s, 2)] for n, s in self._schritte]


class Geruest(Generic[E]):
    def __init__(self, *, name: str, kennung: str, rolle: str, fassung: str, daten: Path, einstellungen: type[E],
                 arten: Sequence[Art] = (), symbol: str = "fa-cube", symbolbild: str = "", farbe: str = "#2f7ce0",
                 oberflaeche: Path | None = None,
                 gleichzeitig: int = 1, angebote: Sequence[AppAngebot] = (), leseverbindungen: int = LESER,
                 push: bool = False, sicherungen: Path | None = None, seiten: Sequence[str] = (),
                 leitstelle_wahlweise: bool = False, transport: httpx.AsyncBaseTransport | None = None) -> None:
        """`angebote`: was die App mit Dateien der Kellerwolke kann (Aktionen im Dateimenü, Dateiwahl in der App).
        `leseverbindungen`: so viele Lesungen der Datenbank laufen nebeneinander (neben dem Schreiben).
        `push`: Mitteilungen aufs Gerät (appkern/push, braucht das Extra `push`); dann steht `self.push` bereit.
        `sicherungen`: Ordner der Sicherungen (`appkern.app.sicherung`); ohne Angabe `sicherungen` neben dem
        Datenordner, im Container /app/sicherungen (eingebunden wie in der Vorlage, dorthin sichert auch das Ausrollen).
        `symbolbild`: Pfad eines freigestellten Bildes der App, das sie selbst ausliefert (etwa "/favicon.svg"); Kopf,
        Anmeldung und Einrichtung zeigen es statt des Zeichens `symbol` im Kasten der App-Farbe.
        `seiten`: Pfade, unter denen die App gebaute Seiten hinter der Anmeldung ausliefert (etwa "/vorschau"); dort gilt
        das Inhalts-Cookie mit, geschützt mit `self.seite_lesen` (ohne Anmeldung zur Anmeldung der App).
        `leitstelle_wahlweise`: die App kommt ohne Leitstelle aus (sie blendet aus, was KI braucht); nicht eingerichtet
        zeigt die Oberfläche sie dann nicht als fehlend. Die Kellerwolke ist wahlweise, solange die App ohne Anmeldung
        läuft.
        `transport` nur für Tests: alle Verbindungen nach außen gehen dann über ihn."""
        self.name, self.kennung, self.rolle, self.symbol, self.fassung = name, kennung, rolle, symbol, fassung
        self.symbolbild = symbolbild
        self.farbe = farbe
        self._weitere_verbindungen: list[tuple[str, Callable[[], Awaitable[Verbindung]], bool]] = []
        self.leitstelle_wahlweise = leitstelle_wahlweise
        self.daten = Path(daten)
        self.oberflaeche = oberflaeche
        self._transport = transport
        self.db = Datenbank(self.daten / f"{kennung}.sqlite", leser=leseverbindungen)
        self.einrichtungscode = Einrichtungscode.aus_umgebung(kennung, self.daten)
        self.einstellungen: Einstellungen[E] = Einstellungen(self.db, einstellungen, umgebung_praefix=f"{umgebung_vorsilbe(kennung)}_")
        self.protokoll = Protokoll(self.db)
        self.auftraege = Auftraege(self.db, arten, gleichzeitig=gleichzeitig, protokoll=self.protokoll)
        self.verzeichnis = Verzeichnis()
        self.verbund = Verbund(self, transport)
        self.besitzer: str | None = None
        self.app_name: str | None = None          # Name des Zugangs in der Kellerwolke (Anmeldungen gelten nur hier)
        self.kellerwolke: Kellerwolke | None = None
        self.leitstelle: Leitstelle | None = None
        self._ablage: Ablage = OrdnerAblage(self.daten / "ablage")
        self._clients: list[httpx.AsyncClient] = []
        self.anmeldung = Anmeldung("", self._erlaubt, app_name=self._eigener_name, ohne_anmeldung=self.ohne_anmeldung)
        self._grundangebote()
        self.pflicht = Depends(angemeldet(self.anmeldung))                          # Menschen und andere Apps
        self.mensch = Depends(angemeldet(self.anmeldung, nur_menschen=True))        # nur Menschen
        pruefen = angemeldet(self.anmeldung)

        async def wer(request: Request) -> str:
            """Wer gerade fragt, in Worten: der Name des Kontos, bei einer anderen App deren Name."""
            konto = await pruefen(request)
            return konto.name if konto.mensch else (konto.app or konto.name)

        self.wer = wer
        #: Name des Inhalts-Cookies dieser App (je App eigen, damit Apps auf demselben Rechner es nicht überschreiben)
        self.inhalt_cookie = inhalt_cookie(self.kennung)
        self.lesen = Depends(angemeldet(self.anmeldung, cookie=self.inhalt_cookie))
        self.seite_lesen = Depends(angemeldet(self.anmeldung, cookie=self.inhalt_cookie, umleiten="/"))
        self.inhalt_pfade = (INHALT_PFAD, *seiten)
        self._pflege: asyncio.Task | None = None
        self._besitzer_nachfrage: asyncio.Task | None = None
        self.abholer = Abholer(angebote, self.auftraege, lambda: self.kellerwolke,
                               lambda: self.einstellungen.stand.adresse or None)
        self.sicherung = RegelmaessigeSicherung(ablage_der_app(self.daten, kennung, sicherungen),
                                                lambda: regel_aus(self.einstellungen.stand))
        self.speicherwache = Speicherwache(self.protokoll)
        self._begleiter: list[Begleiter] = ([self.abholer] if angebote else []) + [self.sicherung, self.speicherwache]
        self._oberflaeche_gemerkt: tuple[float, str | None] | None = None
        self._laeuft = False
        self.push = None
        if push:
            from ..push import Push, absender_von                   # nur mit dem Extra push (Schlüssel und Verschlüsselung)
            self.push = Push(self.db, lambda: absender_von(self.einstellungen.stand.adresse, kennung),
                             transport=transport)

    # --- Angebote für die Einstellungen: Auswahl aus dem System statt bloßer Textfelder ----------------------------

    def _grundangebote(self) -> None:
        async def verbindung(name: str) -> str:
            v = next((x for x in await self.verbindungen() if x.name == name), None)
            if v is None:
                return ""
            return f"verbunden: {v.meldung}" if v.ok else f"nicht verbunden: {v.meldung}"

        async def adressen(teil: str, aktuell: str) -> list[Option]:
            optionen = [Option(wert=aktuell, titel=aktuell, hinweis="eingetragen")] if aktuell else []
            for e in await self.verzeichnis.alle():
                if teil in e.kennung and e.adresse != aktuell:
                    optionen.append(Option(wert=e.adresse, titel=e.adresse, hinweis=f"{e.name} ({e.quelle})"))
            return optionen

        async def kellerwolke() -> Angebot:
            stand = self.einstellungen.stand
            return Angebot(optionen=await adressen("kellerwolke", stand.kellerwolke_adresse),
                           stand=await verbindung("Kellerwolke"))

        async def leitstelle() -> Angebot:
            stand = self.einstellungen.stand
            return Angebot(optionen=await adressen("leitstelle", stand.leitstelle_adresse), stand=await verbindung("Leitstelle"))

        async def zertifikate() -> Angebot:
            haus = hausstelle()
            optionen = [Option(wert="", titel="Automatisch", hinweis="übliche Stellen und die Hausstelle dieses Rechners")]
            if haus is not None:
                optionen.append(Option(wert=str(haus), titel=str(haus), hinweis="Hausstelle dieses Rechners"))
            gilt = self.einstellungen.stand.ca_datei or (f"Hausstelle {haus}" if haus else "nur die üblichen Stellen")
            return Angebot(optionen=optionen, stand=f"es gilt: {gilt}")

        async def extern() -> Angebot:
            if self.leitstelle is None:
                return Angebot(eigener_wert=False, stand="Leitstelle noch nicht eingerichtet")
            try:
                modelle = [m for m in await self.leitstelle.modelle() if m.extern]
            except LeitstellenFehler as f:
                return Angebot(eigener_wert=False, stand=f"Leitstelle antwortet nicht: {f.meldung}")
            optionen = [Option(wert=m.id, titel=m.name or m.id, hinweis=(m.steckbrief.zweck if m.steckbrief and m.steckbrief.zweck else "extern")
                               + (f", höchstens {m.steckbrief.anfragen_je_minute} je Minute" if m.steckbrief and m.steckbrief.anfragen_je_minute else ""))
                        for m in modelle]
            return Angebot(optionen=optionen, eigener_wert=False,
                           stand=f"gefunden: {len(optionen)} externe Modelle" if optionen
                           else "Die Leitstelle erlaubt dieser App keine externen Modelle (Leitstelle, Anwendungen, Zone extern)")

        self.einstellungen.anbieten("kellerwolke_adresse", kellerwolke)
        self.einstellungen.anbieten("leitstelle_extern", extern)
        self.einstellungen.anbieten("leitstelle_adresse", leitstelle)
        self.einstellungen.anbieten("ca_datei", zertifikate)

    def leitstelle_angebot(self, faehigkeit: str):
        """Anbieter für ein Feld, das einen Dienst oder ein Modell der Leitstelle nennt: die Auswahl sind die Modelle und
        Dienste mit dieser Fähigkeit, die die App nutzen darf. Einen leeren Wert gibt es nicht: die App nennt ihr Modell
        immer, die Leitstelle wählt keins (Leitstelle docs/ARBEITSLOGIK.md)."""

        async def anbieter() -> Angebot:
            optionen: list[Option] = []
            if self.leitstelle is None:
                return Angebot(optionen=optionen, stand="Leitstelle noch nicht eingerichtet (Reiter Verbindungen)")
            try:
                modelle = await self.leitstelle.modelle()
            except LeitstellenFehler as f:
                return Angebot(optionen=optionen, stand=f"Leitstelle antwortet nicht: {f.meldung}")
            passend = [m for m in modelle if faehigkeit in m.faehigkeiten]
            optionen += [Option(wert=m.id, titel=m.name or m.id, aufgabe=m.aufgabe, hinweis=("geladen" if m.geladen else "")
                                + (f" auf {m.knoten_name or m.knoten}" if m.knoten else "")) for m in passend]
            return Angebot(optionen=optionen, stand="" if passend else "Die Leitstelle bietet dieser App dafür nichts an")

        return anbieter

    def leitstelle_rechner_angebot(self, gewaehlt: Callable[[], str | Sequence[str]]):
        """Anbieter für das Feld "Rechner" eines Dienstes (LS-28): "Leitstelle entscheidet" (leer) und die Rechner, auf
        denen das gewählte Modell oder der gewählte Dienst gerade liegt (bei mehreren, etwa Sprech- und Klondienst, die
        Rechner aller), live aus der Leitstelle. Wert ist die Kennung des Rechners (bleibt, auch wenn er umbenannt wird);
        ein Wunsch, die Leitstelle weicht aus."""

        async def anbieter() -> Angebot:
            optionen = [Option(wert="", titel="Leitstelle entscheidet")]
            if self.leitstelle is None:
                return Angebot(optionen=optionen, stand="Leitstelle noch nicht eingerichtet (Reiter Verbindungen)")
            try:
                modelle = await self.leitstelle.modelle()
            except LeitstellenFehler as f:
                return Angebot(optionen=optionen, stand=f"Leitstelle antwortet nicht: {f.meldung}")
            roh = gewaehlt()
            wahl = {w.strip() for w in ([roh] if isinstance(roh, str) else roh) if w.strip()}
            orte: dict[str, tuple[str, bool]] = {}
            for m in modelle:
                if m.id in wahl and m.knoten and not m.extern:
                    name, geladen = orte.get(m.knoten, (m.knoten_name or m.knoten, False))
                    orte[m.knoten] = (name, geladen or m.geladen)
            optionen += [Option(wert=k, titel=name, hinweis="geladen" if geladen else "")
                         for k, (name, geladen) in sorted(orte.items(), key=lambda t: t[1][0])]
            stand = "" if orte else "Das gewählte Modell liegt gerade auf keinem Rechner; die Leitstelle entscheidet"
            return Angebot(optionen=optionen, stand=stand)

        return anbieter

    async def kellerwolke_apps(self) -> tuple[list[Option], str]:
        """Die Apps aus den Zugängen der Kellerwolke (desselben Kontos) als Auswahl, Wert ist der Name des Zugangs;
        dazu ein Satz zum Stand (leer, wenn alles da ist)."""
        if self.kellerwolke is None:
            return [], "Kellerwolke noch nicht eingerichtet (Reiter Verbindungen)"
        try:
            zugaenge = await self.kellerwolke.mit_geduld(0).apps()
        except NichtGefunden:
            return [], "Diese Kellerwolke nennt ihre Apps noch nicht (ab Fassung 0.88)"
        except KellerwolkeFehler as f:
            return [], f"Die Apps der Kellerwolke ließen sich nicht lesen: {f}"
        return [Option(wert=z.app, titel=z.app, hinweis="" if z.aktiv else "gesperrt") for z in zugaenge], ""

    def kellerwolke_apps_angebot(self, *, leer: str | None = None):
        """Anbieter für ein Feld, das eine App nennt: die Apps aus den Zugängen der Kellerwolke. `leer` bietet zusätzlich
        den leeren Wert mit diesem Namen an."""

        async def anbieter() -> Angebot:
            optionen, stand = await self.kellerwolke_apps()
            return Angebot(optionen=([Option(wert="", titel=leer)] if leer else []) + optionen, eigener_wert=False,
                           stand=stand)

        return anbieter

    def begleiter_anmelden(self, *begleiter: Begleiter) -> None:
        """Vor dem Start anmelden (siehe `Begleiter`)."""
        if self._laeuft:
            raise RuntimeError("Begleiter vor dem Start anmelden")
        self._begleiter.extend(begleiter)

    async def _begleiter_rufen(self, schritt: str, begleiter: list[Begleiter] | None = None,
                               zeiten: Startzeiten | None = None) -> None:
        """`zeiten`: misst jeden Begleiter (beim Start)."""
        for b in begleiter if begleiter is not None else self._begleiter:
            beginn = time.monotonic()
            try:
                await getattr(b, schritt)()
            except Exception:  # noqa: BLE001 - ein Begleiter darf die App nie anhalten
                logger.exception("Begleiter %s: %s", type(b).__name__, schritt)
            if zeiten is not None:
                zeiten.dazu(f"{type(b).__name__}.{schritt}", time.monotonic() - beginn)

    # --- Zugänge ----------------------------------------------------------------------------------------------

    def ohne_anmeldung(self) -> bool:
        """Ob die App ohne Anmeldung läuft (jeder Mensch ist der feste Nutzer). Allein die Betriebsart in den
        Einstellungen entscheidet, nie der Zustand der Kellerwolke; vor dem Start gibt es keine Antwort (Fehler)."""
        return self.einstellungen.stand.anmeldung == OHNE_ANMELDUNG

    @property
    def ablage(self) -> Ablage:
        """Wo die App ihre Dateien ablegt: im eigenen Zweig der Kellerwolke, wenn eine eingerichtet ist, sonst im Ordner
        `ablage` des Datenordners (`appkern.ablage`). Wechselt mit den Einstellungen; Dateien ziehen dabei nicht um."""
        return self._ablage

    def _erlaubt(self) -> set[str]:
        if not self.besitzer:
            return set()
        return {self.besitzer, *self.einstellungen.stand.weitere_konten}

    def tls_pruefung(self) -> ssl.SSLContext:
        """Vertraut den üblichen Stellen und dazu der eingestellten Zertifikatsstelle, sonst der Hausstelle dieses
        Rechners. So geht HTTPS zu Kellerwolke und Leitstelle im Heimnetz ohne weitere Einstellung; eine App nutzt
        dieselbe Prüfung für ihre eigenen Verbindungen im Heimnetz (etwa zu Diensten am Mac)."""
        kontext = ssl.create_default_context(cafile=certifi.where())
        ca = self.einstellungen.stand.ca_datei.strip()
        zusatz = Path(ca).expanduser() if ca else hausstelle()
        if zusatz is not None:
            kontext.load_verify_locations(zusatz)
        return kontext

    async def _zugaenge_bauen(self) -> None:
        """Zugänge nach dem Stand der Einstellungen neu aufbauen und den Besitzer bestimmen."""
        alte = self._clients
        stand = self.einstellungen.stand
        try:
            pruefung: ssl.SSLContext | bool = self.tls_pruefung()
        except (OSError, ssl.SSLError) as f:
            logger.warning("Zertifikatsstelle nicht lesbar: %s", f)
            pruefung = True
        kurz = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=300.0), verify=pruefung, transport=self._transport)
        lang = arbeitsleitung(ARBEIT, verify=pruefung, transport=self._transport)
        self._clients = [kurz, lang]
        kw_schluessel = stand.kellerwolke_schluessel.get_secret_value()
        self.kellerwolke = Kellerwolke(stand.kellerwolke_adresse, kw_schluessel, client=kurz) \
            if stand.kellerwolke_adresse and kw_schluessel else None
        self._ablage = KellerwolkeAblage(self.kellerwolke, f"Apps/{self.name}") if self.kellerwolke is not None \
            else OrdnerAblage(self.daten / "ablage")
        ls_schluessel = stand.leitstelle_schluessel.get_secret_value()
        self.leitstelle = Leitstelle(stand.leitstelle_adresse, ls_schluessel, self.name, client=lang, extern=stand.leitstelle_extern) \
            if stand.leitstelle_adresse and ls_schluessel else None
        self.anmeldung.verbinden(stand.kellerwolke_adresse, kurz)
        await self._besitzer_bestimmen()
        for c in alte:
            await c.aclose()

    async def _eigener_name(self) -> str | None:
        """Name des Zugangs in der Kellerwolke; fehlt er noch (Kellerwolke beim Start nicht erreichbar), neu fragen."""
        if self.app_name is None:
            await self._besitzer_bestimmen()
        return self.app_name

    async def _besitzer_bestimmen(self) -> None:
        """Besitzer und Name des Zugangs aus der Kellerwolke. Ist sie gerade nicht erreichbar, bleibt der zuletzt
        bekannte Stand; sonst wiese die App im Ausfall auch die Anmeldungen ab, die aus dem Merker weiter gelten."""
        if self.kellerwolke is None:
            self.besitzer = self.app_name = None
            return
        try:
            ich = await self.kellerwolke.mit_geduld(0).ich()     # der Start wartet nicht; der Merker gilt weiter
            self.besitzer, self.app_name = ich.konto, ich.app
        except NichtErreichbar as f:
            logger.warning("Kellerwolke: Besitzer nicht bestimmbar (%s); es gilt der zuletzt bekannte", f)
            if self.besitzer is None:
                self._besitzer_nachholen()
        except KellerwolkeFehler as f:
            logger.warning("Kellerwolke: Besitzer nicht bestimmbar (%s)", f)
            self.besitzer = self.app_name = None

    def _besitzer_nachholen(self) -> None:
        """Ohne bekannten Besitzer weist die App jede Anmeldung ab: im Hintergrund nachfragen, bis die Kellerwolke
        antwortet (eine Nachfrage zur Zeit; sie endet, sobald der Besitzer bekannt ist oder die Zugänge neu gebaut sind)."""
        if self._besitzer_nachfrage is not None and not self._besitzer_nachfrage.done():
            return

        async def nachfragen() -> None:
            while self.besitzer is None and self.kellerwolke is not None:
                await asyncio.sleep(BESITZER_NACHFRAGEN_S)
                kellerwolke = self.kellerwolke
                if kellerwolke is None:
                    return
                try:
                    ich = await kellerwolke.mit_geduld(0).ich()
                except NichtErreichbar:
                    continue
                except KellerwolkeFehler as f:
                    logger.warning("Kellerwolke: Besitzer nicht bestimmbar (%s)", f)
                    return
                self.besitzer, self.app_name = ich.konto, ich.app
                logger.info("Kellerwolke erreichbar: Besitzer %s, Anmeldungen gehen wieder", ich.konto)

        self._besitzer_nachfrage = asyncio.create_task(nachfragen(), name="besitzer-nachholen")

    @property
    def einrichtung_noetig(self) -> bool:
        """Mit Anmeldung, solange keine Kellerwolke eingetragen ist; ohne Anmeldung nie (sie ist dann wahlweise)."""
        if self.ohne_anmeldung():
            return False
        stand = self.einstellungen.stand
        return not (stand.kellerwolke_adresse and stand.kellerwolke_schluessel.get_secret_value())

    async def _kellerwolke_probe(self, adresse: str, schluessel: str) -> tuple[Ich | None, str]:
        """Fragt eine Kellerwolke mit einem App-Schlüssel, wem er gehört (für Einrichtung und Umstellen auf Anmeldung);
        ohne Erfolg mit dem Grund für Menschen."""
        try:
            pruefung = self.tls_pruefung()
        except (OSError, ssl.SSLError) as f:
            return None, f"Zertifikatsstelle nicht lesbar: {f}"
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0), verify=pruefung, transport=self._transport) as client:
            try:
                return await Kellerwolke(adresse, schluessel, client=client, geduld_s=0).ich(), ""
            except NichtErreichbar as f:
                return None, f"Die Kellerwolke unter {adresse} ist von diesem Rechner aus nicht erreichbar ({f.meldung})."
            except SchluesselUngueltig:
                return None, ("Die Kellerwolke kennt diesen App-Schlüssel nicht, oder er ist gesperrt. In der Kellerwolke "
                              "unter Einstellungen, Zugänge prüfen oder neu ausstellen.")
            except KellerwolkeFehler as f:
                return None, f"Die Kellerwolke antwortet unerwartet: {f.meldung}"

    async def _anmeldung_regel(self, alt: E, neu: E) -> str | None:
        """Umstellen auf Anmeldung nur mit einer Kellerwolke, die den App-Schlüssel kennt: sonst könnte sich danach
        niemand mehr anmelden."""
        if neu.anmeldung != MIT_KELLERWOLKE or alt.anmeldung == MIT_KELLERWOLKE:
            return None
        schluessel = neu.kellerwolke_schluessel.get_secret_value()
        if not (neu.kellerwolke_adresse and schluessel):
            return ("Mit Anmeldung braucht eine eingerichtete Kellerwolke: erst Adresse und App-Schlüssel unter "
                    "Verbindungen eintragen, dann umstellen.")
        ich, grund = await self._kellerwolke_probe(neu.kellerwolke_adresse, schluessel)
        return None if ich is not None else f"Nicht umgestellt: {grund}"

    async def _anmeldung_festhalten(self) -> None:
        """Bestandsschutz (WIKI-11): sieht die App ohne Anmeldung vor und hat niemand die Betriebsart gewählt (weder in der
        Oberfläche noch in der Umgebung), hält der erste Start sie fest. Mit Anmeldung, wenn schon eine Kellerwolke
        eingetragen ist: eine App, die bisher anmeldete, öffnet sich nie durch eine neue Vorgabe. Sonst ohne Anmeldung,
        damit eine später zugeschaltete Kellerwolke die Betriebsart nicht von selbst ändert."""
        e = self.einstellungen
        if e.herkunft("anmeldung") != "vorgabe" or e.stand.anmeldung != OHNE_ANMELDUNG:
            return
        stand = e.stand
        art = MIT_KELLERWOLKE if stand.kellerwolke_adresse and stand.kellerwolke_schluessel.get_secret_value() \
            else OHNE_ANMELDUNG
        await e.aendern({"anmeldung": art})
        text = ("mit Anmeldung über die Kellerwolke (sie war schon eingerichtet)" if art == MIT_KELLERWOLKE
                else "ohne Anmeldung (Vorgabe der App), nur im eigenen Netz betreiben")
        await self.protokoll.eintragen("app.anmeldung", f"Betriebsart festgehalten: {text}", stufe="warnung"
                                       if art == OHNE_ANMELDUNG else "info", bezug_art="einstellungen")
        logger.warning("Betriebsart festgehalten: %s", text)

    def verbindung_anmelden(self, name: str, pruefung: Callable[[], Awaitable[Verbindung]], *, wahlweise: bool = False) -> None:
        """Eine weitere Verbindung der App (etwa zu einer anderen App oder einem Dienst am Mac); sie steht dann mit
        Kellerwolke und Leitstelle in `/api/v1/verbindungen` und in der Fußleiste der Schale. `wahlweise`: die App kommt
        ohne sie aus; solange sie nicht eingerichtet ist (Meldung `NICHT_EINGERICHTET`), zeigt die Oberfläche sie nicht."""
        self._weitere_verbindungen.append((name, pruefung, wahlweise))

    async def verbindungen(self) -> list[Verbindung]:
        """Kellerwolke, Leitstelle und die weiteren Verbindungen nebeneinander geprüft, jede höchstens `PRUEFEN_S`:
        auch wenn alle hängen, antwortet die App rasch."""
        stand = self.einstellungen.stand
        geprueft = await asyncio.gather(
            _begrenzt("Kellerwolke", stand.kellerwolke_adresse, self._kellerwolke_pruefen()),
            _begrenzt("Leitstelle", stand.leitstelle_adresse, self._leitstelle_pruefen()),
            *(_begrenzt(name, "", self._weitere_pruefen(name, pruefung)) for name, pruefung, _ in self._weitere_verbindungen))
        wahlweise = [self.ohne_anmeldung(), self.leitstelle_wahlweise, *(w for _, _, w in self._weitere_verbindungen)]
        return [v.model_copy(update={"wahlweise": w}) for v, w in zip(geprueft, wahlweise, strict=True)]

    @staticmethod
    async def _weitere_pruefen(name: str, pruefung: Callable[[], Awaitable[Verbindung]]) -> Verbindung:
        try:
            return await pruefung()
        except Exception as f:  # noqa: BLE001 - eine Prüfung sagt immer etwas, nie eine Ausnahme nach oben
            logger.warning("Verbindung %s: %s", name, f)
            return Verbindung(name=name, ok=False, meldung=f"Prüfung gescheitert: {type(f).__name__}")

    async def _kellerwolke_pruefen(self) -> Verbindung:
        stand = self.einstellungen.stand
        if self.kellerwolke is None:
            return Verbindung(name="Kellerwolke", ok=False, meldung=NICHT_EINGERICHTET)
        try:
            ich = await self.kellerwolke.mit_geduld(0).ich()     # die Anzeige meldet sofort, sie wartet nicht
        except KellerwolkeFehler as f:
            return Verbindung(name="Kellerwolke", ok=False, adresse=stand.kellerwolke_adresse, meldung=f.meldung)
        self.besitzer, self.app_name = ich.konto, ich.app
        return Verbindung(name="Kellerwolke", ok=True, adresse=stand.kellerwolke_adresse, meldung=ich.zweig)

    async def _leitstelle_pruefen(self) -> Verbindung:
        stand = self.einstellungen.stand
        if self.leitstelle is None:
            return Verbindung(name="Leitstelle", ok=False, meldung=NICHT_EINGERICHTET)
        try:
            modelle = await self.leitstelle.modelle()
        except LeitstellenFehler as f:
            return Verbindung(name="Leitstelle", ok=False, adresse=stand.leitstelle_adresse, meldung=f.meldung)
        return Verbindung(name="Leitstelle", ok=True, adresse=stand.leitstelle_adresse,
                          meldung=f"{len(modelle)} Modelle und Dienste")

    # --- Lebenszyklus -----------------------------------------------------------------------------------------

    async def starten(self) -> None:
        zeiten = Startzeiten()
        await zeiten.messen("Datenbank", self.db.oeffnen())
        await zeiten.messen("Einstellungen", self.einstellungen.starten())
        await zeiten.messen("Protokoll", self.protokoll.starten())
        await zeiten.messen("Anmeldung", self._anmeldung_festhalten())
        self.einstellungen.regel(self._anmeldung_regel)       # erst nach dem Festhalten: das gilt ohne Rückfrage
        geduld_setzen(self.einstellungen.stand.leitstelle_geduld_min * 60)
        self.anmeldung.ausfall_s = self.einstellungen.stand.anmeldung_ausfall_h * 3600
        self._aufbewahren(self.einstellungen.stand)
        await zeiten.messen("Zugänge", self._zugaenge_bauen())
        self.einstellungen.bei_aenderung(self._nach_aenderung)
        self._laeuft = True
        await self._einrichtungscode_bereitstellen()
        gebaut = self.oberflaeche_fassung()
        if gebaut and gebaut != self.fassung:
            await self.protokoll.eintragen("app.oberflaeche_veraltet", f"Die Oberfläche ist für {gebaut} gebaut, die App ist "
                                           f"{self.fassung}: die Oberfläche neu bauen (einrichten.sh oder Ausrollen)", stufe="warnung")
            logger.warning("Oberfläche für %s gebaut, App ist %s", gebaut, self.fassung)
        await self._begleiter_rufen("starten", zeiten=zeiten)
        await self._begleiter_rufen("verbunden", zeiten=zeiten)
        await zeiten.messen("Aufträge", self.auftraege.starten())
        self._pflege = asyncio.create_task(self._taeglich(), name="pflege")
        await self._start_melden(zeiten)

    async def _start_melden(self, zeiten: Startzeiten) -> None:
        """Dauerte der Start lange, sagen Protokoll und Log, welche Schritte wie lange brauchten (die längsten zuerst)."""
        if zeiten.gesamt < START_MELDEN_S:
            return
        text = f"Der Start brauchte {zeiten.gesamt:.0f} s; am längsten: {zeiten.laengste()}"
        logger.warning(text)
        await self.protokoll.eintragen("app.start_langsam", text, stufe="warnung",
                                       daten={"gesamt_s": round(zeiten.gesamt, 1), "schritte": zeiten.alle()})

    async def _einrichtungscode_bereitstellen(self) -> None:
        """Solange die Einrichtung nötig ist, ein neuer Code je Start (Ort ins Protokoll, nie der Code); sonst keiner."""
        if not self.einrichtung_noetig:
            self.einrichtungscode.entfernen()
            return
        try:
            self.einrichtungscode.erzeugen()
        except OSError as f:
            logger.warning("Einrichtungscode nicht schreibbar (%s): erste Einrichtung nur am Rechner der App", f)
            return
        await self.protokoll.eintragen("app.einrichtungscode", f"Code für die erste Einrichtung liegt in {self.einrichtungscode.ort}")
        logger.warning("Erste Einrichtung nötig; der Einrichtungscode liegt in %s", self.einrichtungscode.ort)

    async def stoppen(self) -> None:
        for aufgabe in (self._pflege, self._besitzer_nachfrage):
            if aufgabe:
                aufgabe.cancel()
                await asyncio.gather(aufgabe, return_exceptions=True)
        await self.auftraege.stoppen()
        await self._begleiter_rufen("stoppen", list(reversed(self._begleiter)))
        self._laeuft = False
        await self.anmeldung.schliessen()
        await self.verzeichnis.schliessen()
        await self.verbund.schliessen()
        for c in self._clients:
            await c.aclose()
        await self.db.schliessen()

    async def _nach_aenderung(self, stand: E, geaendert: set[str]) -> None:
        felder = self.einstellungen.modell.model_fields
        titel = sorted(felder[n].title or n for n in geaendert)
        await self.protokoll.eintragen("einstellung.geaendert", ", ".join(titel), bezug_art="einstellungen",
                                       daten={"felder": sorted(geaendert)})
        if geaendert & {"kellerwolke_adresse", "kellerwolke_schluessel", "leitstelle_adresse", "leitstelle_schluessel",
                        "ca_datei", "adresse"}:
            await self._zugaenge_bauen()
            await self._begleiter_rufen("verbunden")
        elif "leitstelle_extern" in geaendert and self.leitstelle is not None:
            self.leitstelle.extern = tuple(stand.leitstelle_extern)
        if "leitstelle_geduld_min" in geaendert:
            geduld_setzen(stand.leitstelle_geduld_min * 60)
        if "anmeldung_ausfall_h" in geaendert:
            self.anmeldung.ausfall_s = stand.anmeldung_ausfall_h * 3600
        if {"vorgaenge_aufbewahren_tage", "protokoll_aufbewahren_tage"} & geaendert:
            self._aufbewahren(stand)
        if "anmeldung" in geaendert:
            await self._einrichtungscode_bereitstellen()

    def _aufbewahren(self, stand: E) -> None:
        """Fristen der täglichen Pflege aus den Einstellungen (KINO-40)."""
        self.auftraege.aufbewahren_tage = stand.vorgaenge_aufbewahren_tage
        self.protokoll.aufbewahren_tage = stand.protokoll_aufbewahren_tage

    async def _taeglich(self) -> None:
        while True:
            for arbeit in (self.auftraege.aufraeumen, self.protokoll.aufraeumen):
                try:
                    await arbeit()
                except Exception:  # noqa: BLE001 - Pflege darf die App nie anhalten
                    logger.exception("Tägliche Pflege")
            await asyncio.sleep(TAG_S)

    # --- Schnittstelle ----------------------------------------------------------------------------------------

    def info(self) -> AppInfo:
        return AppInfo(name=self.name, kennung=self.kennung, rolle=self.rolle, symbol=self.symbol, symbolbild=self.symbolbild,
                       farbe=self.farbe, fassung=self.fassung,
                       appkern=appkern.__version__, einrichtung_noetig=self.einrichtung_noetig,
                       anmeldung=self.einstellungen.stand.anmeldung, ablage=self.ablage.art, besitzer=self.besitzer,
                       kellerwolke=self.einstellungen.stand.kellerwolke_adresse.rstrip("/"),
                       oberflaeche=self.oberflaeche_fassung(),
                       einrichtungscode=self.einrichtungscode.ort if self.einrichtung_noetig and self.einrichtungscode.aktiv else None)

    def oberflaeche_fassung(self) -> str | None:
        """Fassung der gebauten Oberfläche (Meta `app-fassung` in index.html, beim Bau eingesetzt). Gegen sie vergleicht
        ein offener Tab seine eigene: so lädt er genau dann neu, wenn es wirklich eine neuere Oberfläche gibt, und
        ein vergessener Bau nach einer neuen Fassung führt nicht zu einem Band, das nie verschwindet."""
        datei = self.oberflaeche / "index.html" if self.oberflaeche else None
        try:
            stand = datei.stat().st_mtime if datei else None
        except OSError:
            return None
        if stand is None:
            return None
        if self._oberflaeche_gemerkt and self._oberflaeche_gemerkt[0] == stand:
            return self._oberflaeche_gemerkt[1]
        treffer = re.search(r'<meta name="app-fassung" content="([^"]+)"', datei.read_text(encoding="utf-8", errors="replace"))
        fassung = treffer.group(1) if treffer else None
        self._oberflaeche_gemerkt = (stand, fassung)
        return fassung

    def _einrichtungscode_pruefen(self, code: str) -> None:
        if not self.einrichtungscode.aktiv:
            raise HTTPException(status_code=403, detail="Die erste Einrichtung geht nur am Rechner der App selbst")
        ort = self.einrichtungscode.ort
        if not code.strip():
            raise HTTPException(status_code=403, detail=f"Von hier aus braucht die erste Einrichtung den Einrichtungscode; er steht "
                                                        f"am Rechner der App in {ort}")
        try:
            richtig = self.einrichtungscode.pruefen(code)
        except Gesperrt as g:
            raise HTTPException(status_code=429, detail=f"Zu viele falsche Codes; in {max(1, g.sekunden // 60)} Minuten wieder")
        if not richtig:
            raise HTTPException(status_code=403, detail=f"Der Einrichtungscode stimmt nicht; er steht am Rechner der App in {ort}")

    def _grund_router(self) -> APIRouter:
        router = APIRouter(prefix="/api/v1", tags=["app"])

        @router.get("/app", response_model=AppInfo)
        async def app_info() -> AppInfo:
            return self.info().model_copy(update={"auftraege_laufend": await self.auftraege.laufend()})

        @router.post("/einrichtung", response_model=AppInfo)
        async def einrichten(eingabe: Einrichtung, request: Request) -> AppInfo:
            """Erste Einrichtung, nur solange keine Kellerwolke eingetragen ist: vom Rechner der App selbst, von
            anderswo (Vorschaltdienst, Docker, anderes Gerät) nur mit dem Einrichtungscode aus der Datei am Rechner."""
            if not self.einrichtung_noetig:
                raise HTTPException(status_code=409, detail="Die App ist schon eingerichtet; Änderungen unter Einstellungen")
            if (request.client.host if request.client else "") not in LOKAL:
                self._einrichtungscode_pruefen(eingabe.einrichtungscode)
            ich, grund = await self._kellerwolke_probe(eingabe.kellerwolke_adresse, eingabe.kellerwolke_schluessel)
            if ich is None:
                raise HTTPException(status_code=422, detail=grund)
            await self.einstellungen.aendern({"kellerwolke_adresse": eingabe.kellerwolke_adresse.rstrip("/"),
                                              "kellerwolke_schluessel": eingabe.kellerwolke_schluessel})
            self.einrichtungscode.entfernen()
            await self.protokoll.eintragen("app.eingerichtet", f"Kellerwolke, Zweig {ich.zweig}", bezug_name=ich.konto)
            return self.info()

        @router.get("/verbindungen", response_model=list[Verbindung], dependencies=[self.pflicht])
        async def verbindungen() -> list[Verbindung]:
            return await self.verbindungen()

        @router.post("/leitstelle/einschaetzung", response_model=EinschaetzungSicht, dependencies=[self.mensch])
        async def einschaetzung(w: EinschaetzungsWunsch) -> EinschaetzungSicht:
            """Einschätzung der Leitstelle für einen Auftrag, ohne ihn einzureihen (für den Knopf "Wichtig")."""
            if self.leitstelle is None:
                raise HTTPException(status_code=409, detail="Leitstelle noch nicht eingerichtet")
            e = await self.leitstelle.einschaetzung(w.modell, alternativen=w.alternativen, faehigkeit=w.faehigkeit, wichtig=w.wichtig)
            return EinschaetzungSicht(einschaetzung=e, satz=e.satz, bestaetigen=self.einstellungen.stand.leitstelle_wichtig_bestaetigen)

        @router.get("/ich", response_model=Konto)
        async def ich(konto: Konto = self.pflicht) -> Konto:
            return konto

        @router.post("/adresse", response_model=AdresseEingabe, dependencies=[self.mensch])
        async def adresse_melden(eingabe: AdresseEingabe) -> AdresseEingabe:
            """Die Oberfläche meldet nach der Anmeldung, unter welcher Adresse Menschen die App öffnen (so, wie der
            Browser sie sieht, auch hinter einem Proxy). Eingetragen wird sie einmal, danach gilt die Einstellung;
            dorthin führt Öffnen aus der Kellerwolke."""
            if not self.einstellungen.stand.adresse:
                await self.einstellungen.aendern({"adresse": eingabe.adresse})
            return AdresseEingabe(adresse=self.einstellungen.stand.adresse)

        return router

    def fastapi(self) -> FastAPI:
        @asynccontextmanager
        async def lebenszyklus(_app: FastAPI):
            await self.starten()
            try:
                yield
            finally:
                await self.stoppen()

        doku = schnittstellen_doku(self.kennung)
        app = FastAPI(title=self.name, version=self.fassung, lifespan=lebenszyklus, docs_url="/docs" if doku else None,
                      redoc_url="/redoc" if doku else None, openapi_url="/openapi.json" if doku else None)
        app.include_router(self._grund_router())
        app.include_router(anmeldungs_router(self.anmeldung, protokoll=self.protokoll, cookie=self.inhalt_cookie,
                                         inhalt_pfade=self.inhalt_pfade))
        if self.abholer.angebote:
            app.include_router(anfragen_router(self.abholer, lambda: self.kellerwolke, self.mensch))
        if self.push is not None:
            from ..push import push_router
            app.include_router(push_router(self.push, self.mensch, self.name))
        for router in (auftrags_router(self.auftraege, abhaengigkeiten=[self.pflicht], wer=self.wer),
                       einstellungs_router(self.einstellungen, abhaengigkeiten=[self.mensch]),
                       protokoll_router(self.protokoll, abhaengigkeiten=[self.pflicht])):
            app.include_router(router)

        @app.get("/api/v1/schnittstelle", dependencies=[self.mensch], include_in_schema=False)
        async def schnittstelle() -> dict:
            """Das OpenAPI-Schema der App für die Seite Schnittstelle (WIKI-78): nur angemeldeten Menschen, denn ohne
            Anmeldung zeigt die App ihren Aufbau niemandem (anders als /openapi.json in der Entwicklung)."""
            return app.openapi()
        return app

    def oberflaeche_ausliefern(self, app: FastAPI, seiten: Iterable[str] = ()) -> None:
        """Die gebaute Oberfläche; zuletzt einbinden (fängt alle übrigen Pfade). Unbekannte Seiten bekommen index.html
        (die Oberfläche liest ihren Weg selbst); Pfade unter /api und fehlende Dateien (ein Weg mit Dateiendung, etwa
        /manifest.webmanifest) bekommen 404, damit der Browser nie eine Seite als Datei nimmt. `seiten`: Bereiche, deren
        Unterwege immer Seiten sind, auch mit Punkt am Ende (etwa /lesen/<buch>/function.array-map.php in Nachschlag,
        wo der Weg einen Pfad aus einem Buch trägt)."""
        wurzel = self.oberflaeche.resolve() if self.oberflaeche else None
        immer_seite = {s.strip("/") for s in seiten}

        @app.api_route("/{pfad:path}", methods=["GET", "HEAD"], include_in_schema=False)
        async def seite(pfad: str):
            if pfad.startswith("api/"):
                return JSONResponse({"detail": "Nicht gefunden"}, status_code=404)
            if wurzel is None or not (wurzel / "index.html").is_file():
                return JSONResponse({"meldung": f"{self.name}: Oberfläche nicht gebaut"})
            datei = (wurzel / pfad).resolve()
            if pfad and datei.is_file() and datei.is_relative_to(wurzel):
                kopf = {"Cache-Control": "public, max-age=31536000, immutable"} if pfad.startswith("assets/") \
                    else {"Cache-Control": "no-cache"}
                return FileResponse(datei, headers=kopf)
            if DATEIENDUNG.search(pfad.rsplit("/", 1)[-1]) and pfad.split("/", 1)[0] not in immer_seite:
                return JSONResponse({"detail": "Nicht gefunden"}, status_code=404)
            return FileResponse(wurzel / "index.html", headers={"Cache-Control": "no-cache"})
