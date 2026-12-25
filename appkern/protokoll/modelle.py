"""Protokolleinträge, wie sie nach außen gehen."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

Stufe = Literal["info", "warnung", "fehler"]


class Drehbefund(BaseModel):
    """Was nach dem Drehen eines Telefons versetzt war (Oberfläche, lib/ausrichten.ts; KINO-252)."""

    haltung: Literal["hoch", "quer"]
    als_app: bool
    vorher: list[Annotated[str, Field(max_length=200)]] = Field(default=[], max_length=20)    # vor dem Ausrichten versetzt
    nachher: list[Annotated[str, Field(max_length=200)]] = Field(default=[], max_length=20)   # danach immer noch
    beruehrung_px: int | None = None                           # so weit kommen Berührungen daneben an
    fenster: str = Field(default="", max_length=40)
    geraet: str = Field(default="", max_length=300)

    @property
    def stufe(self) -> Stufe:
        return "warnung" if self.nachher or self.beruehrung_px else "info"

    def als_text(self) -> str:
        teile = [f"{'Quer' if self.haltung == 'quer' else 'Hochkant'}, Fenster {self.fenster}"]
        if self.vorher:
            teile.append(f"war versetzt: {', '.join(self.vorher)}")
        if self.nachher:
            teile.append(f"weiter versetzt: {', '.join(self.nachher)}")
        elif self.vorher:
            teile.append("sitzt wieder")
        if self.beruehrung_px:
            teile.append(f"Berührungen {self.beruehrung_px} px daneben")
        return "; ".join(teile)


class Eintrag(BaseModel):
    id: str
    zeit: datetime
    ereignis: str
    stufe: Stufe
    bezug_art: str | None = None
    bezug_id: str | None = None
    bezug_name: str | None = None
    text: str = ""
    daten: dict[str, Any] | None = None
    quittiert_am: datetime | None = None    # erledigt vermerkt (KINO-121); bleibt im Verlauf


class Seite(BaseModel):
    eintraege: list[Eintrag]
    gesamt: int
