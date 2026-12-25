"""Leitungen für Arbeit ohne Lesefrist (Leitstelle, Verbund): Eine Antwort darf Stunden brauchen, eine tote Gegenseite
nicht. Startet sie neu oder geht das Netz weg, erfährt der Wartende davon sonst nie und hält seinen Platz für immer
(HELF-700). Darum fragt das Betriebssystem auf stillen Leitungen nach; bleibt die Antwort aus, endet der Aufruf mit
`httpx.TransportError`. Lange Arbeit stört das nicht, denn es antwortet das Betriebssystem der Gegenseite."""

from __future__ import annotations

import socket
import ssl

import httpx

NACHFRAGEN_NACH_S = 60          # so lange darf eine Leitung still sein
NACHFRAGEN_ALLE_S = 15
NACHFRAGEN_ZAHL = 4             # so viele Fragen ohne Antwort, dann gilt sie als tot: nach etwa zwei Minuten


def lebenszeichen() -> list[tuple[int, int, int]]:
    """Die Einstellungen einer Leitung; die erste Frist heißt unter Linux TCP_KEEPIDLE, unter macOS TCP_KEEPALIVE."""
    fristen = [(getattr(socket, "TCP_KEEPIDLE", None) or getattr(socket, "TCP_KEEPALIVE", None), NACHFRAGEN_NACH_S),
               (getattr(socket, "TCP_KEEPINTVL", None), NACHFRAGEN_ALLE_S), (getattr(socket, "TCP_KEEPCNT", None), NACHFRAGEN_ZAHL)]
    return [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1), *((socket.IPPROTO_TCP, was, wert) for was, wert in fristen if was is not None)]


def arbeitsleitung(timeout: httpx.Timeout, *, verify: ssl.SSLContext | bool = True,
                   transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """Der Client für Aufrufe ohne Lesefrist; `transport` nur für Tests."""
    return httpx.AsyncClient(timeout=timeout, transport=transport or httpx.AsyncHTTPTransport(verify=verify, socket_options=lebenszeichen()))
