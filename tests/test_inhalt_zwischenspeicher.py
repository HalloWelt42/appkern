"""Inhalte durchreichen (KINO-64): 304 bei bekanntem Stand, ohne zu lesen; Zwischenspeicher je Aufruf wählbar."""

from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from appkern.app import UNVERAENDERLICH, inhalt_reichen
from appkern.kellerwolke import Knoten

INHALT = b"plakat" * 100


class Attrappe:
    def __init__(self) -> None:
        self.gelesen = 0

    async def lesen(self, knoten_id, *, start=None, ende=None):
        self.gelesen += 1
        yield INHALT if start is None else INHALT[start:ende + 1]


KNOTEN = Knoten.model_validate({"id": str(uuid4()), "name": "plakat.jpg", "typ": "datei", "pfad": "/plakat.jpg", "recht": "lesen",
                                "groesse": len(INHALT), "etag": "abc123", "inhaltstyp": "image/jpeg",
                                "erstellt_am": "2026-11-29T00:00:00Z", "geaendert_am": "2026-11-29T00:00:00Z"})


def client() -> tuple[TestClient, Attrappe]:
    kw = Attrappe()
    app = FastAPI()

    @app.get("/bild")
    async def bild(request: Request, lang: bool = False):
        return await inhalt_reichen(kw, KNOTEN, request, **({"zwischenspeicher": UNVERAENDERLICH} if lang else {}))

    return TestClient(app), kw


def test_erst_inhalt_dann_304_ohne_lesen():
    c, kw = client()
    r = c.get("/bild")
    assert r.status_code == 200 and r.content == INHALT and r.headers["etag"] == '"abc123"'
    assert r.headers["cache-control"] == "private, max-age=3600"
    for wert in ('"abc123"', 'W/"abc123"', '"anders", "abc123"', "*"):
        r = c.get("/bild", headers={"If-None-Match": wert})
        assert r.status_code == 304 and r.content == b""
    assert kw.gelesen == 1                                   # 304 liest nichts aus der Kellerwolke


def test_anderer_stand_liefert_den_inhalt():
    c, kw = client()
    r = c.get("/bild", headers={"If-None-Match": '"alt"'})
    assert r.status_code == 200 and r.content == INHALT and kw.gelesen == 1


def test_unveraenderlich_fuer_adressen_mit_stand():
    c, _ = client()
    assert c.get("/bild?lang=true").headers["cache-control"] == "private, max-age=31536000, immutable"
