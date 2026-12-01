"""Schnittstelle der Aufträge für ein FastAPI-Backend (Zusatz `appkern[web]`).

Anlegen ist Sache der App (sie prüft ihre Eingaben in eigenen Endpunkten und ruft `einreihen`); hier gibt es
Liste, Zahlen je Zustand, Stand, Abbrechen, Wiederholen, Entfernen und den Ereignisstrom, für alle Apps gleich.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.params import Depends as Abhaengigkeit
from fastapi.responses import StreamingResponse

from .dienst import Auftraege, FalscherZustand, NichtGefunden, UnbekannteArt
from .modelle import Aufraeumen, Auftrag, Seite, Zahlen, Zustand

HERZSCHLAG_S = 15.0


async def _niemand() -> str:
    return ""


def auftrags_router(auftraege: Auftraege, *, prefix: str = "/api/v1/auftraege",
                    abhaengigkeiten: Sequence[Abhaengigkeit] = (), wer: Callable[..., Awaitable[str]] = _niemand) -> APIRouter:
    """`abhaengigkeiten` etwa für die Anmeldung der App (gelten für jeden Endpunkt); `wer`: Abhängigkeit, die den Namen
    des Aufrufers liefert (wer wiederholt, steht dann am neuen Auftrag)."""
    router = APIRouter(prefix=prefix, tags=["auftraege"], dependencies=list(abhaengigkeiten))

    def _fehler(f: Exception) -> HTTPException:
        if isinstance(f, NichtGefunden):
            return HTTPException(status_code=404, detail="Auftrag nicht gefunden")
        if isinstance(f, (FalscherZustand, UnbekannteArt)):
            return HTTPException(status_code=409, detail=str(f))
        raise f

    @router.get("", response_model=Seite)
    async def liste(zustand: list[Zustand] = Query(default=[]), art: str | None = None, stapel: str | None = None,
                    suche: str | None = None, grenze: int = Query(50, ge=1, le=500),
                    versatz: int = Query(0, ge=0)) -> Seite:
        return await auftraege.liste(zustand=zustand, art=art, stapel=stapel, suche=suche, grenze=grenze,
                                     versatz=versatz)

    @router.get("/zahlen", response_model=Zahlen)
    async def zahlen() -> Zahlen:
        """Wie viele Aufträge in jedem Zustand sind (eine Abfrage für Kopf und Navigation)."""
        return await auftraege.zahlen()

    @router.get("/ereignisse")
    async def ereignisse() -> StreamingResponse:
        """Server-Sent Events: `event: auftrag` mit dem Auftrag als JSON; Kommentarzeilen halten die Verbindung."""

        async def strom():
            async for auftrag in auftraege.ereignisse(HERZSCHLAG_S):
                if auftrag is None:
                    yield b": lebt\n\n"
                else:
                    yield f"event: auftrag\ndata: {auftrag.model_dump_json()}\n\n".encode()

        return StreamingResponse(strom(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    # Aufräumen (KINO-40): erst die Vorschau (wie viele), dann ausdrücklich entfernen; offene bleiben immer
    @router.get("/aufraeumen", response_model=Aufraeumen)
    async def aufraeumen_vorschau(zustand: list[Zustand] = Query(default=[]),
                                  aelter_als_tage: int | None = Query(None, ge=0, le=36500)) -> Aufraeumen:
        return Aufraeumen(anzahl=await auftraege.beendete_zaehlen(zustaende=zustand, aelter_als_tage=aelter_als_tage))

    @router.post("/aufraeumen", response_model=Aufraeumen)
    async def aufraeumen(zustand: list[Zustand] = Query(default=[]),
                         aelter_als_tage: int | None = Query(None, ge=0, le=36500)) -> Aufraeumen:
        return Aufraeumen(anzahl=await auftraege.beendete_entfernen(zustaende=zustand, aelter_als_tage=aelter_als_tage))

    @router.get("/{auftrag_id}", response_model=Auftrag)
    async def stand(auftrag_id: str) -> Auftrag:
        try:
            return await auftraege.holen(auftrag_id)
        except Exception as f:  # noqa: BLE001
            raise _fehler(f)

    @router.post("/{auftrag_id}/abbrechen", response_model=Auftrag)
    async def abbrechen(auftrag_id: str) -> Auftrag:
        try:
            return await auftraege.abbrechen(auftrag_id)
        except Exception as f:  # noqa: BLE001
            raise _fehler(f)

    @router.post("/{auftrag_id}/wiederholen", response_model=Auftrag, status_code=201)
    async def wiederholen(auftrag_id: str, von: str = Depends(wer), von_vorn: bool = False) -> Auftrag:
        """`von_vorn` (KINO-121): mit den Änderungen der Art für "Neu laden" statt fortsetzen."""
        try:
            aenderungen = None
            if von_vorn:
                art = auftraege.arten.get((await auftraege.holen(auftrag_id)).art)
                if art is None or art.neu_beginnen is None:
                    raise FalscherZustand("Diese Art kennt kein Neu laden")
                aenderungen = dict(art.neu_beginnen)
            return await auftraege.wiederholen(auftrag_id, aenderungen, von=von or None)
        except Exception as f:  # noqa: BLE001
            raise _fehler(f)

    # Quittieren (KINO-121): ein Fehler mit einem Klick erledigt, bleibt aber in der Liste
    @router.post("/quittieren", response_model=Aufraeumen)
    async def alle_quittieren() -> Aufraeumen:
        return Aufraeumen(anzahl=await auftraege.quittieren())

    @router.post("/{auftrag_id}/quittieren", response_model=Aufraeumen)
    async def quittieren(auftrag_id: str) -> Aufraeumen:
        return Aufraeumen(anzahl=await auftraege.quittieren(auftrag_id))

    @router.delete("/{auftrag_id}", status_code=204)
    async def entfernen(auftrag_id: str) -> Response:
        try:
            await auftraege.entfernen(auftrag_id)
        except Exception as f:  # noqa: BLE001
            raise _fehler(f)
        return Response(status_code=204)

    return router


__all__ = ["auftrags_router"]
