"""Lesevorrat (KINO-55): kleine Bereiche aus Blöcken, Vorauslesen, ein Lesevorgang je Block, begrenzter Speicher."""

import asyncio
from uuid import uuid4

from appkern.app.lesevorrat import Lesevorrat
from appkern.kellerwolke import Knoten

INHALT = bytes(range(256)) * 400          # 102.400 Bytes


class Attrappe:
    """Liest aus INHALT und zählt die Abrufe wie die Kellerwolke (ein Abruf je Bereich)."""

    def __init__(self) -> None:
        self.abrufe: list[tuple[int, int]] = []

    async def lesen(self, knoten_id, *, start=None, ende=None):
        self.abrufe.append((start, ende))
        await asyncio.sleep(0)
        yield INHALT[start:ende + 1]


def knoten(etag: str = "a") -> Knoten:
    return Knoten.model_validate({"id": str(uuid4()), "name": "film.mp4", "typ": "datei", "pfad": "/film.mp4", "recht": "lesen",
                                  "groesse": len(INHALT), "etag": etag, "erstellt_am": "2026-11-29T00:00:00Z",
                                  "geaendert_am": "2026-11-29T00:00:00Z"})


async def bereich(vorrat: Lesevorrat, kw, k, start: int, ende: int) -> bytes:
    return b"".join([d async for d in vorrat.lesen(kw, k, start, ende)])


def test_kleine_bereiche_aus_einem_block_und_vorauslesen():
    async def lauf():
        vorrat, kw, k = Lesevorrat(block=10_000, hoechstens=100_000), Attrappe(), knoten()
        for start in range(0, 20_000, 1_000):                     # 20 Stücke zu 1.000 Bytes nacheinander
            assert await bereich(vorrat, kw, k, start, start + 999) == INHALT[start:start + 1000]
        await asyncio.sleep(0.01)
        # zwei Blöcke gebraucht, der dritte schon voraus geholt; nie ein Abruf je Stück
        assert sorted(kw.abrufe) == [(0, 9_999), (10_000, 19_999), (20_000, 29_999)]
    asyncio.run(lauf())


def test_bereich_ueber_blockgrenze_und_dateiende():
    async def lauf():
        vorrat, kw, k = Lesevorrat(block=10_000, hoechstens=100_000, voraus=0), Attrappe(), knoten()
        assert await bereich(vorrat, kw, k, 9_500, 10_499) == INHALT[9_500:10_500]
        assert await bereich(vorrat, kw, k, len(INHALT) - 10, len(INHALT) - 1) == INHALT[-10:]
        assert (100_000, len(INHALT) - 1) in kw.abrufe             # der letzte Block endet am Dateiende
    asyncio.run(lauf())


def test_gleichzeitige_abrufe_teilen_einen_lesevorgang():
    async def lauf():
        vorrat, kw, k = Lesevorrat(block=10_000, voraus=0), Attrappe(), knoten()
        teile = await asyncio.gather(*(bereich(vorrat, kw, k, s, s + 99) for s in range(0, 1_000, 100)))
        assert b"".join(teile) == INHALT[:1_000]
        assert kw.abrufe == [(0, 9_999)]
    asyncio.run(lauf())


def test_speicher_begrenzt_und_neuer_stand_liest_neu():
    async def lauf():
        vorrat, kw = Lesevorrat(block=10_000, hoechstens=25_000, voraus=0), Attrappe()
        k = knoten("a")
        for start in (0, 10_000, 20_000, 30_000):
            await bereich(vorrat, kw, k, start, start + 9)
        assert vorrat._belegt <= 25_000
        await bereich(vorrat, kw, k, 0, 9)                             # der erste Block fiel heraus
        assert kw.abrufe.count((0, 9_999)) == 2
        await bereich(vorrat, kw, knoten("b").model_copy(update={"id": k.id}), 30_000, 30_009)
        assert kw.abrufe.count((30_000, 39_999)) == 2                 # anderer Stand, andere Bytes
    asyncio.run(lauf())
