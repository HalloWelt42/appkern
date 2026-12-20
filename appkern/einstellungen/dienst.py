"""Einstellungen einer App, alle in der Oberfläche änderbar.

Die App beschreibt ihre Einstellungen als Pydantic-Modell (Vorgaben, `Field(title=..., description=...)`, Auswahl über
`Literal`, Geheimnisse als `SecretStr`). Gespeichert wird, was in der Oberfläche gesetzt wurde; `None` setzt zurück.
Ein Wert kommt aus der Datenbank (was in der Oberfläche gesetzt wurde), sonst aus der Umgebung (`<PRAEFIX><FELD>` in Großbuchstaben, etwa beim ersten Start),
sonst aus der Vorgabe des Modells. Fest ist ein Wert aus `<PRAEFIX>FEST_<FELD>` (etwa Zugänge, die das Ausrollen setzt,
HELF-77): er geht vor dem Gespeicherten, lässt sich nicht ändern und wird in der Oberfläche nur angezeigt.

Regeln über mehrere Felder (`regel`, etwa: eine Betriebsart setzt eine eingerichtete Verbindung voraus) gelten vor dem
Speichern; ein Stand, der eine verletzt, wird nicht gespeichert (`Unzulaessig` mit dem Grund).

Geheimnisse gehen in `felder()` nur verdeckt hinaus (bis auf die letzten vier Zeichen); `geheimnis()` deckt eines auf
(für das Auge in der Oberfläche). In Protokoll und Ausgaben erscheinen sie nie.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import types
import typing
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, SecretStr, ValidationError

from appkern.datenbank import Datenbank

from .modelle import Angebot, Feld, FeldArt, Paar

M = TypeVar("M", bound=BaseModel)
SCHEMA = [
    """
    CREATE TABLE einstellung (
        schluessel   TEXT PRIMARY KEY,
        wert         TEXT NOT NULL,
        geaendert_am TEXT NOT NULL
    );
    """,
]


class UnbekanntesFeld(KeyError):
    pass


class FestesFeld(Exception):
    """Eine Einstellung ist fest (aus `<PRAEFIX>FEST_<FELD>`, etwa vom Ausrollen) und lässt sich hier nicht ändern."""


class Unzulaessig(Exception):
    """Der neue Stand verletzt eine Regel der App (`Einstellungen.regel`); die Meldung ist für Menschen."""

    def __init__(self, meldung: str) -> None:
        super().__init__(meldung)
        self.meldung = meldung


Herkunft = Literal["fest", "gespeichert", "umgebung", "vorgabe"]


def verdeckt(wert: str) -> str:
    """Bis auf die letzten vier Zeichen verdeckt; kurze Werte ganz."""
    if not wert:
        return ""
    return "•" * 8 + (wert[-4:] if len(wert) > 8 else "")


def _klartext(wert: Any) -> Any:
    return wert.get_secret_value() if isinstance(wert, SecretStr) else wert


def _kern(annotation: Any) -> Any:
    """`X | None` zu `X`."""
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        rest = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(rest) == 1:
            return rest[0]
    return annotation


def _art(annotation: Any) -> tuple[FeldArt, list[str]]:
    kern = _kern(annotation)
    if kern is SecretStr:
        return "geheimnis", []
    if typing.get_origin(kern) is Literal:
        return "auswahl", [str(a) for a in typing.get_args(kern)]
    if kern is bool:
        return "schalter", []
    if kern in (int, float):
        return "zahl", []
    if kern is str:
        return "text", []
    return "liste" if typing.get_origin(kern) in (list, tuple) else "wert", []


def aus_umgebung(modell: type[BaseModel], praefix: str, umgebung: Mapping[str, str]) -> dict[str, Any]:
    """Werte aus der Umgebung: `<PRAEFIX><FELD>` in Großbuchstaben; Listen und Werte als JSON, Schalter als ja/nein."""
    werte: dict[str, Any] = {}
    if not praefix:
        return werte
    for name, feld in modell.model_fields.items():
        roh = umgebung.get(f"{praefix}{name}".upper())
        if roh is None:
            continue
        art, _ = _art(feld.annotation)
        if art in ("liste", "wert"):
            werte[name] = json.loads(roh)
        elif art == "schalter":
            werte[name] = roh.strip().lower() in ("1", "true", "ja", "an")
        else:
            werte[name] = roh
    return werte


def umgebung_vorsilbe(kennung: str) -> str:
    """Vorsilbe der Umgebungswerte einer App aus ihrer Kennung, etwa `telegram-archiv` -> `TELEGRAM_ARCHIV`: nur
    Großbuchstaben, Ziffern und Unterstrich, damit Compose, Shell und .env dieselben Namen tragen (ein Bindestrich
    im Namen ließ sich in compose.pi.yml nicht setzen, TGA-1). Die eine Stelle für Gerüst, Ausrollen und Vorlage."""
    return re.sub(r"[^A-Z0-9]", "_", kennung.upper())


def nur_lesen(pfad: Path | str, modell: type[M], *, umgebung_praefix: str = "",
              umgebung: Mapping[str, str] | None = None) -> M:
    """Der gültige Stand wie in der laufenden App (fest, dann gespeichert, dann Umgebung, dann Vorgabe), nur lesend und
    ohne das Schema einzurichten: für ein Werkzeug neben der laufenden App, etwa die Sicherung vor dem Ausrollen. Fehlen
    Datei oder Tabelle, gelten fest, Umgebung und Vorgabe. Ohne die festen Werte fehlten einem Werkzeug im Betrieb die
    Zugänge, die das Ausrollen setzt (etwa der Schlüssel der Kellerwolke)."""
    gespeichert: dict[str, Any] = {}
    datei = Path(pfad)
    if datei.is_file():
        v = sqlite3.connect(f"{datei.resolve().as_uri()}?mode=ro", uri=True)
        try:
            if v.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='einstellung'").fetchone():
                gespeichert = {s: json.loads(w) for s, w in v.execute("SELECT schluessel, wert FROM einstellung")
                               if s in modell.model_fields}
        finally:
            v.close()
    quelle = umgebung if umgebung is not None else os.environ
    werte = aus_umgebung(modell, umgebung_praefix, quelle)
    fest = aus_umgebung(modell, f"{umgebung_praefix}FEST_", quelle)
    return modell.model_validate({**werte, **gespeichert, **fest})


class Einstellungen(Generic[M]):
    def __init__(self, db: Datenbank, modell: type[M], *, umgebung_praefix: str = "",
                 umgebung: Mapping[str, str] | None = None) -> None:
        self.db = db
        self.modell = modell
        self.praefix = umgebung_praefix
        self._umgebung = umgebung if umgebung is not None else os.environ
        self._gespeichert: dict[str, Any] = {}
        self._stand: M | None = None
        self._beobachter: list[Callable[[M, set[str]], Awaitable[None] | None]] = []
        self._regeln: list[Callable[[M, M], str | None | Awaitable[str | None]]] = []
        self._anbieter: dict[str, Callable[[], Awaitable[Angebot]]] = {}

    async def starten(self) -> M:
        await self.db.einrichten("einstellungen", SCHEMA)
        zeilen = await self.db.zeilen("SELECT schluessel, wert FROM einstellung")
        self._gespeichert = {z["schluessel"]: json.loads(z["wert"]) for z in zeilen if z["schluessel"] in self.modell.model_fields}
        self._stand = self._bauen(self._gespeichert)
        return self._stand

    def _aus_umgebung(self) -> dict[str, Any]:
        return aus_umgebung(self.modell, self.praefix, self._umgebung)

    def _fest(self) -> dict[str, Any]:
        return aus_umgebung(self.modell, f"{self.praefix}FEST_", self._umgebung)

    def _bauen(self, gespeichert: dict[str, Any]) -> M:
        return self.modell.model_validate({**self._aus_umgebung(), **gespeichert, **self._fest()})

    @property
    def stand(self) -> M:
        """Die gültigen Einstellungen (nach `starten`)."""
        if self._stand is None:
            raise RuntimeError("Einstellungen sind nicht gestartet")
        return self._stand

    def anbieten(self, name: str, anbieter: Callable[[], Awaitable[Angebot]]) -> None:
        """Für ein Feld eine Auswahl aus dem System anbieten (siehe `Angebot`); die Oberfläche zeigt sie statt eines
        bloßen Textfelds."""
        if name not in self.modell.model_fields:
            raise UnbekanntesFeld(name)
        self._anbieter[name] = anbieter

    async def angebot(self, name: str) -> Angebot:
        anbieter = self._anbieter.get(name)
        if anbieter is None:
            raise UnbekanntesFeld(name)
        return await anbieter()

    def herkunft(self, name: str) -> Herkunft:
        """Woher der gültige Wert eines Felds kommt: fest (Ausrollen), gespeichert (Oberfläche), Umgebung oder Vorgabe."""
        if name not in self.modell.model_fields:
            raise UnbekanntesFeld(name)
        return ("fest" if name in self._fest() else "gespeichert" if name in self._gespeichert
                else "umgebung" if name in self._aus_umgebung() else "vorgabe")

    def regel(self, pruefung: Callable[[M, M], str | None | Awaitable[str | None]]) -> None:
        """Eine Regel vor dem Speichern: `pruefung(alter_stand, neuer_stand)` nennt den Grund, warum der neue Stand nicht
        geht, sonst None (auch als Koroutine, etwa wenn sie eine Verbindung probiert). Gilt für jede Änderung
        (`aendern`), nie für Werte aus Umgebung oder Vorgabe beim Start."""
        self._regeln.append(pruefung)

    def bei_aenderung(self, beobachter: Callable[[M, set[str]], Awaitable[None] | None]) -> None:
        """`beobachter(neuer_stand, geaenderte_felder)` nach jeder Änderung, etwa um einen Zugang neu aufzubauen."""
        self._beobachter.append(beobachter)

    async def aendern(self, werte: Mapping[str, Any]) -> set[str]:
        """Prüft alle Werte zusammen (alles oder nichts) und speichert, was sich ändert. Liefert die geänderten
        Felder. Ein leerer Wert für ein Geheimnis heißt: unverändert lassen; `None` heißt: auf die Vorgabe zurück."""
        unbekannt = set(werte) - set(self.modell.model_fields)
        if unbekannt:
            raise UnbekanntesFeld(", ".join(sorted(unbekannt)))
        fest = set(werte) & set(self._fest())
        if fest:
            raise FestesFeld(", ".join(sorted(fest)))
        alt = self.stand
        neu_gespeichert = dict(self._gespeichert)
        for name, wert in werte.items():
            art, _ = _art(self.modell.model_fields[name].annotation)
            if art == "geheimnis" and wert == "":
                continue
            if wert is None:
                neu_gespeichert.pop(name, None)
            else:
                neu_gespeichert[name] = wert
        neu = self._bauen(neu_gespeichert)               # wirft ValidationError, bevor etwas gespeichert ist
        for pruefung in self._regeln:
            grund = pruefung(alt, neu)
            if isinstance(grund, Awaitable):
                grund = await grund
            if grund:
                raise Unzulaessig(grund)
        geaendert = {n for n in self.modell.model_fields if _klartext(getattr(neu, n)) != _klartext(getattr(alt, n))}
        gespeichert = {n: _json(_klartext(getattr(neu, n))) for n in neu_gespeichert}
        jetzt = datetime.now(timezone.utc).isoformat()

        def schreiben(v) -> None:
            for name in self.modell.model_fields:
                if name in gespeichert:
                    v.execute("INSERT INTO einstellung (schluessel, wert, geaendert_am) VALUES (?,?,?) "
                              "ON CONFLICT(schluessel) DO UPDATE SET wert=excluded.wert, geaendert_am=excluded.geaendert_am",
                              (name, json.dumps(gespeichert[name], ensure_ascii=False), jetzt))
                else:
                    v.execute("DELETE FROM einstellung WHERE schluessel=?", (name,))

        await self.db.transaktion(schreiben)
        self._gespeichert = gespeichert
        self._stand = neu
        if geaendert:
            for b in self._beobachter:
                ergebnis = b(neu, geaendert)
                if isinstance(ergebnis, Awaitable):
                    await ergebnis
        return geaendert

    def felder(self) -> list[Feld]:
        """Beschreibung für die Oberfläche; Geheimnisse verdeckt."""
        vorgabe = self.modell()
        felder = []
        for name, info in self.modell.model_fields.items():
            art, optionen = _art(info.annotation)
            wert = _klartext(getattr(self.stand, name))
            herkunft = self.herkunft(name)
            extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
            kleinste, groesste = _grenzen(info)
            felder.append(Feld(
                name=name, titel=info.title or name, beschreibung=info.description or "", art=art, optionen=optionen,
                beschriftungen={str(k): str(v) for k, v in (extra.get("beschriftungen") or {}).items()},
                schritt=extra.get("schritt"), kleinste=kleinste, groesste=groesste, einheit=str(extra.get("einheit", "")),
                angebot=name in self._anbieter, paar=_paar(extra, art, name),
                wert=verdeckt(wert) if art == "geheimnis" else _json(wert), gesetzt=bool(wert) if art == "geheimnis" else True,
                vorgabe=None if art == "geheimnis" else _json(_klartext(getattr(vorgabe, name))), herkunft=herkunft,
                gruppe=str(extra.get("gruppe", "")) or None, bereich=str(extra.get("bereich", "")) or None,
                qr=str(extra.get("qr", ""))))
        return felder

    def geheimnis(self, name: str) -> str:
        """Ein Geheimnis im Klartext, nur für das Auge in der Verwaltung."""
        info = self.modell.model_fields.get(name)
        if info is None or _art(info.annotation)[0] != "geheimnis":
            raise UnbekanntesFeld(name)
        return _klartext(getattr(self.stand, name)) or ""


def _paar(extra: Mapping[str, Any], art: FeldArt, name: str) -> Paar | None:
    """Die Beschreibung einer Liste von Paaren (`json_schema_extra={"paar": {...}}`); nur für Listen."""
    roh = extra.get("paar")
    if roh is None:
        return None
    if art != "liste":
        raise TypeError(f"{name}: Paare gibt es nur für Listen")
    return Paar.model_validate(roh)


def _grenzen(info: Any) -> tuple[float | None, float | None]:
    """Untere und obere Grenze aus `Field(ge=..., le=...)` (auch gt und lt)."""
    kleinste = groesste = None
    for m in info.metadata:
        for attr in ("ge", "gt"):
            if getattr(m, attr, None) is not None:
                kleinste = float(getattr(m, attr))
        for attr in ("le", "lt"):
            if getattr(m, attr, None) is not None:
                groesste = float(getattr(m, attr))
    return kleinste, groesste


def _json(wert: Any) -> Any:
    if isinstance(wert, BaseModel):
        return wert.model_dump(mode="json")
    if isinstance(wert, (list, tuple)):
        return [_json(w) for w in wert]
    return wert


__all__ = ["Einstellungen", "FestesFeld", "Herkunft", "UnbekanntesFeld", "Unzulaessig", "ValidationError", "aus_umgebung",
           "nur_lesen", "verdeckt"]
