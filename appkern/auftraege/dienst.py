"""Aufträge einer App: persistente Warteschlange mit Phasen, Fortschritt als Ereignisstrom, Abbruch, Wiederholen
und Fortsetzen nach einem Neustart.

Eine App meldet ihre Arten an (`Art`: Name, Phasen, Eingabemodell, die Arbeit selbst) und reiht Aufträge ein. Die
Arbeit bekommt einen `Kontext`: Eingabe, Fortschritt melden, Zwischenstand merken, Abbruch prüfen. Abgebrochen wird
gemeinsam, nie mit einer Uhr: die Arbeit fragt an ihren Haltepunkten `pruefen()`. Ein Neustart beendet keinen
Auftrag still: was lief, wird je Art fortgesetzt (Zwischenstand bleibt) oder als unterbrochen gezeigt; Wiederholen ist
dann ein Klick.

Fortschritt wird gedrosselt geschrieben (höchstens alle `DROSSEL_S`), ein Phasenwechsel immer.

Ein erwarteter, fachlicher Fehlschlag (die Quelle antwortet 404, die Datei passt nicht) ist ein `AuftragFehler`: der
Auftrag endet mit genau dieser Meldung, im Log steht eine Warnung ohne Spur. Jeder andere Fehler gilt als unerwartet und
steht mit seiner Spur im Log und im Auftrag.
"""

from __future__ import annotations

import asyncio
import json
import logging
import traceback
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel

from appkern.datenbank import Datenbank
from appkern.leitstelle.arbeit import LAUFENDE_ARBEIT
from appkern.protokoll import Protokoll

from .modelle import BEENDET, OFFEN, WIEDERHOLBAR, Angabe, Auftrag, Herkunft, Phase, Seite, Zahlen, Zustand

logger = logging.getLogger("appkern.auftraege")

DROSSEL_S = 0.25
SCHEMA = [
    """
    CREATE TABLE auftrag (
        id               TEXT PRIMARY KEY,
        art              TEXT NOT NULL,
        titel            TEXT NOT NULL,
        zustand          TEXT NOT NULL CHECK (zustand IN ('wartet','laeuft','fertig','fehler','abgebrochen','unterbrochen')),
        eingabe          TEXT NOT NULL,
        ergebnis         TEXT,
        fehler           TEXT,
        fehler_spur      TEXT,
        fortschritt      REAL,
        schritt          TEXT NOT NULL DEFAULT '',
        phase            TEXT,
        zwischenstand    TEXT NOT NULL DEFAULT '{}',
        abbruch          INTEGER NOT NULL DEFAULT 0,
        stapel           TEXT,
        wiederholung_von TEXT,
        erstellt_am      TEXT NOT NULL,
        begonnen_am      TEXT,
        beendet_am       TEXT
    );
    CREATE INDEX auftrag_zustand_idx ON auftrag (zustand, erstellt_am);
    CREATE INDEX auftrag_stapel_idx ON auftrag (stapel);
    """,
    # wer oder was einen Auftrag angestoßen hat (Konto, App, Zeitplan), in Worten; leer bei älteren
    "ALTER TABLE auftrag ADD COLUMN von TEXT NOT NULL DEFAULT ''",
    # woran ein Auftrag arbeitet (Regel der Art aus der Eingabe, etwa die Datei); leer: die Art nennt keinen (WIKI-73)
    """
    ALTER TABLE auftrag ADD COLUMN gegenstand TEXT NOT NULL DEFAULT '';
    CREATE INDEX auftrag_gegenstand_idx ON auftrag (art, gegenstand);
    """,
    # quittiert (KINO-121): ein beendeter Auftrag mit Fehler ist gesehen und erledigt; er bleibt in der Liste, zählt
    # aber nicht mehr als Fehler
    "ALTER TABLE auftrag ADD COLUMN quittiert_am TEXT",
]
Zurueckstellen = Callable[[Auftrag], str]


class AuftragAbgebrochen(Exception):
    """Wird von `Kontext.pruefen()` geworfen, wenn der Mensch abgebrochen hat."""


class AuftragFehler(Exception):
    """Erwarteter Fehlschlag der Arbeit mit einer Meldung für den Menschen, etwa `AuftragFehler("Die Seite gibt es
    nicht mehr (404)")`. Eine App leitet ihre fachlichen Fehler davon ab oder wirft ihn mit `from` über einen fremden."""


class UnbekannteArt(ValueError):
    pass


class NichtGefunden(LookupError):
    pass


class FalscherZustand(ValueError):
    pass


def _jetzt() -> str:
    return datetime.now(timezone.utc).isoformat()


Arbeit = Callable[["Kontext"], Awaitable[BaseModel | dict[str, Any] | None]]


@dataclass(frozen=True)
class Art:
    """Eine Art von Auftrag.

    `nach_neustart`: "fortsetzen" reiht einen beim Neustart laufenden Auftrag wieder ein (mit Zwischenstand),
    "anhalten" zeigt ihn als unterbrochen. `fortsetzbar`: Wiederholen übernimmt den Zwischenstand. `hoechstens`: so
    viele Aufträge dieser Art laufen höchstens nebeneinander (0: nur die Grenze aller Aufträge); so wartet etwa eine
    kurze Arbeit nicht hinter einer Reihe langer Aufträge einer anderen Art.
    """

    name: str
    titel: str
    arbeit: Arbeit
    eingabe: type[BaseModel] | None = None
    phasen: Sequence[Phase] = ()
    fortsetzbar: bool = False
    nach_neustart: Literal["fortsetzen", "anhalten"] = "anhalten"
    hoechstens: int = 0
    wiederholbar: bool = True
    """False für Aufträge, deren Arbeit von außen kommt (etwa ein Werkzeug, das seinen Stand meldet): Wiederholen
    hätte niemanden, der ihn weiterführt, die Oberfläche zeigt die Taste dann nicht (KINO-47)."""
    neustart_unschaedlich: bool = False
    teilfehler: Callable[[dict[str, Any]], list[str]] | None = None
    """Was im Ergebnis misslang (KINO-121), etwa einzelne Dateien eines Sammelauftrags: nennt die Regel etwas, endet der
    Auftrag als Fehler (mit Ergebnis), damit er zählt und sich fortsetzen lässt; leer: fertig."""
    neu_beginnen: dict[str, Any] | None = None
    """Änderungen der Eingabe für "Neu laden" (KINO-121): Wiederholen beginnt damit von vorn statt fortzusetzen, etwa
    `{"neu_laden": True}`; None: die Oberfläche bietet es nicht."""
    """True, wenn ein Neustart der App einem laufenden Auftrag dieser Art nicht schadet (etwa weil ein Werkzeug außen
    nach dem Neustart weitermeldet); er zählt dann nicht zu `laufend`, auf das das Ausrollen wartet (KINO-47)."""
    herkunft: Callable[[dict[str, Any]], Herkunft | None] | None = None
    """Woher ein Auftrag dieser Art kommt, aus seiner Eingabe (etwa der Artikel, der übersetzt wird); gilt auch für
    Aufträge, die schon erledigt sind."""
    beschreiben: Callable[[dict[str, Any], dict[str, Any] | None], list[Angabe]] | None = None
    """Eingabe und Ergebnis eines Auftrags dieser Art in Worten (Angaben mit Abschnitt, Titel und Text), für die Seite
    Aufträge; ohne Regel zeigt sie die Rohwerte. Gilt auch für Aufträge, die schon erledigt sind."""
    gegenstand: Callable[[dict[str, Any]], str] | None = None
    """Woran ein Auftrag dieser Art arbeitet, als Schlüssel aus der Eingabe (etwa die Datei, die er lädt). Mit ihm gibt
    es nie zwei offene Aufträge am selben Gegenstand: Einreihen und Wiederholen liefern dann den offenen. Ein fertiger
    nimmt die älteren, die damit erledigt sind (Fehler, abgebrochen, unterbrochen), aus der Liste; solange ein anderer
    offen ist, nennt ein beendeter ihn als `uebernommen_von` (WIKI-73)."""


@dataclass
class Kontext:
    """Was die Arbeit eines Auftrags in der Hand hat."""

    auftrag_id: str
    eingabe: Any                                   # das Eingabemodell der Art, sonst ein dict
    zwischenstand: dict[str, Any]
    _dienst: Auftraege = field(repr=False)
    _abbruch: asyncio.Event = field(repr=False)
    _zuletzt: float = 0.0

    @property
    def abbruch_gewuenscht(self) -> bool:
        return self._abbruch.is_set()

    async def pruefen(self) -> None:
        """Haltepunkt: wirft `AuftragAbgebrochen`, wenn abgebrochen wurde."""
        if self._abbruch.is_set():
            raise AuftragAbgebrochen()

    async def fortschritt(self, anteil: float | None, schritt: str = "", phase: str | None = None) -> None:
        jetzt = asyncio.get_running_loop().time()
        if phase is None and jetzt - self._zuletzt < DROSSEL_S:
            return
        self._zuletzt = jetzt
        await self._dienst._fortschritt(self.auftrag_id, anteil, schritt, phase)

    async def merken(self, **werte: Any) -> None:
        """Zwischenstand ergänzen und sofort sichern (JSON-fähige Werte); Grundlage fürs Fortsetzen."""
        self.zwischenstand.update(werte)
        await self._dienst._zwischenstand(self.auftrag_id, self.zwischenstand)


class Auftraege:
    def __init__(self, db: Datenbank, arten: Sequence[Art], *, gleichzeitig: int = 1, aufbewahren_tage: int = 30,
                 protokoll: Protokoll | None = None) -> None:
        """`protokoll`: jedes Ende eines Auftrags (fertig, Fehler, abgebrochen, unterbrochen) wird eingetragen."""
        self.db = db
        self.protokoll = protokoll
        self.arten = {a.name: a for a in arten}
        self.gleichzeitig = max(1, gleichzeitig)
        self.aufbewahren_tage = aufbewahren_tage
        self._laufend: dict[str, tuple[asyncio.Task, asyncio.Event]] = {}
        self._wecker = asyncio.Event()
        self._schleife: asyncio.Task | None = None
        self._hoerer: set[asyncio.Queue[Auftrag]] = set()
        self._zurueckstellen: Zurueckstellen = lambda _a: ""
        self.gestartet = asyncio.Event()   # Schema steht, Neustart aufgeräumt (Begleiter starten früher und warten darauf)

    def zurueckstellen_wenn(self, regel: Zurueckstellen) -> None:
        """Die App hält wartende Aufträge zurück, solange `regel(auftrag)` einen Grund nennt (etwa: ihr Betrieb ist
        angehalten, und der Auftrag kam vom Zeitplan). Sie bleiben wartend, beginnen nicht und tragen den Grund in
        `zurueckgestellt`; kein Fehlschlag. Fällt der Grund weg, ruft die App `wecken()`. Die Regel muss schnell sein
        und darf nicht warten (sie läuft beim Nehmen jedes Auftrags)."""
        self._zurueckstellen = regel

    def wecken(self) -> None:
        """Wartende neu prüfen, etwa wenn ein Grund zum Zurückstellen weggefallen ist."""
        self._wecker.set()

    def anmelden(self, *arten: Art) -> None:
        """Arten nachträglich anmelden (vor `starten`), etwa wenn ihre Arbeit das fertige Gerüst der App braucht."""
        for a in arten:
            self.arten[a.name] = a

    # --- Lebenszyklus ------------------------------------------------------------------------------------------

    async def starten(self) -> None:
        """Im Lebenszyklus der App: Schema, Aufräumen nach einem Neustart, dann die Schleife."""
        await self.db.einrichten("auftraege", SCHEMA)
        await self._gegenstaende_nachtragen()
        for zeile in await self.db.zeilen("SELECT id, art FROM auftrag WHERE zustand='laeuft'"):
            art = self.arten.get(zeile["art"])
            if art and art.nach_neustart == "fortsetzen":
                await self.db.ausfuehren("UPDATE auftrag SET zustand='wartet', schritt='Nach Neustart fortgesetzt', "
                                         "abbruch=0 WHERE id=?", (zeile["id"],))
            else:
                await self.db.ausfuehren("UPDATE auftrag SET zustand='unterbrochen', fehler=?, beendet_am=? WHERE id=?",
                                         ("Durch einen Neustart unterbrochen", _jetzt(), zeile["id"]))
                await self._eintragen(await self.holen(zeile["id"]))
        self._schleife = asyncio.create_task(self._takt(), name="auftraege")
        self.gestartet.set()

    async def stoppen(self) -> None:
        """Beim Herunterfahren: die Schleife endet; laufende Arbeit wird beendet und gilt beim nächsten Start als
        unterbrochen (oder wird fortgesetzt)."""
        self.gestartet.clear()
        if self._schleife:
            self._schleife.cancel()
            await asyncio.gather(self._schleife, return_exceptions=True)
            self._schleife = None
        aufgaben = [t for t, _ in self._laufend.values()]
        for t in aufgaben:
            t.cancel()
        await asyncio.gather(*aufgaben, return_exceptions=True)

    # --- Für die App ---------------------------------------------------------------------------------------------

    async def einreihen(self, art: str, eingabe: BaseModel | dict[str, Any] | None = None, *, titel: str = "",
                        stapel: str | None = None, von: str = "") -> Auftrag:
        """`von`: wer oder was den Auftrag anstößt, in Worten (der Name des Kontos, die App, "Zeitplan"); die Oberfläche
        zeigt es statt eines pauschalen "von dir"."""
        a = self.arten.get(art)
        if a is None:
            raise UnbekannteArt(f"Unbekannte Art: {art}")
        daten = self._eingabe_json(a, eingabe)
        gegenstand = self._gegenstand(a, daten)
        if offen := await self._offener_am(art, gegenstand):
            return offen                                   # schon in Arbeit: kein zweiter am selben Gegenstand
        auftrag_id = str(uuid.uuid4())
        await self.db.ausfuehren(
            "INSERT INTO auftrag (id, art, titel, zustand, eingabe, stapel, erstellt_am, von, gegenstand) VALUES (?,?,?,?,?,?,?,?,?)",
            (auftrag_id, art, titel or a.titel, "wartet", json.dumps(daten, ensure_ascii=False), stapel, _jetzt(), von,
             gegenstand))
        auftrag = await self.holen(auftrag_id)
        self._melden(auftrag)
        self._wecker.set()
        return auftrag

    @staticmethod
    def _eingabe_json(art: Art, eingabe: BaseModel | dict[str, Any] | None) -> dict[str, Any]:
        if art.eingabe is not None:
            modell = eingabe if isinstance(eingabe, art.eingabe) else art.eingabe.model_validate(eingabe or {})
            return modell.model_dump(mode="json")
        if isinstance(eingabe, BaseModel):
            return eingabe.model_dump(mode="json")
        return dict(eingabe or {})

    async def laufend(self) -> int:
        """Wie viele Aufträge gerade arbeiten, die ein Neustart unterbrechen würde (ohne Arten mit
        `neustart_unschaedlich`)."""
        ohne = [n for n, a in self.arten.items() if a.neustart_unschaedlich]
        sql = "SELECT COUNT(*) AS n FROM auftrag WHERE zustand = 'laeuft'"
        if ohne:
            sql += f" AND art NOT IN ({','.join('?' * len(ohne))})"
        zeile = await self.db.zeile(sql, tuple(ohne))
        return int(zeile["n"]) if zeile else 0

    async def zahlen(self) -> Zahlen:
        """Wie viele Aufträge in jedem Zustand sind, in einer Abfrage."""
        zeilen = await self.db.zeilen("SELECT zustand, count(*) AS n FROM auftrag WHERE quittiert_am IS NULL OR zustand != 'fehler' "
                                      "GROUP BY zustand")          # quittierte Fehler zählen nicht (KINO-121)
        return Zahlen(**{z["zustand"]: z["n"] for z in zeilen})

    async def holen(self, auftrag_id: str) -> Auftrag:
        zeile = await self.db.zeile("SELECT * FROM auftrag WHERE id=?", (auftrag_id,))
        if zeile is None:
            raise NichtGefunden(f"Auftrag {auftrag_id} nicht gefunden")
        return self._als_auftrag(zeile, offen=await self._offene_gegenstaende())

    async def liste(self, *, zustand: Sequence[Zustand] = (), art: str | None = None, stapel: str | None = None,
                    suche: str | None = None, grenze: int = 50, versatz: int = 0) -> Seite:
        """Neueste zuerst, seitenweise; `suche` im Titel."""
        bedingungen, werte = [], []
        if suche:
            bedingungen.append("titel LIKE ? ESCAPE '\\'")
            werte.append("%" + suche.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if zustand:
            bedingungen.append(f"zustand IN ({','.join('?' * len(zustand))})")
            werte += list(zustand)
        if art:
            bedingungen.append("art=?")
            werte.append(art)
        if stapel:
            bedingungen.append("stapel=?")
            werte.append(stapel)
        wo = f"WHERE {' AND '.join(bedingungen)}" if bedingungen else ""
        gesamt = (await self.db.zeile(f"SELECT count(*) AS n FROM auftrag {wo}", werte))["n"]
        zeilen = await self.db.zeilen(f"SELECT * FROM auftrag {wo} ORDER BY erstellt_am DESC, id LIMIT ? OFFSET ?",
                                      [*werte, max(1, min(grenze, 500)), max(0, versatz)])
        offen = await self._offene_gegenstaende()
        return Seite(eintraege=[self._als_auftrag(z, offen=offen) for z in zeilen], gesamt=gesamt)

    async def abbrechen(self, auftrag_id: str) -> Auftrag:
        """Wartend: sofort abgebrochen. Laufend: die Arbeit hört am nächsten Haltepunkt auf."""
        auftrag = await self.holen(auftrag_id)
        if auftrag.zustand == "wartet":
            await self.db.ausfuehren("UPDATE auftrag SET zustand='abgebrochen', beendet_am=? WHERE id=? AND zustand='wartet'",
                                     (_jetzt(), auftrag_id))
        elif auftrag.zustand == "laeuft":
            await self.db.ausfuehren("UPDATE auftrag SET abbruch=1, schritt='Wird abgebrochen' WHERE id=?", (auftrag_id,))
            laufend = self._laufend.get(auftrag_id)
            if laufend:
                laufend[1].set()
        else:
            raise FalscherZustand(f"Ein Auftrag im Zustand {auftrag.zustand} lässt sich nicht abbrechen")
        vorher = auftrag.zustand
        auftrag = await self.holen(auftrag_id)
        self._melden(auftrag)
        if vorher == "wartet":
            await self._eintragen(auftrag)
        return auftrag

    async def wiederholen(self, auftrag_id: str, aenderungen: dict[str, Any] | None = None, *, von: str | None = None) -> Auftrag:
        """Neuer Auftrag mit derselben Eingabe; bei fortsetzbaren Arten mit dem Zwischenstand des alten. `aenderungen`
        ersetzen einzelne Felder der Eingabe (etwa eine Adresse, die sich seitdem geändert hat), geprüft wie beim
        Einreihen. `von`: wer wiederholt; ohne Angabe gilt, wer den alten angestoßen hat."""
        alt = await self.db.zeile("SELECT * FROM auftrag WHERE id=?", (auftrag_id,))
        if alt is None:
            raise NichtGefunden(f"Auftrag {auftrag_id} nicht gefunden")
        if alt["zustand"] not in WIEDERHOLBAR:
            raise FalscherZustand(f"Ein Auftrag im Zustand {alt['zustand']} lässt sich nicht wiederholen")
        art = self.arten.get(alt["art"])
        if art is None:
            raise UnbekannteArt(f"Unbekannte Art: {alt['art']}")
        if not art.wiederholbar:
            raise FalscherZustand(f"Aufträge der Art {art.titel} lassen sich nicht wiederholen; sie kommen von außen")
        neu_id = str(uuid.uuid4())
        zwischen = alt["zwischenstand"] if art.fortsetzbar else "{}"
        eingabe = alt["eingabe"]
        if aenderungen:
            eingabe = json.dumps(self._eingabe_json(art, {**json.loads(eingabe or "{}"), **aenderungen}), ensure_ascii=False)
        gegenstand = self._gegenstand(art, json.loads(eingabe or "{}"))
        if offen := await self._offener_am(alt["art"], gegenstand):
            return offen                                   # ein anderer hat ihn schon übernommen
        await self.db.ausfuehren(
            "INSERT INTO auftrag (id, art, titel, zustand, eingabe, zwischenstand, stapel, wiederholung_von, erstellt_am, von, "
            "gegenstand) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (neu_id, alt["art"], alt["titel"], "wartet", eingabe, zwischen, alt["stapel"], auftrag_id, _jetzt(),
             alt["von"] if von is None else von, gegenstand))
        auftrag = await self.holen(neu_id)
        self._melden(auftrag)
        self._wecker.set()
        return auftrag

    async def quittieren(self, auftrag_id: str | None = None) -> int:
        """Einen beendeten Auftrag mit Fehler (oder ohne Kennung alle) als erledigt vermerken (KINO-121): er bleibt in der
        Liste, blass, und zählt nicht mehr als Fehler. Liefert, wie viele es traf."""
        beendet = "zustand IN ('fehler','abgebrochen','unterbrochen') AND quittiert_am IS NULL"
        if auftrag_id:
            n = await self.db.ausfuehren(f"UPDATE auftrag SET quittiert_am=? WHERE id=? AND {beendet}", (_jetzt(), auftrag_id))
            if n:
                self._melden(await self.holen(auftrag_id))
            return n
        return await self.db.ausfuehren(f"UPDATE auftrag SET quittiert_am=? WHERE {beendet}", (_jetzt(),))

    async def entfernen(self, auftrag_id: str) -> None:
        """Einen beendeten Auftrag aus der Liste nehmen (die Ergebnisse der App bleiben, wo sie sind)."""
        auftrag = await self.holen(auftrag_id)
        if auftrag.zustand in OFFEN:
            raise FalscherZustand("Offene Aufträge erst abbrechen")
        await self.db.ausfuehren("DELETE FROM auftrag WHERE id=?", (auftrag_id,))

    async def aufraeumen(self) -> int:
        """Beendete Aufträge, älter als `aufbewahren_tage`, aus der Liste nehmen (tägliche Pflege)."""
        return await self.beendete_entfernen(aelter_als_tage=self.aufbewahren_tage)

    @staticmethod
    def _beendete_bedingung(zustaende: Sequence[Zustand], aelter_als_tage: int | None) -> tuple[str, list[Any]]:
        gewaehlt = [z for z in (zustaende or BEENDET) if z in BEENDET]   # offene nie
        sql, werte = f"zustand IN ({','.join('?' * len(gewaehlt))})", list(gewaehlt)
        if aelter_als_tage is not None:
            sql += " AND coalesce(beendet_am, erstellt_am) < ?"
            werte.append((datetime.now(timezone.utc) - timedelta(days=aelter_als_tage)).isoformat())
        return sql, werte

    async def beendete_zaehlen(self, *, zustaende: Sequence[Zustand] = (), aelter_als_tage: int | None = None) -> int:
        """Vorschau zum Aufräumen (KINO-40): so viele beendete Aufträge träfe `beendete_entfernen`."""
        sql, werte = self._beendete_bedingung(zustaende, aelter_als_tage)
        zeile = await self.db.zeile(f"SELECT count(*) AS n FROM auftrag WHERE {sql}", tuple(werte))
        return int(zeile["n"]) if zeile else 0

    async def beendete_entfernen(self, *, zustaende: Sequence[Zustand] = (), aelter_als_tage: int | None = None) -> int:
        """Beendete Aufträge (fertig, Fehler, abgebrochen, unterbrochen oder eine Auswahl davon), wahlweise nur ältere,
        aus der Liste nehmen; offene bleiben immer. Die Ergebnisse der App bleiben, wo sie sind."""
        sql, werte = self._beendete_bedingung(zustaende, aelter_als_tage)
        return await self.db.ausfuehren(f"DELETE FROM auftrag WHERE {sql}", tuple(werte))

    async def ereignisse(self, herzschlag_s: float | None = None) -> AsyncIterator[Auftrag | None]:
        """Jeder neue Stand eines Auftrags. Zuerst die offenen, dann alles, was geschieht. Mit `herzschlag_s` kommt
        nach so langer Stille ein `None` (etwa für eine Lebenszeile im Ereignisstrom). Ein zu langsamer Leser
        verliert Zwischenstände, nie den Endstand (der kommt mit dem nächsten Abruf)."""
        schlange: asyncio.Queue[Auftrag] = asyncio.Queue(maxsize=256)
        self._hoerer.add(schlange)
        try:
            for a in (await self.liste(zustand=OFFEN, grenze=500)).eintraege:
                yield a
            while True:
                try:
                    yield await asyncio.wait_for(schlange.get(), herzschlag_s)
                except TimeoutError:
                    yield None
        finally:
            self._hoerer.discard(schlange)

    # --- Innen ---------------------------------------------------------------------------------------------------

    def _melden(self, auftrag: Auftrag) -> None:
        for s in list(self._hoerer):
            try:
                s.put_nowait(auftrag)
            except asyncio.QueueFull:
                pass

    def _grund(self, z: dict[str, Any]) -> str:
        """Warum ein wartender Auftrag zurückgestellt ist (Regel der App); leer: darf beginnen."""
        try:
            return self._zurueckstellen(self._als_auftrag(z, mit_grund=False)) or ""
        except Exception:  # noqa: BLE001 - eine Regel der App darf das Nehmen nie anhalten
            logger.exception("Regel zum Zurückstellen")
            return ""

    @staticmethod
    def _herkunft(art: Art | None, eingabe: dict[str, Any]) -> Herkunft | None:
        if art is None or art.herkunft is None:
            return None
        try:
            return art.herkunft(eingabe)
        except Exception:  # noqa: BLE001 - eine Regel der App darf die Liste nie anhalten
            logger.exception("Herkunft eines Auftrags (%s)", art.name)
            return None

    @staticmethod
    def _angaben(art: Art | None, eingabe: dict[str, Any], ergebnis: dict[str, Any] | None) -> list[Angabe]:
        if art is None or art.beschreiben is None:
            return []
        try:
            return list(art.beschreiben(eingabe, ergebnis))
        except Exception:  # noqa: BLE001 - eine Regel der App darf die Liste nie anhalten
            logger.exception("Beschreibung eines Auftrags (%s)", art.name)
            return []

    # ----- Gegenstand (WIKI-73) ----------------------------------------------------------------------------------------

    @staticmethod
    def _gegenstand(art: Art | None, eingabe: dict[str, Any]) -> str:
        if art is None or art.gegenstand is None:
            return ""
        try:
            return str(art.gegenstand(eingabe) or "")
        except Exception:  # noqa: BLE001 - eine Regel der App darf keinen Auftrag aufhalten
            logger.exception("Gegenstand eines Auftrags (%s)", art.name)
            return ""

    async def _offener_am(self, art: str, gegenstand: str) -> Auftrag | None:
        """Der offene Auftrag dieser Art am Gegenstand, wenn es einen gibt (laufend vor wartend)."""
        if not gegenstand:
            return None
        z = await self.db.zeile("SELECT id FROM auftrag WHERE art=? AND gegenstand=? AND zustand IN ('wartet','laeuft') "
                                "ORDER BY zustand='laeuft' DESC, erstellt_am LIMIT 1", (art, gegenstand))
        return await self.holen(z["id"]) if z else None

    async def _offene_gegenstaende(self) -> dict[tuple[str, str], str]:
        """(Art, Gegenstand) -> ein offener Auftrag daran; für `uebernommen_von` in einer Abfrage je Liste."""
        return {(z["art"], z["gegenstand"]): z["id"] for z in await self.db.zeilen(
            "SELECT art, gegenstand, id FROM auftrag WHERE gegenstand != '' AND zustand IN ('wartet','laeuft')")}

    async def _gegenstaende_nachtragen(self) -> None:
        """Aufträge aus der Zeit, bevor ihre Art einen Gegenstand nannte, bekommen ihn beim Start."""
        for name, art in self.arten.items():
            if art.gegenstand is None:
                continue
            for z in await self.db.zeilen("SELECT id, eingabe FROM auftrag WHERE art=? AND gegenstand=''", (name,)):
                if g := self._gegenstand(art, json.loads(z["eingabe"])):
                    await self.db.ausfuehren("UPDATE auftrag SET gegenstand=? WHERE id=?", (g, z["id"]))

    async def _erledigte_abraeumen(self, auftrag: Auftrag, gegenstand: str) -> None:
        """Ein fertiger Auftrag nimmt die beendeten ohne Erfolg am selben Gegenstand aus der Liste; das Protokoll
        vermerkt es, damit nichts still verschwindet."""
        if not gegenstand:
            return
        alte = await self.db.zeilen("SELECT id, titel, zustand FROM auftrag WHERE art=? AND gegenstand=? AND id != ? "
                                    "AND zustand IN ('fehler','abgebrochen','unterbrochen')", (auftrag.art, gegenstand, auftrag.id))
        if not alte:
            return
        await self.db.ausfuehren(f"DELETE FROM auftrag WHERE id IN ({','.join('?' * len(alte))})", [z["id"] for z in alte])
        if self.protokoll is not None:
            await self.protokoll.eintragen(
                "auftrag.abgeraeumt", f"{len(alte)} ältere Aufträge am selben Gegenstand ({gegenstand}) sind damit erledigt "
                f"und aus der Liste: " + ", ".join(f"{z['titel']} ({z['zustand']})" for z in alte),
                stufe="info", bezug_art="auftrag", bezug_id=auftrag.id, bezug_name=auftrag.titel, daten={"art": auftrag.art})

    def _als_auftrag(self, z: dict[str, Any], *, mit_grund: bool = True,
                     offen: dict[tuple[str, str], str] | None = None) -> Auftrag:
        art = self.arten.get(z["art"])
        zurueck = self._grund(z) if mit_grund and z["zustand"] == "wartet" else ""
        eingabe = json.loads(z["eingabe"])
        ergebnis = json.loads(z["ergebnis"]) if z["ergebnis"] else None
        gegenstand = z.get("gegenstand") or ""
        uebernommen = (offen or {}).get((z["art"], gegenstand)) if gegenstand and z["zustand"] not in OFFEN else None
        return Auftrag(
            id=z["id"], art=z["art"], titel=z["titel"], zustand=z["zustand"], eingabe=eingabe,
            ergebnis=ergebnis, fehler=z["fehler"],
            fortschritt=z["fortschritt"], schritt=z["schritt"], phase=z["phase"],
            phasen=list(art.phasen) if art else [], abbruch_gewuenscht=bool(z["abbruch"]),
            fortsetzbar=bool(art and art.fortsetzbar), wiederholbar=bool(art is None or art.wiederholbar), stapel=z["stapel"], wiederholung_von=z["wiederholung_von"],
            neu_beginnbar=bool(art and art.neu_beginnen is not None), quittiert=bool(z.get("quittiert_am")),
            erstellt_am=z["erstellt_am"], begonnen_am=z["begonnen_am"], beendet_am=z["beendet_am"], von=z.get("von") or "",
            zurueckgestellt=zurueck, herkunft=self._herkunft(art, eingabe), uebernommen_von=uebernommen,
            angaben=self._angaben(art, eingabe, ergebnis))

    async def _fortschritt(self, auftrag_id: str, anteil: float | None, schritt: str, phase: str | None) -> None:
        anteil = None if anteil is None else min(1.0, max(0.0, anteil))
        if phase is None:
            await self.db.ausfuehren("UPDATE auftrag SET fortschritt=?, schritt=? WHERE id=?", (anteil, schritt, auftrag_id))
        else:
            await self.db.ausfuehren("UPDATE auftrag SET fortschritt=?, schritt=?, phase=? WHERE id=?",
                                     (anteil, schritt, phase, auftrag_id))
        self._melden(await self.holen(auftrag_id))

    async def _zwischenstand(self, auftrag_id: str, stand: dict[str, Any]) -> None:
        await self.db.ausfuehren("UPDATE auftrag SET zwischenstand=? WHERE id=?",
                                 (json.dumps(stand, ensure_ascii=False), auftrag_id))

    async def _nehmen(self) -> dict[str, Any] | None:
        """Den ältesten wartenden Auftrag atomar übernehmen, der nicht zurückgestellt ist und dessen Art noch Platz hat."""

        def arbeit(v):
            laufen = {z["art"]: z["n"] for z in v.execute("SELECT art, count(*) AS n FROM auftrag WHERE zustand='laeuft' "
                                                           "GROUP BY art").fetchall()}
            for z in v.execute("SELECT * FROM auftrag WHERE zustand='wartet' ORDER BY erstellt_am, id").fetchall():
                art = self.arten.get(z["art"])
                if art and art.hoechstens and laufen.get(z["art"], 0) >= art.hoechstens:
                    continue
                if self._grund(dict(z)):
                    continue
                v.execute("UPDATE auftrag SET zustand='laeuft', begonnen_am=coalesce(begonnen_am, ?) WHERE id=?",
                          (_jetzt(), z["id"]))
                return dict(z) | {"zustand": "laeuft"}
            return None

        return await self.db.transaktion(arbeit)

    async def _takt(self) -> None:
        while True:
            # Erst den Wecker zurücksetzen, dann nehmen: wer während des Nehmens einreiht, weckt die nächste Runde.
            self._wecker.clear()
            while len(self._laufend) < self.gleichzeitig:
                zeile = await self._nehmen()
                if zeile is None:
                    break
                abbruch = asyncio.Event()
                aufgabe = asyncio.create_task(self._ausfuehren(zeile, abbruch), name=f"auftrag-{zeile['id'][:8]}")
                self._laufend[zeile["id"]] = (aufgabe, abbruch)
            await self._wecker.wait()

    async def _ausfuehren(self, zeile: dict[str, Any], abbruch: asyncio.Event) -> None:
        auftrag_id = zeile["id"]
        try:
            self._melden(await self.holen(auftrag_id))
            art = self.arten.get(zeile["art"])
            if art is None:
                await self._beenden(auftrag_id, "fehler", fehler=f"Unbekannte Art: {zeile['art']}")
                return
            eingabe = json.loads(zeile["eingabe"])
            kontext = Kontext(auftrag_id=auftrag_id, eingabe=art.eingabe.model_validate(eingabe) if art.eingabe else eingabe,
                              zwischenstand=json.loads(zeile["zwischenstand"] or "{}"), _dienst=self, _abbruch=abbruch)
            LAUFENDE_ARBEIT.set(auftrag_id)    # eigene Aufgabe je Auftrag: gilt für ihn und alles, was er startet
            try:
                ergebnis = await art.arbeit(kontext)
            except AuftragAbgebrochen:
                await self._beenden(auftrag_id, "abgebrochen")
            except asyncio.CancelledError:
                raise
            except AuftragFehler as f:
                meldung = str(f).strip() or type(f).__name__
                logger.warning("Auftrag %s (%s) fehlgeschlagen: %s", auftrag_id[:8], zeile["art"], meldung)
                await self._beenden(auftrag_id, "fehler", fehler=meldung)
            except Exception as f:  # noqa: BLE001 - jeder Fehler der Arbeit gehört in den Auftrag, nie ins Leere
                meldung = f"{type(f).__name__}: {f}".strip().rstrip(":").strip() or type(f).__name__
                logger.exception("Auftrag %s (%s) fehlgeschlagen", auftrag_id[:8], zeile["art"])
                await self._beenden(auftrag_id, "fehler", fehler=meldung, spur=traceback.format_exc()[-2000:])
            else:
                daten = ergebnis.model_dump(mode="json") if isinstance(ergebnis, BaseModel) else ergebnis
                misslungen = art.teilfehler(daten or {}) if art.teilfehler else []
                if misslungen:                             # KINO-121: zählt als Fehler, lässt sich fortsetzen
                    await self._beenden(auftrag_id, "fehler", ergebnis=daten, fehler="; ".join(misslungen))
                else:
                    await self._beenden(auftrag_id, "fertig", ergebnis=daten)
        finally:
            self._laufend.pop(auftrag_id, None)
            self._wecker.set()

    async def _beenden(self, auftrag_id: str, zustand: Zustand, *, ergebnis: dict[str, Any] | None = None,
                       fehler: str | None = None, spur: str | None = None) -> None:
        fertig = zustand == "fertig"
        await self.db.ausfuehren(
            "UPDATE auftrag SET zustand=?, ergebnis=?, fehler=?, fehler_spur=?, beendet_am=?, "
            "fortschritt=CASE WHEN ? THEN 1.0 ELSE fortschritt END, schritt=CASE WHEN ? THEN '' ELSE schritt END WHERE id=?",
            (zustand, json.dumps(ergebnis, ensure_ascii=False) if ergebnis is not None else None, fehler, spur, _jetzt(),
             fertig, fertig, auftrag_id))
        auftrag = await self.holen(auftrag_id)
        self._melden(auftrag)
        await self._eintragen(auftrag)
        if fertig:
            z = await self.db.zeile("SELECT gegenstand FROM auftrag WHERE id=?", (auftrag_id,))
            await self._erledigte_abraeumen(auftrag, z["gegenstand"] if z else "")

    async def _eintragen(self, auftrag: Auftrag) -> None:
        if self.protokoll is None:
            return
        await self.protokoll.eintragen(
            f"auftrag.{auftrag.zustand}", auftrag.fehler or "",
            stufe="fehler" if auftrag.zustand == "fehler" else ("warnung" if auftrag.zustand != "fertig" else "info"),
            bezug_art="auftrag", bezug_id=auftrag.id, bezug_name=auftrag.titel, daten={"art": auftrag.art})
