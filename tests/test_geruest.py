"""Gerüst einer App gegen nachgestellte Kellerwolke und Leitstelle: erste Einrichtung (nur lokal, nur einmal),
Besitzer aus dem App-Schlüssel, Anmeldung nur für erlaubte Konten, Verbindungen, Protokoll der Ereignisse,
geschützte Bausteine, Auslieferung der Oberfläche."""

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
from pydantic import Field

from appkern.app import Geruest, Grundeinstellungen, Verbindung


class ProbeEinstellungen(Grundeinstellungen):
    sprache: str = Field("de", title="Sprache")


#: App-Schlüssel der nachgestellten Kellerwolke: Zugang (App) und Konto; kw_app_gut ist der dieser App
APP_SCHLUESSEL = {"kw_app_gut": ("Probe", "chef"), "kw_app_andere": ("Andere", "chef")}


class Wolke:
    """Kellerwolke (Ablage und Anmeldung) und Leitstelle in einem Schein."""

    def __init__(self):
        self.sitzungen: dict[str, str] = {}
        self.kellerwolke_weg = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        pfad = request.url.path
        if request.url.host == "weg.test" or (request.url.host == "kw.test" and self.kellerwolke_weg):
            raise httpx.ConnectError("All connection attempts failed")
        if request.url.host == "kw.test":
            if pfad == "/api/v1/ablage/ich":
                zugang = APP_SCHLUESSEL.get(request.headers.get("authorization", "").removeprefix("Bearer "))
                if zugang is None:
                    return httpx.Response(401, json={"detail": "App-Schlüssel fehlt, ist unbekannt oder gesperrt"})
                return httpx.Response(200, json={"app": zugang[0], "konto": zugang[1], "rechte": []})
            if pfad == "/api/v1/auth/login":
                e = json.loads(request.content)
                if e["passwort"] != "geheim":
                    return httpx.Response(401, json={"detail": "Anmeldung fehlgeschlagen"})
                token = f"t_{e['kennung']}_{len(self.sitzungen)}"
                self.sitzungen[token] = e["kennung"]
                return httpx.Response(200, json={"token": token, "benutzer": self._b(e["kennung"])})
            if pfad == "/api/v1/auth/status":
                name = self.sitzungen.get(request.headers.get("x-kellerwolke-sitzung", ""))
                return httpx.Response(200, json={"angemeldet": bool(name), "benutzer": self._b(name) if name else None})
            if pfad == "/api/v1/auth/logout":
                self.sitzungen.pop(request.headers.get("x-kellerwolke-sitzung", ""), None)
                return httpx.Response(204)
        if request.url.host == "haengt.test":
            return self._haengen()
        if request.url.host == "ls.test" and pfad == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": "gross", "x-leitstelle": {"name": "Groß", "faehigkeiten": ["text"], "geladen": True, "knoten": "studio"}},
                {"id": "klangwerk-hoeren", "x-leitstelle": {"name": "Whisper Large V3", "aufgabe": "Spracherkennung", "faehigkeiten": ["hoeren"]}}]})
        if request.url.host == "ls.test" and pfad == "/v1/einschaetzung":
            wunsch = json.loads(request.content)
            return httpx.Response(200, json={"sofort": False, "wartezeit_s": 30.0, "rechner": "studio", "vor_dir": 1,
                                             "grund": f"belegt ({wunsch['model']}, wichtig={wunsch['wichtig']})", "wichtige": []})
        return httpx.Response(404, json={"detail": "nicht da"})

    @staticmethod
    def _b(name):
        return {"id": {"chef": "1", "gast": "2"}[name], "name": name, "rolle": "mitglied", "aktiv": True}

    @staticmethod
    async def _haengen() -> httpx.Response:
        await asyncio.sleep(3600)
        return httpx.Response(200)


@pytest.fixture
async def umgebung(tmp_path: Path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<!doctype html><head><title>Probe</title><meta name="app-fassung" content="0.0.9" /></head>')
    (dist / "assets" / "a.js").write_text("1")
    geruest = Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                      einstellungen=ProbeEinstellungen, oberflaeche=dist, transport=httpx.MockTransport(Wolke()))
    app = geruest.fastapi()
    geruest.oberflaeche_ausliefern(app, seiten=["lesen"])
    await geruest.starten()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        yield geruest, app, client
    await geruest.stoppen()


async def test_einrichtung_anmeldung_verbindungen_protokoll(umgebung):
    geruest, app, c = umgebung
    info = (await c.get("/api/v1/app")).json()
    assert info["einrichtung_noetig"] and info["name"] == "Probe" and info["appkern"]
    assert info["auftraege_laufend"] == 0                    # nur die Zahl, für das Ausrollen ohne Abbruch
    assert (await c.get("/api/v1/verbindungen")).status_code == 401
    assert (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).status_code == 503

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.168.1.57", 5)), base_url="http://t") as fremd:
        r = await fremd.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
        assert r.status_code == 403
    r = await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test/", "kellerwolke_schluessel": "kw_app_falsch"})
    assert r.status_code == 422 and "kennt diesen App-Schlüssel nicht" in r.json()["detail"]
    r = await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://weg.test", "kellerwolke_schluessel": "kw_app_gut"})
    assert r.status_code == 422 and "nicht erreichbar" in r.json()["detail"]
    r = await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test/", "kellerwolke_schluessel": "kw_app_gut"})
    assert r.status_code == 200 and r.json()["besitzer"] == "chef" and not r.json()["einrichtung_noetig"]
    assert r.json()["kellerwolke"] == "http://kw.test" and "kw_app" not in r.text
    assert (await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "x", "kellerwolke_schluessel": "y"})).status_code == 409

    assert (await c.post("/api/v1/anmeldung", json={"kennung": "gast", "passwort": "geheim"})).status_code == 403
    h = {"X-Kellerwolke-Sitzung": (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]}
    assert (await c.get("/api/v1/ich", headers=h)).json()["name"] == "chef"
    # das Schema für die Seite Schnittstelle nur angemeldet (WIKI-78)
    assert (await c.get("/api/v1/schnittstelle")).status_code == 401
    assert "/api/v1/app" in (await c.get("/api/v1/schnittstelle", headers=h)).json()["paths"]
    # die Oberfläche meldet ihre Adresse; eingetragen wird die erste, Unsinn gar nicht
    assert (await c.post("/api/v1/adresse", json={"adresse": "https://app.test:8631"})).status_code == 401
    assert (await c.post("/api/v1/adresse", headers=h, json={"adresse": "javascript:alert(1)"})).status_code == 422
    assert (await c.post("/api/v1/adresse", headers=h, json={"adresse": "https://app.test:8631/pfad"})).status_code == 422
    assert (await c.post("/api/v1/adresse", headers=h, json={"adresse": "https://app.test:8631"})).json()["adresse"] == "https://app.test:8631"
    assert (await c.post("/api/v1/adresse", headers=h, json={"adresse": "http://anders.test"})).json()["adresse"] == "https://app.test:8631"
    assert geruest.einstellungen.stand.adresse == "https://app.test:8631"
    verbindungen = {v["name"]: v for v in (await c.get("/api/v1/verbindungen", headers=h)).json()}
    assert verbindungen["Kellerwolke"]["ok"] and verbindungen["Kellerwolke"]["meldung"] == "Apps/Probe"
    assert not verbindungen["Leitstelle"]["ok"] and verbindungen["Leitstelle"]["meldung"] == "nicht eingerichtet"

    r = await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {
        "leitstelle_adresse": "http://ls.test", "leitstelle_schluessel": "ls_x", "weitere_konten": ["gast"]}})
    assert r.status_code == 200
    assert geruest.leitstelle is not None
    verbindungen = {v["name"]: v for v in (await c.get("/api/v1/verbindungen", headers=h)).json()}
    assert verbindungen["Leitstelle"]["ok"] and verbindungen["Leitstelle"]["meldung"] == "2 Modelle und Dienste"
    assert (await c.post("/api/v1/anmeldung", json={"kennung": "gast", "passwort": "geheim"})).status_code == 200

    ereignisse = [e["ereignis"] for e in (await c.get("/api/v1/protokoll", headers=h)).json()["eintraege"]]
    for e in ("app.eingerichtet", "anmeldung.angemeldet", "anmeldung.abgewiesen", "einstellung.geaendert"):
        assert e in ereignisse
    texte = json.dumps((await c.get("/api/v1/protokoll", headers=h)).json())
    assert "ls_x" not in texte and "kw_app_gut" not in texte and "geheim" not in texte

    assert (await c.get("/api/v1/auftraege")).status_code == 401
    assert (await c.get("/api/v1/auftraege", headers=h)).json()["gesamt"] == 0
    assert (await c.get("/api/v1/einstellungen")).status_code == 401
    await c.post("/api/v1/anmeldung/abmelden", headers=h)
    assert (await c.get("/api/v1/ich", headers=h)).status_code == 401


async def test_oberflaeche_ausliefern(umgebung):
    _, _, c = umgebung
    assert "Probe" in (await c.get("/")).text
    assert "Probe" in (await c.get("/auftraege/irgendwo")).text                 # Seiten der Oberfläche
    r = await c.get("/assets/a.js")
    assert r.text == "1" and "immutable" in r.headers["cache-control"]
    assert (await c.get("/api/v1/gibtsnicht")).status_code == 404
    for datei in ("/manifest.webmanifest", "/assets/fehlt.js", "/favicon.ico", "/irgendwo/bild.PNG", "/sonst/seite.php"):
        assert (await c.get(datei)).status_code == 404, datei          # fehlende Datei, nie die Startseite
    for seite in ("/transkripte/abc/12.5", "/einstellungen/verbindungen", "/a.b/c", "/lesen/buch/function.array-map.php",
                  "/lesen/buch/language.types.array"):
        r = await c.get(seite)
        assert r.status_code == 200 and "Probe" in r.text, seite        # Seiten ohne Dateiendung bleiben Seiten
    assert (await c.get("/../../etc/passwd")).status_code in (200, 404)        # nie außerhalb der Oberfläche
    assert "root:" not in (await c.get("/%2e%2e/%2e%2e/etc/passwd")).text


async def test_oberflaeche_sendet_bildtypen_unabhaengig_vom_system(umgebung):
    """WebP und Co. kommen mit ihrem Typ, auch wo das System sie nicht kennt (schlanke Abbilder ohne /etc/mime.types)."""
    import mimetypes

    geruest, _, c = umgebung
    (geruest.oberflaeche / "hilfe").mkdir()
    for name in ("bild.webp", "bild.avif", "app.webmanifest"):
        (geruest.oberflaeche / "hilfe" / name).write_bytes(b"x")
    assert (await c.get("/hilfe/bild.webp")).headers["content-type"] == "image/webp"
    assert (await c.get("/hilfe/bild.avif")).headers["content-type"] == "image/avif"
    assert (await c.get("/hilfe/app.webmanifest")).headers["content-type"].startswith("application/manifest+json")
    assert mimetypes.guess_type("x.webp")[0] == "image/webp"


async def test_hausstelle_wird_gefunden_und_geladen(tmp_path: Path, monkeypatch):
    import certifi

    from appkern.app.geruest import hausstelle
    (tmp_path / "rootCA.pem").write_text(Path(certifi.where()).read_text())
    monkeypatch.setenv("CAROOT", str(tmp_path))
    assert hausstelle() == tmp_path / "rootCA.pem"
    geruest = Geruest(name="P", kennung="p", rolle="r", fassung="0", daten=tmp_path / "d", einstellungen=ProbeEinstellungen)
    await geruest.db.oeffnen()
    await geruest.einstellungen.starten()
    assert geruest.tls_pruefung().cert_store_stats()["x509_ca"] > 0
    await geruest.einstellungen.aendern({"ca_datei": str(tmp_path / "gibtsnicht.pem")})
    with pytest.raises(OSError):
        geruest.tls_pruefung()
    await geruest.db.schliessen()


async def test_begleiter_leben_mit_dem_geruest(tmp_path: Path):
    from appkern.app import Begleiter

    ablauf: list[str] = []

    class Abgleich(Begleiter):
        def __init__(self, name: str, geruest: Geruest):
            self.name, self.geruest = name, geruest

        async def starten(self):
            ablauf.append(f"{self.name}.starten")

        async def verbunden(self):
            ablauf.append(f"{self.name}.verbunden:{self.geruest.kellerwolke is not None}")

        async def stoppen(self):
            ablauf.append(f"{self.name}.stoppen")

    class Kaputt(Begleiter):
        async def starten(self):
            raise RuntimeError("kaputt")

    geruest = Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                      einstellungen=ProbeEinstellungen, transport=httpx.MockTransport(Wolke()))
    geruest.begleiter_anmelden(Abgleich("a", geruest), Kaputt(), Abgleich("b", geruest))
    await geruest.starten()
    with pytest.raises(RuntimeError):
        geruest.begleiter_anmelden(Abgleich("c", geruest))
    await geruest.einstellungen.aendern({"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    await geruest.stoppen()
    assert ablauf == ["a.starten", "b.starten", "a.verbunden:False", "b.verbunden:False",
                      "a.verbunden:True", "b.verbunden:True", "b.stoppen", "a.stoppen"]


async def test_langsamer_start_sagt_welcher_schritt(tmp_path: Path, monkeypatch, caplog):
    """Erst nach dem Start nimmt der Server Anfragen an: dauert er lange, nennen Log und Protokoll die Schritte."""
    from appkern.app import Begleiter
    from appkern.app import geruest as modul

    class Langsam(Begleiter):
        async def starten(self):
            await asyncio.sleep(0.05)

    monkeypatch.setattr(modul, "START_MELDEN_S", 0.03)
    geruest = Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                      einstellungen=ProbeEinstellungen, transport=httpx.MockTransport(Wolke()))
    geruest.begleiter_anmelden(Langsam())
    await geruest.starten()
    eintrag = (await geruest.db.zeilen("SELECT text, daten FROM protokoll WHERE ereignis = 'app.start_langsam'"))[0]
    await geruest.stoppen()
    assert eintrag["text"].startswith("Der Start brauchte") and "am längsten: Langsam.starten" in eintrag["text"]
    schritte = [n for n, _ in json.loads(eintrag["daten"])["schritte"]]
    assert schritte[:5] == ["Datenbank", "Einstellungen", "Protokoll", "Anmeldung", "Zugänge"]
    assert {"Langsam.starten", "Langsam.verbunden", "Aufträge"} <= set(schritte)
    assert any("Der Start brauchte" in r.getMessage() for r in caplog.records)


async def test_schneller_start_meldet_nichts(tmp_path: Path):
    geruest = Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                      einstellungen=ProbeEinstellungen, transport=httpx.MockTransport(Wolke()))
    await geruest.starten()
    zeilen = await geruest.db.zeilen("SELECT 1 FROM protokoll WHERE ereignis = 'app.start_langsam'")
    await geruest.stoppen()
    assert not zeilen


async def test_angebote_fuer_verbindungen_und_leitstelle(umgebung):
    geruest, app, c = umgebung
    await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    h = {"X-Kellerwolke-Sitzung": (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]}
    felder = {f["name"]: f for f in (await c.get("/api/v1/einstellungen", headers=h)).json()}
    assert felder["kellerwolke_adresse"]["angebot"] and felder["ca_datei"]["angebot"]
    kw = (await c.get("/api/v1/einstellungen/angebot/kellerwolke_adresse", headers=h)).json()
    assert kw["optionen"][0] == {"wert": "http://kw.test", "titel": "http://kw.test", "hinweis": "eingetragen"}
    assert kw["stand"] == "verbunden: Apps/Probe"
    hoeren = geruest.leitstelle_angebot("hoeren")
    assert (await hoeren()).stand.startswith("Leitstelle noch nicht eingerichtet")
    await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {"leitstelle_adresse": "http://ls.test", "leitstelle_schluessel": "ls_x"}})
    angebot = await hoeren()
    # HELF-84: der echte Modellname als Titel, die Aufgabe klein dahinter; gewählt und gespeichert wird weiter die Kennung,
    # eine gespeicherte Auswahl ("klangwerk-hoeren") gilt also unverändert
    assert [(o.wert, o.titel, o.aufgabe) for o in angebot.optionen] == [("klangwerk-hoeren", "Whisper Large V3", "Spracherkennung")]
    assert angebot.stand == ""
    text = await geruest.leitstelle_angebot("text")()
    assert [(o.wert, o.titel, o.hinweis) for o in text.optionen] == [("gross", "Groß", "geladen auf studio")], "kein leerer Wert"
    assert (await geruest.leitstelle_angebot("musik")()).stand == "Die Leitstelle bietet dieser App dafür nichts an"
    # LS-28: Rechner eines gewählten Modells: "Leitstelle entscheidet" und die Rechner, auf denen es liegt (Kennung als Wert)
    rechner = await geruest.leitstelle_rechner_angebot(lambda: "gross")()
    assert [(o.wert, o.titel, o.hinweis) for o in rechner.optionen] == [("", "Leitstelle entscheidet", ""), ("studio", "studio", "geladen")]
    weg = await geruest.leitstelle_rechner_angebot(lambda: "gibt-es-nicht")()
    assert [o.wert for o in weg.optionen] == [""] and "keinem Rechner" in weg.stand


async def test_oberflaeche_meldet_ihre_gebaute_fassung(umgebung):
    geruest, app, c = umgebung
    assert (await c.get("/api/v1/app")).json()["oberflaeche"] == "0.0.9"     # gebaut für eine ältere Fassung als 0.1.0
    eintraege = (await c.get("/api/v1/protokoll")).status_code
    assert eintraege == 401                                                  # Protokoll bleibt geschützt
    ereignisse = [e.ereignis for e in (await geruest.protokoll.liste()).eintraege]
    assert "app.oberflaeche_veraltet" in ereignisse
    (geruest.oberflaeche / "index.html").write_text('<head><meta name="app-fassung" content="0.1.0" /></head>')
    import os
    os.utime(geruest.oberflaeche / "index.html", (1, 1))
    assert (await c.get("/api/v1/app")).json()["oberflaeche"] == "0.1.0"


async def test_geduld_bei_ausfall_aus_den_einstellungen(umgebung):
    """Die Einstellung "Geduld bei Ausfall" (Minuten, Gruppe Verbindungen) gilt beim Start und nach jeder Änderung für
    alle geduldigen Aufrufe der App."""
    from appkern.leitstelle import geduld, geduld_setzen
    from appkern.leitstelle.geduld import GEDULD_S
    geruest, _app, _c = umgebung
    try:
        feld = geruest.einstellungen.modell.model_fields["leitstelle_geduld_min"]
        assert feld.title == "Geduld bei Ausfall" and feld.default == 30 and feld.json_schema_extra["gruppe"] == "Verbindungen"
        assert geduld() == 30 * 60
        await geruest.einstellungen.aendern({"leitstelle_geduld_min": 5})
        assert geduld() == 5 * 60
    finally:
        geduld_setzen(GEDULD_S)


async def test_einrichtung_von_anderswo_mit_einrichtungscode(umgebung):
    """Hinter Vorschaltdienst oder Docker kommt keine Anfrage vom Rechner selbst (Lehre 34): dann gilt der einmalige Code
    aus der Datei am Rechner (Modus 0600); App-Angaben nennen nur den Ort, nach der Einrichtung ist die Datei weg."""
    geruest, app, c = umgebung
    datei = geruest.daten / "einrichtungscode"
    assert datei.is_file() and (datei.stat().st_mode & 0o777) == 0o600
    code = datei.read_text().strip()
    info = (await c.get("/api/v1/app")).json()
    assert info["einrichtungscode"] == str(datei) and code not in json.dumps(info)
    eingabe = {"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("172.25.0.3", 5)), base_url="http://t") as fremd:
        ohne = await fremd.post("/api/v1/einrichtung", json=eingabe)
        assert ohne.status_code == 403 and str(datei) in ohne.json()["detail"]
        falsch = await fremd.post("/api/v1/einrichtung", json={**eingabe, "einrichtungscode": "AAAA-BBBB-CCCC-DDDD"})
        assert falsch.status_code == 403 and "stimmt nicht" in falsch.json()["detail"]
        r = await fremd.post("/api/v1/einrichtung", json={**eingabe, "einrichtungscode": code.lower().replace("-", " ")})
        assert r.status_code == 200, r.text
        assert not r.json()["einrichtung_noetig"] and r.json()["einrichtungscode"] is None
    assert not datei.exists()
    protokoll = (await c.get("/api/v1/protokoll", headers={"X-Kellerwolke-Sitzung": (await c.post(
        "/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]})).text
    assert "einrichtungscode" in protokoll and code not in protokoll         # der Ort steht drin, der Code nie


def test_einrichtungscode_sperrt_nach_falschen_versuchen(tmp_path):
    from appkern.app.einrichtungscode import Einrichtungscode, Gesperrt

    jetzt = [1000.0]
    e = Einrichtungscode(tmp_path / "code", "~/.app/code", versuche=3, sperre_s=600, uhr=lambda: jetzt[0])
    e.erzeugen()
    richtig = (tmp_path / "code").read_text().strip()
    assert len(richtig) == 19 and richtig.count("-") == 3 and not set(richtig.replace("-", "")) & set("01OIL")
    assert [e.pruefen("falsch") for _ in range(3)] == [False, False, False]
    with pytest.raises(Gesperrt) as g:
        e.pruefen(richtig)                                   # gesperrt, auch für den richtigen Code
    assert 0 < g.value.sekunden <= 600
    jetzt[0] += 601
    assert e.pruefen(richtig)
    e.entfernen()
    assert not (tmp_path / "code").exists() and not e.aktiv and e.pruefen(richtig) is False


async def test_anmeldung_traegt_durch_einen_ausfall_der_kellerwolke(umgebung):
    """Ist die Kellerwolke weg, bleibt die App mit einer früher bestätigten Anmeldung bedienbar (sonst wäre man
    ausgesperrt und könnte nicht einmal ihre Adresse berichtigen): Einstellungen lesen und ändern, Verbindungen zeigen
    die Kellerwolke als nicht erreichbar. Neue Anmeldungen und nie bestätigte Token gehen nicht."""
    geruest, app, c = umgebung
    wolke = geruest._transport.handler
    await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    assert geruest.anmeldung.ausfall_s == 24 * 3600                       # Vorgabe der Einstellung: 24 Stunden
    geruest.anmeldung.merken_s = 0                                        # jede Anfrage fragt die Kellerwolke
    h = {"X-Kellerwolke-Sitzung": (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]}
    wolke.kellerwolke_weg = True
    assert (await c.get("/api/v1/einstellungen", headers=h)).status_code == 200
    kw = {v["name"]: v for v in (await c.get("/api/v1/verbindungen", headers=h)).json()}["Kellerwolke"]
    assert not kw["ok"] and "nicht erreichbar" in kw["meldung"]
    r = await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {"kellerwolke_adresse": "http://weg.test"}})
    assert r.status_code == 200                                          # auch eine falsche Adresse sperrt nicht aus
    assert (await c.get("/api/v1/ich", headers=h)).json()["name"] == "chef"
    assert (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).status_code == 503
    assert (await c.get("/api/v1/ich", headers={"X-Kellerwolke-Sitzung": "t_nie"})).status_code == 503
    wolke.kellerwolke_weg = False
    r = await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {"kellerwolke_adresse": "http://kw.test"}})
    assert r.status_code == 200
    kw = {v["name"]: v for v in (await c.get("/api/v1/verbindungen", headers=h)).json()}["Kellerwolke"]
    assert kw["ok"]
    await geruest.einstellungen.aendern({"anmeldung_ausfall_h": 2})
    assert geruest.anmeldung.ausfall_s == 2 * 3600


async def test_start_ohne_kellerwolke_sperrt_andere_apps_nicht_dauerhaft_aus(tmp_path: Path):
    """Startet die App, während die Kellerwolke noch nicht erreichbar ist (etwa nach einem Neustart des Rechners),
    kennt sie ihren Besitzer nicht. Ist die Kellerwolke wieder da, fragt die erste Anfrage einer anderen App mit ihrem
    App-Schlüssel den eigenen Zugang neu ab, statt sie für immer mit 401 abzuweisen (HELF-199: die Vertonung wies so
    das Vorlesen der Pinnwand ab, bis ein Mensch die Vertonung öffnete)."""
    wolke = Wolke()

    def bauen() -> Geruest:
        return Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                       einstellungen=ProbeEinstellungen, transport=httpx.MockTransport(wolke))

    erste = bauen()
    await erste.starten()
    await erste.einstellungen.aendern({"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    assert erste.besitzer == "chef"
    await erste.stoppen()

    wolke.kellerwolke_weg = True
    geruest = bauen()
    app = geruest.fastapi()
    await geruest.starten()
    try:
        assert geruest.besitzer is None
        andere = {"Authorization": "Bearer kw_app_andere"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.get("/api/v1/verbindungen", headers=andere)).status_code == 503    # ehrlich: Kellerwolke weg
            wolke.kellerwolke_weg = False
            assert (await c.get("/api/v1/verbindungen", headers=andere)).status_code == 200
            assert geruest.besitzer == "chef"
            assert (await c.get("/api/v1/verbindungen", headers={"Authorization": "Bearer kw_app_fremd"})).status_code == 401
    finally:
        await geruest.stoppen()


async def test_start_ohne_kellerwolke_holt_den_besitzer_im_hintergrund_nach(tmp_path: Path, monkeypatch):
    """Startet die App, während die Kellerwolke noch nicht erreichbar ist, fragt sie im Hintergrund nach, bis die
    Kellerwolke antwortet. Danach geht auch eine Anmeldung ohne Sitzung wieder (der eigene App-Schlüssel des Besitzers,
    etwa des Helfers), ohne dass erst eine andere App oder die Verbindungsanzeige den Besitzer nachträgt (HELF-500: die
    Pinnwand wies nach einem Neustart des Pi jede Anmeldung ab)."""
    monkeypatch.setattr("appkern.app.geruest.BESITZER_NACHFRAGEN_S", 0.01)
    wolke = Wolke()

    def bauen() -> Geruest:
        return Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                       einstellungen=ProbeEinstellungen, transport=httpx.MockTransport(wolke))

    erste = bauen()
    await erste.starten()
    await erste.einstellungen.aendern({"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    await erste.stoppen()

    wolke.kellerwolke_weg = True
    geruest = bauen()
    await geruest.starten()
    try:
        assert geruest.besitzer is None
        await asyncio.sleep(0.05)
        assert geruest.besitzer is None                       # Kellerwolke noch weg: weiter unbekannt, keine Ausnahme
        wolke.kellerwolke_weg = False
        for _ in range(100):
            if geruest.besitzer is not None:
                break
            await asyncio.sleep(0.01)
        assert geruest.besitzer == "chef"
        assert (await geruest.anmeldung.pruefen("kw_app_gut")) is not None
        assert geruest._besitzer_nachfrage is not None and geruest._besitzer_nachfrage.done()
    finally:
        await geruest.stoppen()


async def test_schnittstellendoku_nur_in_der_entwicklung(tmp_path: Path, monkeypatch):
    """Ohne Anmeldung zeigt die App ihren Aufbau nicht (/docs, /redoc, /openapi.json); mit
    PROBE_SCHNITTSTELLEN_DOKU=1 schon. Das Schema im Code (app.openapi()) gibt es immer."""
    def bauen():
        geruest = Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                          einstellungen=ProbeEinstellungen, transport=httpx.MockTransport(Wolke()))
        app = geruest.fastapi()
        geruest.oberflaeche_ausliefern(app)
        return app

    monkeypatch.delenv("PROBE_SCHNITTSTELLEN_DOKU", raising=False)
    app = bauen()
    assert "/api/v1/app" in app.openapi()["paths"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        for pfad in ("/docs", "/redoc", "/openapi.json"):
            r = await c.get(pfad)
            assert "swagger" not in r.text.lower() and "redoc" not in r.text.lower() and '"paths"' not in r.text, pfad
    monkeypatch.setenv("PROBE_SCHNITTSTELLEN_DOKU", "1")
    app = bauen()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert "swagger" in (await c.get("/docs")).text.lower()
        assert "/api/v1/app" in (await c.get("/openapi.json")).json()["paths"]


async def test_verbindungen_antworten_rasch_auch_wenn_eine_haengt(umgebung, monkeypatch):
    """Beide Prüfungen laufen nebeneinander und höchstens PRUEFEN_S; eine hängende Leitstelle hält die Antwort nicht
    auf (sonst hinge auch das Erneut-Prüfen der Oberfläche)."""
    import appkern.app.geruest as geruest_modul
    geruest, app, c = umgebung
    monkeypatch.setattr(geruest_modul, "PRUEFEN_S", 0.3)
    await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    h = {"X-Kellerwolke-Sitzung": (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]}
    await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {"leitstelle_adresse": "http://haengt.test",
                                                                      "leitstelle_schluessel": "ls_x"}})
    beginn = time.perf_counter()
    verbindungen = {v["name"]: v for v in (await c.get("/api/v1/verbindungen", headers=h)).json()}
    assert time.perf_counter() - beginn < 1.5
    assert verbindungen["Kellerwolke"]["ok"]
    assert not verbindungen["Leitstelle"]["ok"] and "antwortet nicht binnen" in verbindungen["Leitstelle"]["meldung"]
    assert verbindungen["Leitstelle"]["adresse"] == "http://haengt.test"


async def test_weitere_verbindungen_und_farbe(umgebung):
    """Eine App meldet weitere Verbindungen (andere Apps, Dienste am Mac); sie stehen neben Kellerwolke und Leitstelle,
    eine scheiternde Prüfung wird eine gestörte Verbindung statt eines Fehlers."""
    from appkern.app.geruest import Verbindung
    geruest, _, c = umgebung

    async def fundus() -> Verbindung:
        return Verbindung(name="Fundus", ok=True, adresse="https://fundus.test", meldung="21 Werkzeuge")

    async def kaputt() -> Verbindung:
        raise RuntimeError("weg")

    geruest.verbindung_anmelden("Fundus", fundus)
    geruest.verbindung_anmelden("Befehlsdienst", kaputt)
    assert (await c.get("/api/v1/app")).json()["farbe"] == "#2f7ce0"
    assert (await c.get("/api/v1/app")).json()["symbolbild"] == ""          # ohne Bild: Zeichen im Kasten
    geruest.symbolbild = "/favicon.svg"
    assert (await c.get("/api/v1/app")).json()["symbolbild"] == "/favicon.svg"
    await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    h = {"X-Kellerwolke-Sitzung": (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]}
    liste = (await c.get("/api/v1/verbindungen", headers=h)).json()
    assert [v["name"] for v in liste] == ["Kellerwolke", "Leitstelle", "Fundus", "Befehlsdienst"]
    assert liste[2]["ok"] and liste[2]["meldung"] == "21 Werkzeuge"
    assert not liste[3]["ok"] and "RuntimeError" in liste[3]["meldung"]



async def test_einschaetzung_fuer_den_knopf_wichtig(umgebung):
    """LS-23: die Oberfläche fragt über das Backend (der Schlüssel bleibt dort), was die Leitstelle mit einem wichtigen
    Auftrag täte; die Antwort trägt die Einstellung "Wichtig bestätigen" der App."""
    geruest, app, c = umgebung
    await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
    h = {"X-Kellerwolke-Sitzung": (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]}
    assert (await c.post("/api/v1/leitstelle/einschaetzung", headers=h, json={"modell": "gross"})).status_code == 409
    await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {"leitstelle_adresse": "http://ls.test", "leitstelle_schluessel": "ls_x"}})
    r = await c.post("/api/v1/leitstelle/einschaetzung", headers=h, json={"modell": "gross"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["bestaetigen"] is True and d["einschaetzung"]["grund"] == "belegt (gross, wichtig=True)"
    assert d["satz"] == "Wartet etwa 30 s auf studio: belegt (gross, wichtig=True); 1 vorher dran"
    await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {"leitstelle_wichtig_bestaetigen": False}})
    assert (await c.post("/api/v1/leitstelle/einschaetzung", headers=h, json={"modell": "gross"})).json()["bestaetigen"] is False
    assert (await c.post("/api/v1/leitstelle/einschaetzung", json={"modell": "gross"})).status_code == 401


# ----- Betriebsart ohne Anmeldung (WIKI-11) ----------------------------------------------------------------------------

from appkern.app.einstellungen import Anmeldeart, anmeldung_feld  # noqa: E402


class OffenEinstellungen(ProbeEinstellungen):
    """Eine App, die frisch ohne Anmeldung beginnt (wie Nachschlag aus dem öffentlichen Repo)."""
    anmeldung: Anmeldeart = anmeldung_feld("ohne")


def geruest_fuer(tmp_path: Path, einstellungen, wolke: Wolke) -> Geruest:
    return Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                   einstellungen=einstellungen, transport=httpx.MockTransport(wolke))


async def test_ohne_anmeldung_frisch_und_umstellen(tmp_path: Path):
    wolke = Wolke()
    geruest = geruest_fuer(tmp_path, OffenEinstellungen, wolke)
    app = geruest.fastapi()
    await geruest.starten()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.168.1.57", 5)), base_url="http://t") as c:
            info = (await c.get("/api/v1/app")).json()
            assert info["anmeldung"] == "ohne" and not info["einrichtung_noetig"] and info["ablage"] == "ordner"
            assert geruest.einstellungen.herkunft("anmeldung") == "gespeichert"        # beim ersten Start festgehalten
            assert not (tmp_path / "daten" / "einrichtungscode").exists()
            assert (await c.get("/api/v1/ich")).json()["id"] == "nutzer"
            assert (await c.get("/api/v1/einstellungen")).status_code == 200
            assert (await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test",
                                                              "kellerwolke_schluessel": "kw_app_gut"})).status_code == 409
            await geruest.ablage.schreiben("Notizen/a.md", b"a", inhaltstyp="text/markdown")
            assert (tmp_path / "daten" / "ablage" / "Notizen" / "a.md").read_bytes() == b"a"

            # auf Anmeldung nur mit einer Kellerwolke, die den Schlüssel kennt
            r = await c.patch("/api/v1/einstellungen", json={"werte": {"anmeldung": "kellerwolke"}})
            assert r.status_code == 422 and "Kellerwolke" in r.json()["detail"]
            r = await c.patch("/api/v1/einstellungen", json={"werte": {
                "anmeldung": "kellerwolke", "kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_falsch"}})
            assert r.status_code == 422 and "kennt diesen App-Schlüssel nicht" in r.json()["detail"]
            assert geruest.ohne_anmeldung() and geruest.kellerwolke is None              # nichts gespeichert
            # die Kellerwolke zuschalten ändert die Betriebsart nicht, nur die Ablage
            r = await c.patch("/api/v1/einstellungen", json={"werte": {
                "kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"}})
            assert r.status_code == 200 and geruest.ohne_anmeldung() and geruest.ablage.art == "kellerwolke"
            assert (await c.get("/api/v1/ich")).json()["id"] == "nutzer"
            r = await c.patch("/api/v1/einstellungen", json={"werte": {"anmeldung": "kellerwolke"}})
            assert r.status_code == 200
            info = (await c.get("/api/v1/app")).json()
            assert info["anmeldung"] == "kellerwolke" and not info["einrichtung_noetig"] and info["besitzer"] == "chef"
            assert (await c.get("/api/v1/ich")).status_code == 401
            assert (await c.get("/api/v1/einstellungen")).status_code == 401
            h = {"X-Kellerwolke-Sitzung": (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]}
            assert (await c.get("/api/v1/ich", headers=h)).json()["name"] == "chef"
            # und zurück: ausdrücklich, von einem angemeldeten Menschen
            assert (await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {"anmeldung": "ohne"}})).status_code == 200
            assert (await c.get("/api/v1/ich")).json()["id"] == "nutzer"
            ereignisse = [e["ereignis"] for e in (await c.get("/api/v1/protokoll")).json()["eintraege"]]
            assert "app.anmeldung" in ereignisse and "einstellung.geaendert" in ereignisse
    finally:
        await geruest.stoppen()


async def test_bestandsschutz_eine_eingerichtete_app_bleibt_mit_anmeldung(tmp_path: Path):
    """Bisher mit Anmeldung eingerichtet, dann eine Fassung mit der Vorgabe ohne Anmeldung: sie bleibt mit Anmeldung."""
    wolke = Wolke()
    alt = geruest_fuer(tmp_path, ProbeEinstellungen, wolke)
    app = alt.fastapi()
    await alt.starten()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test",
                                                          "kellerwolke_schluessel": "kw_app_gut"})).status_code == 200
    assert alt.einstellungen.herkunft("anmeldung") == "vorgabe"                 # mit Anmeldung als Vorgabe: nichts festzuhalten
    await alt.stoppen()

    neu = geruest_fuer(tmp_path, OffenEinstellungen, wolke)
    app = neu.fastapi()
    wolke.kellerwolke_weg = True                                               # auch wenn sie beim Start nicht antwortet
    await neu.starten()
    try:
        assert not neu.ohne_anmeldung() and neu.einstellungen.herkunft("anmeldung") == "gespeichert"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.get("/api/v1/app")).json()["anmeldung"] == "kellerwolke"
            assert (await c.get("/api/v1/ich")).status_code == 401              # ausgefallen heißt nie offen
            assert (await c.get("/api/v1/ich", headers={"X-Kellerwolke-Sitzung": "nie-bestaetigt"})).status_code == 503
    finally:
        await neu.stoppen()


async def test_betriebsart_aus_der_umgebung(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PROBE_ANMELDUNG", "ohne")
    geruest = geruest_fuer(tmp_path / "a", ProbeEinstellungen, Wolke())
    await geruest.starten()
    try:
        assert geruest.ohne_anmeldung() and geruest.einstellungen.herkunft("anmeldung") == "umgebung"
    finally:
        await geruest.stoppen()

    monkeypatch.delenv("PROBE_ANMELDUNG")
    monkeypatch.setenv("PROBE_FEST_ANMELDUNG", "kellerwolke")                   # etwa der Betrieb des Hauses
    geruest = geruest_fuer(tmp_path / "b", OffenEinstellungen, Wolke())
    app = geruest.fastapi()
    await geruest.starten()
    try:
        assert not geruest.ohne_anmeldung() and geruest.einrichtung_noetig
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await c.post("/api/v1/einrichtung", json={"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut"})
            h = {"X-Kellerwolke-Sitzung": (await c.post("/api/v1/anmeldung", json={"kennung": "chef", "passwort": "geheim"})).json()["token"]}
            assert (await c.patch("/api/v1/einstellungen", headers=h, json={"werte": {"anmeldung": "ohne"}})).status_code == 409
    finally:
        await geruest.stoppen()


async def test_wahlweise_verbindungen(tmp_path: Path):
    """Wahlweise Verbindungen (WIKI-11): ohne Anmeldung die Kellerwolke, die Leitstelle, wenn die App ohne sie auskommt,
    und angemeldete weitere; mit Anmeldung bleibt die Kellerwolke Pflicht."""
    geruest = Geruest(name="Probe", kennung="probe", rolle="probiert", fassung="0.1.0", daten=tmp_path / "daten",
                      einstellungen=OffenEinstellungen, transport=httpx.MockTransport(Wolke()), leitstelle_wahlweise=True)

    async def bildholer() -> Verbindung:
        return Verbindung(name="Bildholer", ok=False, meldung="nicht eingerichtet")

    async def pflicht() -> Verbindung:
        return Verbindung(name="Pflicht", ok=True, meldung="da")

    geruest.verbindung_anmelden("Bildholer", bildholer, wahlweise=True)
    geruest.verbindung_anmelden("Pflicht", pflicht)
    await geruest.starten()
    try:
        assert {v.name: v.wahlweise for v in await geruest.verbindungen()} == {
            "Kellerwolke": True, "Leitstelle": True, "Bildholer": True, "Pflicht": False}
        await geruest.einstellungen.aendern({"kellerwolke_adresse": "http://kw.test", "kellerwolke_schluessel": "kw_app_gut",
                                             "anmeldung": "kellerwolke"})
        assert not next(v for v in await geruest.verbindungen() if v.name == "Kellerwolke").wahlweise
    finally:
        await geruest.stoppen()
