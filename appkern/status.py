"""Status: was eine App gerade weiß und eine andere App des Hauses wissen darf (HELF-552): Termine, Fristen, Offenes,
Hinweise. Ein kleiner Bericht, nur zum Lesen, für alle Apps gleich. So kennt etwa ein Morgenüberblick, was heute ansteht,
ohne in jeder App eine eigene Schnittstelle zu lernen.

Teilen (die App, die etwas weiß):

    class AppEinstellungen(Grundeinstellungen, StatusEinstellungen): ...    # "Status teilen mit", leer: mit niemandem

    async def status(von: date, bis: date) -> list[StatusEintrag]: ...      # was in diesen Tagen ansteht
    app.include_router(status_teilen(geruest, status))                      # GET /api/v1/status?tage=14

Eine App ohne das Gerüst gibt ihre eigene Prüfung mit: `status_router(kennung, name, status, darf=...)`, wobei `darf`
aus der Anfrage den Namen der rufenden App macht oder ablehnt (`nur_apps` prüft App-Schlüssel der Kellerwolke).

Lesen (die App, die es wissen will):

    bericht = await status_lesen(geruest.verbund, adresse, tage=14)         # VerbundFehler mit Grund, wenn es nicht geht

Geteilt wird nur, was die App dafür zusammenstellt, und nur mit Apps, die ihr Besitzer nennt. Ein Eintrag trägt eine
bleibende Kennung: Wer ihn liest, erkennt ihn wieder und meldet ihn nicht zweimal.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Sequence
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, Field, model_validator

from appkern.anmeldung.api import bearer_aus
from appkern.anmeldung.dienst import APP_PRAEFIX, Anmeldung, AnmeldungsFehler
from appkern.app.einstellungen import ZUGANG
from appkern.verbund import ABFRAGE, Verbund, VerbundFehler

if TYPE_CHECKING:
    from appkern.app import Geruest

PFAD = "/api/v1/status"
TAGE, TAGE_HOECHSTENS = 14, 90
#: so viele Einträge trägt ein Bericht höchstens; `gesamt` nennt, wie viele es sind
EINTRAEGE_HOECHSTENS = 200


class Statusart(StrEnum):
    TERMIN = "termin"            # beginnt zu einer Uhrzeit oder dauert ganze Tage
    FRIST = "frist"              # muss bis zu diesem Tag getan sein
    OFFEN = "offen"              # wartet auf den Menschen, ohne festen Tag
    HINWEIS = "hinweis"          # gut zu wissen


class StatusEintrag(BaseModel):
    kennung: str = Field(min_length=1, max_length=200, description="Bleibt gleich, solange es dieselbe Sache ist.")
    art: Statusart
    titel: str = Field(min_length=1, max_length=300)
    tag: date | None = Field(None, description="Der Tag, an dem es ansteht; bei Terminen mit Uhrzeit der Tag des Beginns.")
    beginn: AwareDatetime | None = Field(None, description="Nur mit Uhrzeit.")
    ende: AwareDatetime | None = None
    ort: str = Field("", max_length=300)
    zusatz: str = Field("", max_length=300, description="Ein kurzer Satz dazu, etwa worum es geht.")
    link: str = Field("", max_length=1000, description="Weg in der App zu dieser Sache, etwa /bewerbungen/<id>.")

    @model_validator(mode="after")
    def _tag_steht(self) -> StatusEintrag:
        if self.tag is None and self.beginn is not None:
            self.tag = self.beginn.date()
        if self.art in (Statusart.TERMIN, Statusart.FRIST) and self.tag is None:
            raise ValueError("Termin und Frist brauchen einen Tag")
        return self


class Statusbericht(BaseModel):
    app: str
    name: str
    stand: AwareDatetime
    eintraege: list[StatusEintrag]
    gesamt: int


#: Was in diesen Tagen ansteht (beide eingeschlossen); Offenes und Hinweise gehören immer dazu.
Statusgeber = Callable[[date, date], Awaitable[Sequence[StatusEintrag]]]
#: Der Name der rufenden App; lehnt mit einer HTTPException ab.
Darf = Callable[[Request], Awaitable[str]]


class StatusEinstellungen(BaseModel):
    """Mit wem die App ihren Status teilt; eine App erbt das zusätzlich zu `Grundeinstellungen`."""
    status_teilen: list[str] = Field(default_factory=list, title="Status teilen mit", json_schema_extra=ZUGANG,
                                     description="Diese Apps dürfen lesen, was hier ansteht: Termine, Fristen und "
                                                 "Offenes, nie mehr. Leer: keine.")


def nur_apps(anmeldung: Callable[[], Anmeldung], erlaubt: Callable[[], Collection[str]], name: str) -> Darf:
    """Lässt andere Apps mit ihrem App-Schlüssel der Kellerwolke zu, wenn ihr Name (wie in den Zugängen der Kellerwolke)
    unter den erlaubten steht."""

    async def darf(request: Request) -> str:
        schluessel = bearer_aus(request)
        if not schluessel.startswith(APP_PRAEFIX):
            raise HTTPException(status_code=401, detail="Den Status lesen nur andere Apps mit ihrem App-Schlüssel")
        try:
            rufer = await anmeldung().pruefen(schluessel)
        except AnmeldungsFehler as f:
            raise HTTPException(status_code=f.status, detail=f.meldung) from f
        if rufer is None or not rufer.app:
            raise HTTPException(status_code=401, detail="Dieser App-Schlüssel gilt nicht")
        if rufer.app.casefold() not in {a.casefold() for a in erlaubt()}:
            raise HTTPException(status_code=403, detail=f"{name} teilt den Status nicht mit {rufer.app}")
        return rufer.app

    return darf


def _reihenfolge(e: StatusEintrag) -> tuple[bool, date, bool, float]:
    """Nach Tag und Uhrzeit, Ganztägiges zuerst, ohne Tag zuletzt."""
    return e.tag is None, e.tag or date.max, e.beginn is not None, e.beginn.timestamp() if e.beginn else 0.0


def status_router(kennung: str, name: str, geber: Statusgeber, *, darf: Darf, heute: Callable[[], date] = date.today,
                  pfad: str = PFAD) -> APIRouter:
    router = APIRouter(tags=["status"])

    @router.get(pfad, response_model=Statusbericht, dependencies=[Depends(darf)], operation_id="status_lesen")
    async def status(tage: int = Query(TAGE, ge=0, le=TAGE_HOECHSTENS)) -> Statusbericht:
        """Was in den nächsten Tagen ansteht; mit `tage=0` nur, was heute dran ist."""
        von = heute()
        eintraege = sorted(await geber(von, von + timedelta(days=tage)), key=_reihenfolge)
        return Statusbericht(app=kennung, name=name, stand=datetime.now(UTC), eintraege=eintraege[:EINTRAEGE_HOECHSTENS],
                             gesamt=len(eintraege))

    return router


def status_teilen(geruest: Geruest, geber: Statusgeber) -> APIRouter:
    """Der Status einer App mit Gerüst: Zugang und Auswahl der Apps kommen aus ihren Einstellungen."""
    if not issubclass(geruest.einstellungen.modell, StatusEinstellungen):
        raise TypeError("Die Einstellungen der App erben StatusEinstellungen nicht")
    geruest.einstellungen.anbieten("status_teilen", geruest.kellerwolke_apps_angebot())
    return status_router(geruest.kennung, geruest.name, geber,
                         darf=nur_apps(lambda: geruest.anmeldung, lambda: geruest.einstellungen.stand.status_teilen, geruest.name))


async def status_lesen(verbund: Verbund, adresse: str, *, tage: int = TAGE, pfad: str = PFAD) -> Statusbericht:
    """Der Bericht einer anderen App; `VerbundFehler` mit ihrer Meldung, auch wenn sie noch keinen Status teilt."""
    try:
        antwort = await verbund.anfrage("GET", adresse, pfad, params={"tage": tage}, timeout=ABFRAGE)
    except VerbundFehler as f:
        if f.status == 404:
            raise VerbundFehler("teilt noch keinen Status", 404) from f
        raise
    try:
        return Statusbericht.model_validate_json(antwort.content)
    except ValueError as f:
        raise VerbundFehler("teilt einen Status, den diese Fassung nicht lesen kann", antwort.status_code) from f
