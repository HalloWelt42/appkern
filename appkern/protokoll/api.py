"""Schnittstelle des Protokolls für ein FastAPI-Backend (Zusatz `appkern[web]`)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from fastapi import APIRouter, Query
from fastapi.params import Depends

from .dienst import Protokoll
from appkern.auftraege.modelle import Aufraeumen

from .modelle import Drehbefund, Seite, Stufe


def protokoll_router(protokoll: Protokoll, *, prefix: str = "/api/v1/protokoll",
                     abhaengigkeiten: Sequence[Depends] = ()) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=["protokoll"], dependencies=list(abhaengigkeiten))

    @router.get("", response_model=Seite)
    async def liste(ereignis: str | None = None, stufe: Stufe | None = None, bezug_id: str | None = None,
                    tag: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                    ab: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), suche: str | None = None,
                    grenze: int = Query(100, ge=1, le=500), versatz: int = Query(0, ge=0),
                    ereignisse: list[str] = Query(default=[]), stufen: list[Stufe] = Query(default=[]),
                    arten: list[str] = Query(default=[]), ohne: list[str] = Query(default=[]),
                    bis: datetime | None = None) -> Seite:
        return await protokoll.liste(ereignis=ereignis, stufe=stufe, bezug_id=bezug_id, tag=tag, ab=ab, suche=suche,
                                     grenze=grenze, versatz=versatz, ereignisse=ereignisse, stufen=stufen, arten=arten,
                                     ohne=ohne, bis=bis.astimezone(timezone.utc).isoformat() if bis else None)

    # Aufräumen (KINO-40): erst die Vorschau (wie viele), dann ausdrücklich löschen
    @router.get("/aufraeumen", response_model=Aufraeumen)
    async def aufraeumen_vorschau(stufen: list[Stufe] = Query(default=[]),
                                  aelter_als_tage: int | None = Query(None, ge=0, le=36500)) -> Aufraeumen:
        return Aufraeumen(anzahl=await protokoll.zaehlen(stufen=stufen, aelter_als_tage=aelter_als_tage))

    @router.post("/aufraeumen", response_model=Aufraeumen)
    async def aufraeumen(stufen: list[Stufe] = Query(default=[]),
                         aelter_als_tage: int | None = Query(None, ge=0, le=36500)) -> Aufraeumen:
        return Aufraeumen(anzahl=await protokoll.loeschen(stufen=stufen, aelter_als_tage=aelter_als_tage))

    # Drehen am Telefon (KINO-252): die Oberfläche richtet sich selbst neu aus und meldet, was versetzt war
    @router.post("/drehen", status_code=204)
    async def drehen(befund: Drehbefund) -> None:
        await protokoll.eintragen("anzeige.drehen", befund.als_text(), stufe=befund.stufe, daten=befund.model_dump())

    # Quittieren (KINO-121): mit einem Klick erledigt; der Eintrag bleibt im Verlauf
    @router.post("/quittieren", response_model=Aufraeumen)
    async def alle_quittieren() -> Aufraeumen:
        return Aufraeumen(anzahl=await protokoll.quittieren())

    @router.post("/{eintrag_id}/quittieren", response_model=Aufraeumen)
    async def quittieren(eintrag_id: str) -> Aufraeumen:
        return Aufraeumen(anzahl=await protokoll.quittieren(eintrag_id))

    return router


__all__ = ["protokoll_router"]
