"""Status zwischen Apps: nur genannte Apps mit gültigem App-Schlüssel, Reihenfolge und Grenze des Berichts, und die
lesende Seite mit verständlichem Grund."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from appkern.app import Geruest, Grundeinstellungen
from appkern.status import EINTRAEGE_HOECHSTENS, Statusart, StatusEinstellungen, StatusEintrag, status_lesen, status_teilen
from appkern.verbund import VerbundFehler
from test_geruest import ProbeEinstellungen, Wolke

ANDERE = {"authorization": "Bearer kw_app_andere"}


class Einstellungen(Grundeinstellungen, StatusEinstellungen):
    pass


class Weiterreichen(Wolke):
    """Kellerwolke wie im Gerüst-Test; ziel.test ist die App, die ihren Status teilt."""

    def __init__(self) -> None:
        super().__init__()
        self.ziel: httpx.AsyncClient | None = None
        self.antwort: httpx.Response | None = None

    async def rufen(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != "ziel.test":
            return self(request)
        if self.antwort is not None:
            return self.antwort
        assert self.ziel is not None
        return await self.ziel.get(request.url.path, params=request.url.params, headers={"authorization": request.headers["authorization"]})


def eintrag(kennung: str, art: Statusart = Statusart.OFFEN, **art_felder) -> StatusEintrag:
    return StatusEintrag(kennung=kennung, art=art, titel=f"Eintrag {kennung}", **art_felder)


@pytest.fixture
async def umgebung(tmp_path: Path):
    wolke, gefragt = Weiterreichen(), []
    eintraege: list[StatusEintrag] = []
    transport = httpx.MockTransport(wolke.rufen)
    geruest = Geruest(name="Merkhilfe", kennung="merkhilfe", rolle="teilt", fassung="0.1.0", daten=tmp_path / "daten",
                      einstellungen=Einstellungen, transport=transport)

    async def geber(von: date, bis: date) -> list[StatusEintrag]:
        gefragt.append((von, bis))
        return eintraege

    app = geruest.fastapi()
    app.include_router(status_teilen(geruest, geber))
    await geruest.starten()
    await geruest.einstellungen.aendern({"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        wolke.ziel = client
        yield geruest, client, eintraege, gefragt, wolke
    await geruest.stoppen()


async def test_nur_genannte_apps(umgebung):
    geruest, c, eintraege, gefragt, _ = umgebung
    eintraege.append(eintrag("a"))
    r = await c.get("/api/v1/status", headers=ANDERE)
    assert r.status_code == 403 and r.json()["detail"] == "Merkhilfe teilt den Status nicht mit Andere"
    await geruest.einstellungen.aendern({"status_teilen": ["andere"]})
    r = await c.get("/api/v1/status", headers=ANDERE)
    assert r.status_code == 200 and r.json()["app"] == "merkhilfe" and [e["kennung"] for e in r.json()["eintraege"]] == ["a"]
    assert (await c.get("/api/v1/status")).status_code == 401
    assert (await c.get("/api/v1/status", headers={"authorization": "Bearer kw_app_falsch"})).status_code == 401
    assert (await c.get("/api/v1/status", headers={"authorization": "Bearer sitzung"})).status_code == 401
    assert len(gefragt) == 1                                # abgelehnt wird, bevor die App etwas zusammenstellt


async def test_reihenfolge_grenze_und_zeitraum(umgebung):
    geruest, c, eintraege, gefragt, _ = umgebung
    await geruest.einstellungen.aendern({"status_teilen": ["Andere"]})
    heute = date.today()
    frueh = datetime(heute.year, heute.month, heute.day, 8, tzinfo=UTC)
    eintraege += [eintrag("offen"), eintrag("spaet", Statusart.TERMIN, beginn=frueh + timedelta(hours=3)),
                  eintrag("frueh", Statusart.TERMIN, beginn=frueh), eintrag("frist", Statusart.FRIST, tag=heute),
                  eintrag("morgen", Statusart.FRIST, tag=heute + timedelta(days=1))]
    r = (await c.get("/api/v1/status", params={"tage": 3}, headers=ANDERE)).json()
    assert [e["kennung"] for e in r["eintraege"]] == ["frist", "frueh", "spaet", "morgen", "offen"]
    assert gefragt == [(heute, heute + timedelta(days=3))]
    eintraege += [eintrag(f"n{i}") for i in range(EINTRAEGE_HOECHSTENS)]
    r = (await c.get("/api/v1/status", headers=ANDERE)).json()
    assert len(r["eintraege"]) == EINTRAEGE_HOECHSTENS and r["gesamt"] == EINTRAEGE_HOECHSTENS + 5
    assert (await c.get("/api/v1/status", params={"tage": 400}, headers=ANDERE)).status_code == 422


async def test_lesen_mit_grund(umgebung, tmp_path: Path):
    geruest, _, eintraege, _, wolke = umgebung
    leser = Geruest(name="Andere", kennung="andere", rolle="liest", fassung="0.1.0", daten=tmp_path / "leser",
                    einstellungen=ProbeEinstellungen, transport=httpx.MockTransport(wolke.rufen))
    await leser.starten()
    await leser.einstellungen.aendern({"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_andere"})
    try:
        with pytest.raises(VerbundFehler, match="teilt den Status nicht mit Andere"):
            await status_lesen(leser.verbund, "http://ziel.test")
        await geruest.einstellungen.aendern({"status_teilen": ["Andere"]})
        eintraege.append(eintrag("a", Statusart.FRIST, tag=date.today()))
        bericht = await status_lesen(leser.verbund, "http://ziel.test", tage=2)
        assert bericht.name == "Merkhilfe" and bericht.eintraege[0].titel == "Eintrag a"
        wolke.antwort = httpx.Response(404, json={"detail": "Nicht gefunden"})
        with pytest.raises(VerbundFehler, match="teilt noch keinen Status"):
            await status_lesen(leser.verbund, "http://ziel.test")
        wolke.antwort = httpx.Response(200, json={"etwas": "anderes"})
        with pytest.raises(VerbundFehler, match="nicht lesen kann"):
            await status_lesen(leser.verbund, "http://ziel.test")
    finally:
        await leser.stoppen()


def test_eintrag_und_falsche_einstellungen(tmp_path: Path):
    beginn = datetime(2026, 12, 24, 9, 30, tzinfo=UTC)
    assert eintrag("t", Statusart.TERMIN, beginn=beginn).tag == beginn.date()
    with pytest.raises(ValidationError):
        eintrag("f", Statusart.FRIST)                       # eine Frist ohne Tag ist keine
    with pytest.raises(ValidationError):
        eintrag("t", Statusart.TERMIN, beginn=datetime(2026, 12, 24, 9))        # ohne Zeitzone nicht eindeutig
    geruest = Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path, einstellungen=ProbeEinstellungen)
    with pytest.raises(TypeError):
        status_teilen(geruest, lambda von, bis: None)
