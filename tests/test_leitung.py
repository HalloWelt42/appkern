"""Leitungen ohne Lesefrist merken, wenn die Gegenseite weg ist (HELF-700)."""

import asyncio
import re
import socket
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

import appkern
from appkern.leitstelle import Leitstelle, NichtErreichbar
from appkern.leitstelle.zugang import ARBEIT
from appkern.leitung import NACHFRAGEN_ALLE_S, NACHFRAGEN_NACH_S, NACHFRAGEN_ZAHL, arbeitsleitung


@asynccontextmanager
async def gegenseite(antwort: bytes | None):
    """Antwortet auf eine Anfrage oder legt ohne Antwort auf."""
    async def bedienen(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        if antwort is None:
            writer.transport.abort()
            return
        writer.write(antwort)
        await writer.drain()
        await reader.read()
        writer.close()

    async with await asyncio.start_server(bedienen, "127.0.0.1", 0) as dienst:
        yield f"http://127.0.0.1:{dienst.sockets[0].getsockname()[1]}"


async def test_das_betriebssystem_fragt_auf_stillen_leitungen_nach():
    async with gegenseite(b"HTTP/1.1 200 OK\r\ncontent-length: 0\r\n\r\n") as adresse, arbeitsleitung(ARBEIT) as client:
        async with client.stream("GET", adresse) as antwort:
            leitung = antwort.extensions["network_stream"].get_extra_info("socket")
            assert leitung.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
            nach = getattr(socket, "TCP_KEEPIDLE", None) or socket.TCP_KEEPALIVE
            assert [leitung.getsockopt(socket.IPPROTO_TCP, was) for was in (nach, socket.TCP_KEEPINTVL, socket.TCP_KEEPCNT)] \
                == [NACHFRAGEN_NACH_S, NACHFRAGEN_ALLE_S, NACHFRAGEN_ZAHL]
    assert client.timeout == ARBEIT and ARBEIT.read is None          # lange Arbeit bricht weiter niemand ab


async def test_eine_abgerissene_leitung_wird_ein_fehler_der_leitstelle():
    async with gegenseite(None) as adresse, Leitstelle(adresse, "x", "Probe") as ls:
        with pytest.raises(NichtErreichbar):
            await asyncio.wait_for(ls.einbetten(["a"], modell="m"), 5)


def test_wer_ohne_lesefrist_wartet_nutzt_die_arbeitsleitung():
    ordner = Path(appkern.__file__).parent
    daneben = [str(p.relative_to(ordner)) for p in ordner.rglob("*.py")
               if re.search(r"AsyncClient\([^\n]*(timeout=ARBEIT|read=None|timeout=None)", p.read_text(encoding="utf-8"))]
    assert daneben == [] and issubclass(httpx.ReadError, httpx.TransportError)
