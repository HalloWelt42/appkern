"""Zugang einer App zur Kellerwolke: Ablage-Schnittstelle mit App-Schlüssel (Bearer).

Inhalte gehen immer stückweise: Hochladen aus einer Datei oder einem Strom ohne Gesamtpuffer, Lesen als Strom oder
direkt in eine Datei (erst vollständig, dann an ihren Platz). Überschreiben nur mit dem zuletzt gelesenen Stand
(`stand` = ETag des Knotens); so gewinnt von zwei gleichzeitigen Schreibern genau einer, der andere bekommt
`StandVeraltet`. Änderungen unter einem Ordner kommen als Ereignisstrom; `beobachten` verbindet sich nach einem
Abbruch selbst neu und setzt am letzten Stand fort.

Der Schlüssel erscheint nie in Ausgaben (auch nicht in `repr`).
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from .fehler import KellerwolkeFehler, Konflikt, NichtErreichbar, NichtGefunden, StandVeraltet, fehler_aus
from .modelle import (
    Aenderungen, Aktion, Anfrage, AppZugang, AnfrageNeu, Herkunft, Ich, ImPapierkorb, Knoten, Speicher, Sperre, Text, Treffer, Version,
    WahlSeite,
)

# Was als Inhalt geschrieben werden kann.
Inhalt = bytes | Path | AsyncIterable[bytes]

_STUECK = 1024 * 1024
_SEITE = 500
TEIL = 64 * 1024 * 1024
"""Größe eines Teils beim fortsetzbaren Hochladen: ein Abbruch kostet höchstens so viel."""


def pfad_aus(*teile: str) -> str:
    """Pfad aus Teilen, ohne leere Teile und ohne Ausbruch ("." oder ".."); Schrägstriche in Teilen trennen weiter."""
    sauber: list[str] = []
    for teil in teile:
        for stueck in str(teil).split("/"):
            stueck = stueck.strip()
            if not stueck:
                continue
            if stueck in (".", ".."):
                raise ValueError(f"Unerlaubter Pfadteil: {stueck!r}")
            sauber.append(stueck)
    if not sauber:
        raise ValueError("Leerer Pfad")
    return "/".join(sauber)


async def _aus_datei(pfad: Path, stueck: int) -> AsyncIterator[bytes]:
    with open(pfad, "rb") as datei:
        while True:
            daten = await asyncio.to_thread(datei.read, stueck)
            if not daten:
                return
            yield daten


def _teil_lesen(pfad: Path, ab: int, anzahl: int) -> bytes:
    with open(pfad, "rb") as datei:
        datei.seek(ab)
        return datei.read(anzahl)


def _meldung(antwort: httpx.Response) -> str:
    try:
        detail = antwort.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, str):
        return detail
    return antwort.text[:300] or antwort.reason_phrase


GEDULD_S = 900.0
"""So lange wartet ein Aufruf auf eine nicht erreichbare Kellerwolke (ein Neustart des Rechners dauert wenige Minuten).
Tests setzen APPKERN_KELLERWOLKE_GEDULD_S=0 (über appkern.testen), damit eine fehlende Kellerwolke sofort auffällt."""
WARTEN_S = 5.0
VERSUCHE_MIN = 3
"""So oft setzt `hochladen` nach Unterbrechungen ohne Fortschritt mindestens neu an, auch bei kurzer Geduld."""
log = logging.getLogger("appkern.kellerwolke")


def _nicht_erreichbar(f: httpx.TransportError) -> NichtErreichbar:
    """Mit der Art des Abbruchs: viele Fehler von httpx haben keinen Text, ohne Art bliebe die Meldung leer."""
    return NichtErreichbar(f"Kellerwolke nicht erreichbar ({type(f).__name__}){f': {f}' if str(f) else ''}")


def _wiederholbar(f: httpx.TransportError, methode: str, weiter: dict[str, Any]) -> bool:
    inhalt = weiter.get("content")
    if inhalt is not None and not isinstance(inhalt, (bytes, str)):
        return False                       # ein Strom ist schon gelesen und lässt sich nicht noch einmal senden
    if isinstance(f, (httpx.ConnectError, httpx.ConnectTimeout)):
        return True                        # die Anfrage hat die Kellerwolke nie erreicht
    return methode in ("GET", "HEAD") and isinstance(f, (httpx.ReadError, httpx.RemoteProtocolError))


def _antwort_wiederholbar(antwort: httpx.Response, methode: str, weiter: dict[str, Any]) -> bool:
    """Die Kellerwolke startet neu oder ihr Speicher ist kurz weg (KINO-217: 14 Archive scheiterten an einem kurzen
    "Bad Gateway"). 502 heißt, der Vorbau erreichte sie nicht, 503, sie nahm nichts an: beides lässt sich wiederholen,
    solange der Inhalt kein schon gelesener Strom ist. 504 (Frist abgelaufen, vielleicht doch ausgeführt) nur beim Lesen."""
    inhalt = weiter.get("content")
    if inhalt is not None and not isinstance(inhalt, (bytes, str)):
        return False
    if antwort.status_code in (502, 503):
        return True
    return antwort.status_code == 504 and methode in ("GET", "HEAD")


class Kellerwolke:
    def __init__(self, adresse: str, schluessel: str, *, client: httpx.AsyncClient | None = None,
                 stueck: int = _STUECK, geduld_s: float | None = None) -> None:
        self.adresse = adresse.rstrip("/")
        self._basis = f"{self.adresse}/api/v1/ablage"
        self._uploads = f"{self.adresse}/api/v1/uploads"
        self._kopf = {"Authorization": f"Bearer {schluessel}"}
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=300.0))
        self._eigener_client = client is None
        self._stueck = stueck
        self._geduld_s = geduld_s if geduld_s is not None else float(os.environ.get("APPKERN_KELLERWOLKE_GEDULD_S", GEDULD_S))

    def __repr__(self) -> str:
        return f"Kellerwolke({self.adresse!r})"

    def mit_anfrage(self, anfrage_id: UUID | str) -> Kellerwolke:
        """Derselbe Zugang, der sich bei jedem Aufruf auf eine offene Anfrage beruft: er darf dann auch die angefragte
        Datei lesen und ihre Begleiter schreiben, solange die Anfrage offen ist. Teilt sich die Verbindung."""
        zugang = copy.copy(self)
        zugang._kopf = {**self._kopf, "X-Kellerwolke-Anfrage": str(anfrage_id)}
        zugang._eigener_client = False
        return zugang

    def mit_geduld(self, geduld_s: float) -> Kellerwolke:
        """Derselbe Zugang mit anderer Geduld bei fehlender Verbindung; 0 für Prüfungen, die sofort antworten müssen
        (Verbindungsanzeige, Einrichtung, Start der App). Teilt sich die Verbindung."""
        zugang = copy.copy(self)
        zugang._geduld_s = geduld_s
        zugang._eigener_client = False
        return zugang

    async def __aenter__(self) -> Kellerwolke:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.schliessen()

    async def schliessen(self) -> None:
        if self._eigener_client:
            await self._client.aclose()

    # --- Anfragen -------------------------------------------------------------------------------------------------

    async def _anfrage(self, methode: str, pfad: str, *, kopf: dict[str, str] | None = None, basis: str | None = None,
                       **weiter: Any) -> httpx.Response:
        """Kommt keine Verbindung zustande (Kellerwolke startet noch, Rechner neu gestartet) oder meldet der Vorbau, dass
        er sie nicht erreicht (502, 503), wird bis zur Geduld gewartet und erneut versucht, statt die Arbeit abzubrechen.
        Wiederholt wird nur, was die Kellerwolke sicher nicht ausgeführt hat, bei Lesen auch abgerissene Antworten; ein
        Strom als Inhalt nie. `basis` wählt eine andere Schnittstelle als die Ablage (etwa die Upload-Sitzungen)."""
        beginn, zuletzt = time.monotonic(), ""
        while True:
            try:
                antwort = await self._client.request(methode, (basis or self._basis) + pfad,
                                                     headers={**self._kopf, **(kopf or {})}, **weiter)
            except httpx.TransportError as f:
                if not _wiederholbar(f, methode, weiter) or time.monotonic() - beginn >= self._geduld_s:
                    raise _nicht_erreichbar(f) from f
                text = f"Kellerwolke nicht erreichbar ({type(f).__name__}); neuer Versuch in {WARTEN_S:.0f} s"
            else:
                if not _antwort_wiederholbar(antwort, methode, weiter) or time.monotonic() - beginn >= self._geduld_s:
                    break
                text = f"Kellerwolke antwortet {antwort.status_code} ({_meldung(antwort)}); neuer Versuch in {WARTEN_S:.0f} s"
            if text != zuletzt:
                zuletzt = text
                log.info(text)
            await asyncio.sleep(WARTEN_S)
        if antwort.status_code >= 400:
            raise fehler_aus(antwort.status_code, _meldung(antwort))
        return antwort

    def _koerper(self, inhalt: Inhalt) -> tuple[Any, dict[str, str]]:
        """Inhalt für einen Upload und die passende Länge (Datei und Bytes mit, Ströme ohne)."""
        if isinstance(inhalt, bytes):
            return inhalt, {}
        if isinstance(inhalt, Path):
            return _aus_datei(inhalt, self._stueck), {"Content-Length": str(inhalt.stat().st_size)}
        return inhalt, {}

    # --- Lesen ----------------------------------------------------------------------------------------------------

    async def ich(self) -> Ich:
        return Ich.model_validate((await self._anfrage("GET", "/ich")).json())

    async def speicher(self) -> Speicher:
        """Freier Platz der Kellerwolke, auf den alles zählt, was die App ablegt (ab 0.98); ältere antworten mit `NichtGefunden`."""
        return Speicher.model_validate((await self._anfrage("GET", "/speicher")).json())

    async def apps(self) -> list[AppZugang]:
        """Die Apps desselben Kontos (Namen seiner App-Zugänge, ab Kellerwolke 0.88), etwa für eine Auswahl in den
        Einstellungen; ältere Kellerwolken antworten mit `NichtGefunden`."""
        antwort = await self._anfrage("GET", "/apps")
        return sorted((AppZugang.model_validate(z) for z in antwort.json()), key=lambda z: z.app.lower())

    async def knoten(self, knoten_id: UUID | str) -> Knoten:
        return Knoten.model_validate((await self._anfrage("GET", f"/knoten/{knoten_id}")).json())

    async def pfad(self, pfad: str) -> Knoten:
        """Knoten unter einem Pfad; `NichtGefunden`, wenn es ihn nicht gibt oder er für die App unsichtbar ist."""
        return Knoten.model_validate((await self._anfrage("GET", "/pfad", params={"pfad": pfad})).json())

    async def finden(self, pfad: str) -> Knoten | None:
        try:
            return await self.pfad(pfad)
        except NichtGefunden:
            return None

    async def kinder(self, ordner_id: UUID | str, ab: int = 0, anzahl: int = 200) -> list[Knoten]:
        antwort = await self._anfrage("GET", f"/knoten/{ordner_id}/kinder", params={"ab": ab, "anzahl": anzahl})
        return [Knoten.model_validate(k) for k in antwort.json()]

    async def alle_kinder(self, ordner_id: UUID | str) -> AsyncIterator[Knoten]:
        """Alle Kinder Seite für Seite (Ordner vor Dateien, nach Namen)."""
        ab = 0
        while True:
            seite = await self.kinder(ordner_id, ab, _SEITE)
            for k in seite:
                yield k
            if len(seite) < _SEITE:
                return
            ab += _SEITE

    async def lesen(self, knoten_id: UUID | str, *, start: int | None = None,
                    ende: int | None = None) -> AsyncIterator[bytes]:
        """Inhalt stückweise; mit start (und ende, einschließlich) nur ein Bereich."""
        async for daten in self._stroemen(f"/knoten/{knoten_id}/inhalt", start, ende):
            yield daten

    async def _stroemen(self, pfad: str, start: int | None, ende: int | None) -> AsyncIterator[bytes]:
        kopf = dict(self._kopf)
        if start is not None:
            kopf["Range"] = f"bytes={start}-{'' if ende is None else ende}"
        try:
            async with self._client.stream("GET", f"{self._basis}{pfad}", headers=kopf) as antwort:
                if antwort.status_code >= 400:
                    await antwort.aread()
                    raise fehler_aus(antwort.status_code, _meldung(antwort))
                async for daten in antwort.aiter_bytes(self._stueck):
                    yield daten
        except httpx.TransportError as f:
            raise _nicht_erreichbar(f) from f

    async def lesen_ganz(self, knoten_id: UUID | str) -> bytes:
        """Nur für kleine Inhalte (Texte, Einstellungen); Großes mit `lesen` oder `herunterladen`."""
        return b"".join([d async for d in self.lesen(knoten_id)])

    async def versionen(self, knoten_id: UUID | str) -> list[Version]:
        """Versionen einer Datei, neueste zuerst; die aktuelle ist markiert."""
        antwort = await self._anfrage("GET", f"/knoten/{knoten_id}/versionen")
        return [Version.model_validate(v) for v in antwort.json()]

    async def version_lesen(self, knoten_id: UUID | str, version_id: UUID | str, *, start: int | None = None,
                            ende: int | None = None) -> AsyncIterator[bytes]:
        """Inhalt einer bestimmten Version stückweise (auch in Bereichen)."""
        async for daten in self._stroemen(f"/knoten/{knoten_id}/versionen/{version_id}/inhalt", start, ende):
            yield daten

    async def version_ganz(self, knoten_id: UUID | str, version_id: UUID | str) -> bytes:
        """Nur für kleine Inhalte."""
        return b"".join([d async for d in self.version_lesen(knoten_id, version_id)])

    async def herunterladen(self, knoten_id: UUID | str, ziel: Path) -> Path:
        """In eine Datei: erst vollständig unter vorläufigem Namen, dann an ihren Platz - nie halb."""
        ziel.parent.mkdir(parents=True, exist_ok=True)
        vorlaeufig = ziel.with_name(f".{ziel.name}.teil")
        try:
            with open(vorlaeufig, "wb") as datei:
                async for daten in self.lesen(knoten_id):
                    await asyncio.to_thread(datei.write, daten)
            os.replace(vorlaeufig, ziel)
        finally:
            vorlaeufig.unlink(missing_ok=True)
        return ziel

    # --- Schreiben ------------------------------------------------------------------------------------------------

    async def ordner(self, pfad: str) -> Knoten:
        """Ordnerpfad anlegen (fehlende Teile mit), vorhandene Ordner bleiben."""
        return Knoten.model_validate((await self._anfrage("POST", "/ordner", json={"pfad": pfad})).json())

    async def schreiben(self, pfad: str, inhalt: Inhalt, *, stand: str | None = None, nur_neu: bool = False,
                        inhaltstyp: str | None = None) -> Knoten:
        """Datei anlegen oder überschreiben. Vorhandene nur mit `stand` (ETag zuletzt gelesen), sonst `StandFehlt`;
        `nur_neu` legt nur an und wirft `StandVeraltet`, wenn es die Datei schon gibt."""
        koerper, kopf = self._koerper(inhalt)
        if stand is not None:
            kopf["If-Match"] = f'"{stand}"'
        if nur_neu:
            kopf["If-None-Match"] = "*"
        if inhaltstyp:
            kopf["Content-Type"] = inhaltstyp
        try:
            antwort = await self._anfrage("PUT", "/datei", params={"pfad": pfad}, content=koerper, kopf=kopf)
        except NichtErreichbar as f:
            if nur_neu or stand is not None:
                await self._vorbedingung_nachsehen(f, lambda: self.finden(pfad), nur_neu=nur_neu, stand=stand)
            raise
        return Knoten.model_validate(antwort.json())

    async def hochladen(self, pfad: str, datei: Path, *, nur_neu: bool = False, stand: str | None = None,
                        teil: int = TEIL, melden: Callable[[int, int], Awaitable[None]] | None = None) -> Knoten:
        """Eine große Datei fortsetzbar hochladen (Upload-Sitzungen der Kellerwolke, KINO-217): in Teilen zu `teil`
        Bytes, jedes Teil mit seinem Versatz. Reißt die Verbindung, startet die Kellerwolke neu oder antwortet der
        Vorbau mit 502, fragt der Zugang nach, wie viel angekommen ist, und setzt dort fort (bis zur Geduld ohne
        Fortschritt). Eine offene Sitzung derselben Datei (gleicher Ordner, Name und Größe), etwa von vor einem Neustart
        der App, wird fortgesetzt statt neu begonnen. `melden(gesendet, groesse)` kommt vor jedem Teil; wer abbrechen
        will, wirft dort. Bedingungen wie bei `schreiben` (`nur_neu`, `stand`)."""
        ordner, name = pfad.rstrip("/").rsplit("/", 1)
        eltern = await self.pfad(ordner)
        groesse = datei.stat().st_size
        upload = await self._upload_finden(eltern.id, name, groesse)
        if upload is None:
            eingabe: dict[str, Any] = {"name": name, "parent_id": str(eltern.id), "groesse": groesse, "nur_neu": nur_neu}
            if stand is not None:
                eingabe["etag"] = stand
            upload = (await self._anfrage("POST", "", basis=self._uploads, json=eingabe)).json()
        kennung, empfangen = upload["id"], int(upload["empfangen"])
        zuletzt_weiter, versuche = time.monotonic(), 0
        while not upload.get("fertig"):
            if melden is not None:
                await melden(empfangen, groesse)
            stueck = await asyncio.to_thread(_teil_lesen, datei, empfangen, teil)
            try:
                upload = (await self._anfrage("PATCH", f"/{kennung}", basis=self._uploads, content=stueck,
                                              kopf={"Upload-Offset": str(empfangen)})).json()
            except (NichtErreichbar, Konflikt) as f:
                # abgerissen, die Kellerwolke startet neu, ein Teil hängt noch an oder der Versatz stimmt nicht:
                # nachsehen, was angekommen ist, und dort weitermachen
                versuche += 1
                if versuche > VERSUCHE_MIN and time.monotonic() - zuletzt_weiter >= self._geduld_s:
                    raise NichtErreichbar(f"Hochladen kam {self._geduld_s / 60:.0f} Minuten nicht weiter: {f.meldung}") from f
                log.info("Hochladen von %s bei %d von %d unterbrochen (%s); setze fort", name, empfangen, groesse, f.meldung)
                await asyncio.sleep(WARTEN_S)
                try:
                    upload = (await self._anfrage("GET", f"/{kennung}", basis=self._uploads)).json()
                except NichtGefunden:
                    # mit dem letzten Teil eingetragen, nur die Antwort ging verloren: die Sitzung ist dann weg
                    fertig = await self.finden(pfad)
                    if fertig is not None and fertig.groesse == groesse:
                        break
                    raise
            if int(upload["empfangen"]) > empfangen:
                zuletzt_weiter, versuche = time.monotonic(), 0
            empfangen = int(upload["empfangen"])
        if melden is not None:
            await melden(groesse, groesse)
        return await self.pfad(pfad)

    async def _upload_finden(self, eltern_id: UUID, name: str, groesse: int) -> dict[str, Any] | None:
        for u in (await self._anfrage("GET", "", basis=self._uploads)).json():
            if u["parent_id"] == str(eltern_id) and u["name"] == name and u["groesse"] == groesse and not u.get("fertig"):
                return u
        return None

    async def neue_version(self, knoten_id: UUID | str, inhalt: Inhalt, *, stand: str,
                           inhaltstyp: str | None = None) -> Knoten:
        """Neue Version einer Datei per Kennung (bleibt beim Umbenennen und Verschieben gleich)."""
        koerper, kopf = self._koerper(inhalt)
        kopf["If-Match"] = f'"{stand}"'
        if inhaltstyp:
            kopf["Content-Type"] = inhaltstyp
        try:
            antwort = await self._anfrage("PUT", f"/knoten/{knoten_id}/inhalt", content=koerper, kopf=kopf)
        except NichtErreichbar as f:
            await self._vorbedingung_nachsehen(f, lambda: self.knoten(knoten_id), stand=stand)
            raise
        return Knoten.model_validate(antwort.json())

    async def _vorbedingung_nachsehen(self, abbruch: NichtErreichbar, nachsehen: Callable[[], Awaitable[Knoten | None]], *,
                                      nur_neu: bool = False, stand: str | None = None) -> None:
        """Nach einem Abbruch beim Hochladen mit Vorbedingung (`nur_neu`, `stand`) nachsehen, ob sie verletzt ist.

        Die Kellerwolke lehnt eine verletzte Vorbedingung sofort ab (412) und schließt die Verbindung, während der Inhalt
        noch unterwegs ist; bei einem großen Inhalt kommt dann nur ein abgerissener Strom an statt der Ablehnung. Ist die
        Vorbedingung verletzt, gilt die Ablehnung (`StandVeraltet`), sonst bleibt es beim Abbruch. Ist die Kellerwolke
        auch zum Nachsehen nicht da, bleibt es ebenfalls beim Abbruch."""
        try:
            vorhanden = await nachsehen()
        except KellerwolkeFehler:
            return
        if nur_neu and vorhanden is not None:
            raise StandVeraltet("Die Datei gibt es schon") from abbruch
        if stand is not None and vorhanden is not None and vorhanden.etag != stand:
            raise StandVeraltet("Die Datei wurde inzwischen geändert") from abbruch

    async def umziehen(self, knoten_id: UUID | str, ordner_id: UUID | str, name: str | None = None) -> Knoten:
        """Verschieben und auf Wunsch umbenennen (Kellerwolke ab 0.82); Begleitdateien ziehen mit, ein belegter Name
        ändert nichts (`Konflikt`)."""
        antwort = await self._anfrage("POST", f"/knoten/{knoten_id}/ort",
                                      json={"ordner_id": str(ordner_id), **({"name": name} if name else {})})
        return Knoten.model_validate(antwort.json())

    async def loeschen(self, knoten_id: UUID | str) -> None:
        """In den Papierkorb des Kontos (wiederherstellbar). Freigegebene Ordner selbst und von anderen Apps gesperrte
        Dateien bleiben (`KeinRecht`, `Gesperrt`)."""
        await self._anfrage("DELETE", f"/knoten/{knoten_id}")

    async def papierkorb(self, ordner_id: UUID | str, ab: int = 0, anzahl: int = 200) -> list[ImPapierkorb]:
        """Was unter einem lesbaren Ordner im Papierkorb liegt (Kellerwolke ab 0.89), zuletzt gelöschtes zuerst; je
        Eintrag die mitgelöschten Begleiter. Was in einem gelöschten Ordner steckt, zählt mit ihm."""
        antwort = await self._anfrage("GET", "/papierkorb", params={"ordner": str(ordner_id), "ab": ab, "anzahl": anzahl})
        return [ImPapierkorb.model_validate(k) for k in antwort.json()]

    async def alle_im_papierkorb(self, ordner_id: UUID | str) -> AsyncIterator[ImPapierkorb]:
        ab = 0
        while True:
            seite = await self.papierkorb(ordner_id, ab, _SEITE)
            for k in seite:
                yield k
            if len(seite) < _SEITE:
                return
            ab += _SEITE

    async def papierkorb_ganz(self, knoten_id: UUID | str) -> bytes:
        """Inhalt einer Datei im Papierkorb (Eintrag oder mitgelöschter Begleiter), nur für kleine Inhalte."""
        return b"".join([d async for d in self._stroemen(f"/papierkorb/{knoten_id}/inhalt", None, None)])

    async def wiederherstellen(self, knoten_id: UUID | str) -> Knoten:
        """Einen Eintrag aus dem Papierkorb an den alten Ort zurück (Schreibrecht dort), Begleiter mit; ein inzwischen
        vergebener Name bekommt einen Zusatz."""
        antwort = await self._anfrage("POST", f"/knoten/{knoten_id}/wiederherstellen")
        return Knoten.model_validate(antwort.json())

    async def felder_setzen(self, knoten_id: UUID | str, aenderung: dict[str, Any]) -> Knoten:
        """Freie Felder einmischen; ein Feld mit None wird entfernt."""
        antwort = await self._anfrage("PATCH", f"/knoten/{knoten_id}/felder", json={"felder": aenderung})
        return Knoten.model_validate(antwort.json())

    # --- Verweise und Prüfsumme (Kellerwolke ab 0.97, KW-10/KW-11) -----------------------------------------------
    # Jede Datei gibt es genau einmal: liegt ein Inhalt schon im lesbaren Bereich, legt die App einen Verweis an.

    async def pruefsumme(self, sha256: str) -> list[Knoten]:
        """Lebende Dateien mit genau diesem Inhalt, soweit die App sie lesen darf, älteste zuerst (Verweise zählen
        nicht)."""
        antwort = await self._anfrage("GET", f"/pruefsumme/{sha256.lower()}")
        return [Knoten.model_validate(k) for k in antwort.json()]

    async def verweis_anlegen(self, ziel_id: UUID | str, pfad: str) -> Knoten:
        """Verweis unter `pfad` (Ordner und Name) auf eine Datei; der Ordner muss es geben (`ordner`). Derselbe Aufruf
        liefert den vorhandenen Verweis; ein anderer Eintrag unter dem Namen wirft `Konflikt`."""
        antwort = await self._anfrage("POST", "/verweis", json={"ziel_id": str(ziel_id), "pfad": pfad})
        return Knoten.model_validate(antwort.json())

    async def loeschfolgen(self, knoten_id: UUID | str) -> dict[str, Any]:
        """Was Löschen mitnähme (Begleiter und Verweise), vor jeder Rückfrage zu zeigen:
        `{folgen: [{id, name, art, pfad, zu_id, rolle}], verborgen}`; `verborgen` zählt, was die App nicht sehen darf."""
        return (await self._anfrage("GET", f"/knoten/{knoten_id}/loeschfolgen")).json()

    async def verweise(self, knoten_id: UUID | str) -> list[Knoten]:
        """Lebende Verweise auf eine Datei, soweit die App sie sehen darf."""
        antwort = await self._anfrage("GET", f"/knoten/{knoten_id}/verweise")
        return [Knoten.model_validate(k) for k in antwort.json()]

    async def suchen(self, felder: dict[str, Any], anzahl: int = 100) -> list[Knoten]:
        """Dateien des Kontos, deren Felder diese Werte enthalten, neueste zuerst."""
        antwort = await self._anfrage("POST", "/suche", json={"felder": felder, "anzahl": anzahl})
        return [Knoten.model_validate(k) for k in antwort.json()]

    # --- Alles lesen (Kellerwolke ab 0.95, KW-3) --------------------------------------------------------------------
    # Nur mit der Freigabe "Alles lesen" am App-Zugang (Kellerwolke, Einstellungen, Zugänge); sonst `KeinRecht`.

    async def wurzel(self, ab: int = 0, anzahl: int = 200) -> list[Knoten]:
        """Die oberste Ebene des Kontos."""
        antwort = await self._anfrage("GET", "/wurzel/kinder", params={"ab": ab, "anzahl": anzahl})
        return [Knoten.model_validate(k) for k in antwort.json()]

    async def volltext(self, anfrage: str, anzahl: int = 30) -> list[Treffer]:
        """Dateien und Ordner der ganzen Wolke, deren Name oder Inhalt passt (Suche wie in der Oberfläche)."""
        antwort = await self._anfrage("POST", "/volltext", json={"q": anfrage, "anzahl": anzahl})
        return [Treffer.model_validate(t) for t in antwort.json()]

    async def text(self, knoten_id: UUID | str, grenze: int = 60_000) -> Text:
        """Der Text einer lesbaren Datei, gekürzt auf `grenze` Zeichen."""
        return Text.model_validate((await self._anfrage("GET", f"/knoten/{knoten_id}/text", params={"grenze": grenze})).json())

    # --- Begleitdateien (Kellerwolke ab 0.78) -----------------------------------------------------------------------
    # Ergebnisse liegen neben ihrer Quelle: `Runde.wav` mit Zusatz `.transkript.json` ergibt `Runde.transkript.json`.
    # Den Namen vergibt die Kellerwolke; Verschieben, Umbenennen und Papierkorb nehmen die Begleiter mit.

    async def begleiter(self, haupt_id: UUID | str) -> list[Knoten]:
        antwort = await self._anfrage("GET", f"/knoten/{haupt_id}/begleiter")
        return [Knoten.model_validate(k) for k in antwort.json()]

    async def begleiter_schreiben(self, haupt_id: UUID | str, rolle: str, zusatz: str, inhalt: Inhalt, *,
                                  stand: str | None = None, nur_neu: bool = False,
                                  inhaltstyp: str | None = None) -> Knoten:
        """Begleiter einer Rolle neben die Hauptdatei schreiben: neu, oder eine neue Version mit `stand`."""
        koerper, kopf = self._koerper(inhalt)
        if stand is not None:
            kopf["If-Match"] = f'"{stand}"'
        if nur_neu:
            kopf["If-None-Match"] = "*"
        if inhaltstyp:
            kopf["Content-Type"] = inhaltstyp
        antwort = await self._anfrage("PUT", f"/knoten/{haupt_id}/begleiter/{rolle}", params={"zusatz": zusatz},
                                      content=koerper, kopf=kopf)
        return Knoten.model_validate(antwort.json())

    async def begleiter_anhaengen(self, haupt_id: UUID | str, rolle: str, knoten_id: UUID | str, zusatz: str) -> Knoten:
        """Eine vorhandene Datei der App wird Begleiter und kommt neben die Hauptdatei (Umzug auf einen Baum)."""
        antwort = await self._anfrage("POST", f"/knoten/{haupt_id}/begleiter/{rolle}",
                                      json={"knoten_id": str(knoten_id), "zusatz": zusatz})
        return Knoten.model_validate(antwort.json())

    async def begleiter_loesen(self, knoten_id: UUID | str) -> Knoten:
        """Ein Begleiter wird eine gewöhnliche Datei (zieht nicht mehr mit; Kellerwolke ab 0.82.1)."""
        return Knoten.model_validate((await self._anfrage("POST", f"/knoten/{knoten_id}/loesen")).json())

    # --- Aktionen und Anfragen (Kellerwolke ab 0.79) ----------------------------------------------------------------

    async def aktionen_melden(self, aktionen: list[Aktion], adresse: str | None = None) -> None:
        """Ersetzt die Aktionen der App in der Kellerwolke; `adresse` ist die Oberfläche (für Aktionen zum Öffnen)."""
        await self._anfrage("PUT", "/aktionen", json={"adresse": adresse or None,
                                                      "aktionen": [a.model_dump() for a in aktionen]})

    async def anfragen_holen(self, warten: float = 25.0) -> list[Anfrage]:
        """Wartende Anfragen, älteste zuerst; ohne Anfrage wartet die Kellerwolke bis zu `warten` Sekunden auf eine."""
        antwort = await self._anfrage("GET", "/anfragen", params={"warten": warten},
                                      timeout=httpx.Timeout(30.0, read=warten + 15.0))
        return [Anfrage.model_validate(a) for a in antwort.json()]

    async def anfrage(self, anfrage_id: UUID | str) -> Anfrage:
        return Anfrage.model_validate((await self._anfrage("GET", f"/anfragen/{anfrage_id}")).json())

    async def anfrage_annehmen(self, anfrage_id: UUID | str) -> Anfrage:
        """Ab jetzt läuft sie; `Konflikt`, wenn sie abgebrochen oder abgelaufen ist."""
        return Anfrage.model_validate((await self._anfrage("POST", f"/anfragen/{anfrage_id}/annehmen")).json())

    async def anfrage_melden(self, anfrage_id: UUID | str, *, zustand: str | None = None,
                             fortschritt: float | None = None, meldung: str | None = None,
                             ergebnis_id: UUID | str | None = None) -> Anfrage:
        """Fortschritt (0 bis 1) und Ende melden; `Konflikt` heißt: abgebrochen oder abgelaufen, aufhören."""
        daten = {"zustand": zustand, "fortschritt": fortschritt, "meldung": meldung,
                 "ergebnis_id": str(ergebnis_id) if ergebnis_id else None}
        antwort = await self._anfrage("PATCH", f"/anfragen/{anfrage_id}",
                                      json={k: v for k, v in daten.items() if v is not None})
        return Anfrage.model_validate(antwort.json())

    async def weitergeben(self, app: str, aktion: str, knoten_id: UUID | str,
                          optionen: dict[str, str | int | float | bool] | None = None) -> AnfrageNeu:
        """Anfrage an eine andere App desselben Kontos; die App muss die Datei lesen und neben ihr schreiben dürfen.
        `optionen` (etwa {"sprache": "en"}) bekommt die angefragte App beim Abholen unverändert."""
        antwort = await self._anfrage("POST", "/anfragen", json={"app": app, "aktion": aktion, "knoten_id": str(knoten_id),
                                                                "optionen": optionen or {}})
        return AnfrageNeu.model_validate(antwort.json())

    # --- Dateiwahl mit der Anmeldung des Menschen an dieser App (Kellerwolke ab 0.81) -------------------------------

    async def wahl(self, sitzung: str, ordner: UUID | str | None = None) -> WahlSeite:
        """Was der Mensch in seinem Konto sieht (nur Namen und Eckdaten); `sitzung` ist seine Anmeldung an dieser App."""
        antwort = await self._anfrage("GET", "/wahl", params={"ordner": str(ordner)} if ordner else None,
                                      kopf={"X-Kellerwolke-Sitzung": sitzung})
        return WahlSeite.model_validate(antwort.json())

    async def waehlen(self, sitzung: str, knoten_id: UUID | str, aktion: str) -> AnfrageNeu:
        """Der Mensch hat eine Datei gewählt: Anfrage an diese App für die Aktion."""
        antwort = await self._anfrage("POST", "/wahl", json={"knoten_id": str(knoten_id), "aktion": aktion},
                                      kopf={"X-Kellerwolke-Sitzung": sitzung})
        return AnfrageNeu.model_validate(antwort.json())

    # --- Herkunft ---------------------------------------------------------------------------------------------------

    async def herkunft(self, knoten_id: UUID | str) -> list[Herkunft]:
        antwort = await self._anfrage("GET", f"/knoten/{knoten_id}/herkunft")
        return [Herkunft.model_validate(h) for h in antwort.json()]

    async def herkunft_setzen(self, zu_id: UUID | str, von_id: UUID | str, art: str) -> list[Herkunft]:
        """`zu` entstand aus `von`, etwa art="transkript_zu" oder "abgeleitet_von"."""
        antwort = await self._anfrage("POST", f"/knoten/{zu_id}/herkunft", json={"von_id": str(von_id), "art": art})
        return [Herkunft.model_validate(h) for h in antwort.json()]

    async def herkunft_entfernen(self, zu_id: UUID | str, von_id: UUID | str, art: str) -> None:
        await self._anfrage("DELETE", f"/knoten/{zu_id}/herkunft", params={"von_id": str(von_id), "art": art})

    # --- Bearbeitungssperre -----------------------------------------------------------------------------------------

    async def sperren(self, knoten_id: UUID | str, dauer_s: int, grund: str = "") -> Sperre:
        """Andere Apps schreiben bis zum Ablauf nicht; erneuern, solange die Arbeit läuft."""
        antwort = await self._anfrage("POST", f"/knoten/{knoten_id}/sperre", json={"dauer_s": dauer_s, "grund": grund})
        return Sperre.model_validate(antwort.json())

    async def entsperren(self, knoten_id: UUID | str) -> None:
        await self._anfrage("DELETE", f"/knoten/{knoten_id}/sperre")

    # --- Änderungen -------------------------------------------------------------------------------------------------

    async def aenderungen(self, ordner_id: UUID | str, seit: int = 0, anzahl: int = 500) -> Aenderungen:
        antwort = await self._anfrage("GET", "/aenderungen", params={"ordner": str(ordner_id), "seit": seit,
                                                                       "anzahl": anzahl})
        return Aenderungen.model_validate(antwort.json())

    async def ereignisse(self, ordner_id: UUID | str, seit: int = 0) -> AsyncIterator[Aenderungen]:
        """Eine Verbindung zum Ereignisstrom: je neuem Stand unter dem Ordner ein `Aenderungen`. Endet, wenn die
        Verbindung endet; `beobachten` verbindet sich selbst neu."""
        url = f"{self._basis}/ereignisse"
        try:
            async with self._client.stream("GET", url, params={"ordner": str(ordner_id), "seit": seit},
                                           headers=self._kopf, timeout=httpx.Timeout(30.0, read=60.0)) as antwort:
                if antwort.status_code >= 400:
                    await antwort.aread()
                    raise fehler_aus(antwort.status_code, _meldung(antwort))
                art, daten = "", []
                async for zeile in antwort.aiter_lines():
                    if zeile.startswith(":"):
                        continue  # Lebenszeichen
                    if zeile:
                        feld, _, wert = zeile.partition(":")
                        wert = wert.removeprefix(" ")
                        if feld == "event":
                            art = wert
                        elif feld == "data":
                            daten.append(wert)
                        continue
                    if art == "aenderungen" and daten:
                        yield Aenderungen.model_validate(json.loads("\n".join(daten)))
                    elif art == "ende":
                        raise KellerwolkeFehler("\n".join(daten) or "Ereignisstrom beendet")
                    art, daten = "", []
        except httpx.TransportError as f:
            raise _nicht_erreichbar(f) from f

    async def beobachten(self, ordner_id: UUID | str, seit: int = 0, *, pause_max: float = 30.0) -> AsyncIterator[Aenderungen]:
        """Wie `ereignisse`, aber dauerhaft: nach einem Abbruch neu verbinden (Wartezeit verdoppelt sich bis
        `pause_max`) und am letzten Stand fortsetzen. Ein entzogenes Recht oder ein verschwundener Ordner beendet."""
        pause = 1.0
        while True:
            try:
                async for stand in self.ereignisse(ordner_id, seit):
                    seit = stand.bis
                    pause = 1.0
                    yield stand
            except NichtErreichbar:
                await asyncio.sleep(pause)
                pause = min(pause * 2, pause_max)
