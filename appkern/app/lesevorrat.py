"""Lesevorrat für kleine Bereiche aus der Kellerwolke (KINO-55).

Ein Spieler wie Safari liest nach dem Springen in kleinen Stücken (64 KB), eins nach dem anderen. Jeder Abruf an der
Kellerwolke kostet beim Öffnen eine feste Wartezeit (gemessen etwa 0,12 s), danach fließen die Daten schnell (37 MB/s).
Bei 64 KB je Abruf ergab das nur etwa 0,5 MB/s, und ein Film startete am Telefon zäh.

Der Vorrat liest darum in Blöcken (Vorgabe 2 MB) und bedient kleine Bereiche aus dem Speicher; sobald ein Block
gebraucht wird, holt er den nächsten schon im Hintergrund. Gleichzeitige Abrufe desselben Blocks teilen sich einen
Lesevorgang. Der Speicher ist begrenzt (Vorgabe 64 MB), der am längsten ungenutzte Block fällt zuerst heraus. Ein
Block gehört zu Knoten und Stand (ETag, sonst Größe), so liefert eine geänderte Datei nie alte Bytes.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator

from appkern.kellerwolke import Kellerwolke, Knoten

Schluessel = tuple[str, str, int]


class Lesevorrat:
    def __init__(self, *, block: int = 2 * 1024 * 1024, hoechstens: int = 64 * 1024 * 1024, voraus: int = 1) -> None:
        self.block = block
        self.hoechstens = hoechstens
        self.voraus = voraus
        self._bloecke: OrderedDict[Schluessel, bytes] = OrderedDict()
        self._laufend: dict[Schluessel, asyncio.Task[bytes]] = {}
        self._belegt = 0

    def klein(self, laenge: int) -> bool:
        """Lohnt der Vorrat für einen Bereich dieser Länge? Größere fließen direkt in einem Abruf."""
        return laenge <= self.block

    async def lesen(self, kw: Kellerwolke, knoten: Knoten, start: int, ende: int) -> AsyncIterator[bytes]:
        """Bytes `start` bis `ende` (einschließlich) aus dem Vorrat; fehlende Blöcke werden geholt."""
        gesamt = knoten.groesse or 0
        letzter = (gesamt - 1) // self.block if gesamt else ende // self.block
        for nr in range(start // self.block, ende // self.block + 1):
            for weiter in range(nr + 1, min(nr + self.voraus, letzter) + 1):
                self._holen(kw, knoten, weiter)
            daten = await self._holen(kw, knoten, nr)
            anfang = nr * self.block
            yield daten[max(start - anfang, 0):ende - anfang + 1]

    def _holen(self, kw: Kellerwolke, knoten: Knoten, nr: int) -> asyncio.Future[bytes]:
        schluessel = (str(knoten.id), knoten.etag or str(knoten.groesse), nr)
        if (daten := self._bloecke.get(schluessel)) is not None:
            self._bloecke.move_to_end(schluessel)
            fertig: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
            fertig.set_result(daten)
            return fertig
        if (lauf := self._laufend.get(schluessel)) is not None:
            return lauf
        lauf = asyncio.create_task(self._block_lesen(kw, knoten, nr, schluessel))
        self._laufend[schluessel] = lauf
        lauf.add_done_callback(lambda t: (self._laufend.pop(schluessel, None), t.cancelled() or t.exception()))  # Fehler im Vorauslesen nur festhalten, nie melden
        return lauf

    async def _block_lesen(self, kw: Kellerwolke, knoten: Knoten, nr: int, schluessel: Schluessel) -> bytes:
        anfang = nr * self.block
        ende = anfang + self.block - 1
        if knoten.groesse:
            ende = min(ende, knoten.groesse - 1)
        daten = b"".join([d async for d in kw.lesen(knoten.id, start=anfang, ende=ende)])
        self._ablegen(schluessel, daten)
        return daten

    def _ablegen(self, schluessel: Schluessel, daten: bytes) -> None:
        self._bloecke[schluessel] = daten
        self._belegt += len(daten)
        while self._belegt > self.hoechstens and len(self._bloecke) > 1:
            _, alt = self._bloecke.popitem(last=False)
            self._belegt -= len(alt)


#: der eine Vorrat der App (je Prozess)
VORRAT = Lesevorrat()
