"""Kellerwolke-Zugang gegen eine nachgestellte Ablage-Schnittstelle (httpx.MockTransport): Fehlerarten, Köpfe,
seitenweises Lesen, Bereiche, Herunterladen ohne halbe Dateien, Ereignisstrom und Neuverbinden."""

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from appkern.kellerwolke import (
    Kellerwolke, KellerwolkeFehler, NichtErreichbar, NichtGefunden, StandVeraltet, pfad_aus,
)

JETZT = datetime(2026, 10, 17, tzinfo=timezone.utc).isoformat()


def knoten_json(name="a.txt", typ="datei", **weiter):
    return {"id": str(uuid4()), "parent_id": None, "name": name, "typ": typ, "pfad": f"Apps/Test/{name}",
            "recht": "schreiben", "etag": "v1", "erstellt_am": JETZT, "geaendert_am": JETZT, **weiter}


def wolke(handler) -> Kellerwolke:
    return Kellerwolke("http://kw.test", "kw_app_geheim", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_schluessel_nie_in_der_ausgabe():
    assert "geheim" not in repr(Kellerwolke("http://kw.test", "kw_app_geheim"))


def test_pfad_aus():
    assert pfad_aus("Apps/Test", "Ton", "a b.wav") == "Apps/Test/Ton/a b.wav"
    assert pfad_aus("/x/", "", "y") == "x/y"
    for falsch in (("..",), ("a", "../b"), ("",)):
        with pytest.raises(ValueError):
            pfad_aus(*falsch)


async def test_fehlerarten_und_meldung():
    antworten = {"/api/v1/ablage/pfad": (404, {"detail": "Nicht gefunden"}),
                 "/api/v1/ablage/datei": (412, {"detail": "Die Datei wurde inzwischen geändert"}),
                 "/api/v1/ablage/ich": (503, {"detail": "Speicher nicht verfügbar"})}

    def handler(anfrage: httpx.Request):
        assert anfrage.headers["Authorization"] == "Bearer kw_app_geheim"
        status, inhalt = antworten[anfrage.url.path]
        return httpx.Response(status, json=inhalt)

    kw = wolke(handler)
    with pytest.raises(NichtGefunden):
        await kw.pfad("Apps/Test/fehlt")
    assert await kw.finden("Apps/Test/fehlt") is None
    with pytest.raises(StandVeraltet) as info:
        await kw.schreiben("Apps/Test/a.txt", b"x", stand="v0")
    assert info.value.status == 412 and "geändert" in info.value.meldung
    with pytest.raises(NichtErreichbar):
        await kw.mit_geduld(0).ich()


async def test_ohne_verbindung():
    def handler(anfrage):
        raise httpx.ConnectError("weg", request=anfrage)

    with pytest.raises(NichtErreichbar):
        await wolke(handler).mit_geduld(0).ich()


async def test_wartet_auf_die_kellerwolke(monkeypatch):
    """Startet die Kellerwolke noch (Neustart des Rechners), wartet ein Aufruf und versucht es erneut, statt abzubrechen."""
    import appkern.kellerwolke.zugang as z
    monkeypatch.setattr(z, "WARTEN_S", 0.01)
    versuche = []

    def handler(anfrage):
        versuche.append(anfrage.method)
        if len(versuche) < 3:
            raise httpx.ConnectError("startet noch", request=anfrage)
        return httpx.Response(200, json={"konto": "admin", "app": "Probe", "rechte": []})

    ich = await wolke(handler).mit_geduld(5).ich()
    assert len(versuche) == 3 and ich.app == "Probe"


async def test_geduld_endet_mit_fehler(monkeypatch):
    import appkern.kellerwolke.zugang as z
    monkeypatch.setattr(z, "WARTEN_S", 0.01)

    def handler(anfrage):
        raise httpx.ConnectError("weg", request=anfrage)

    with pytest.raises(NichtErreichbar):
        await wolke(handler).mit_geduld(0.05).ich()


async def test_schreiben_aus_datei_mit_laenge_und_stand(tmp_path: Path):
    datei = tmp_path / "ton.wav"
    datei.write_bytes(b"RIFF" + b"\x00" * 5000)
    gesehen = {}

    async def handler(anfrage: httpx.Request):
        gesehen["kopf"] = dict(anfrage.headers)
        gesehen["koerper"] = await anfrage.aread()
        gesehen["pfad"] = anfrage.url.params["pfad"]
        return httpx.Response(200, json=knoten_json("ton.wav", groesse=5004))

    k = await Kellerwolke("http://kw.test", "s", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
                          stueck=1000).schreiben("Apps/Test/ton.wav", datei, stand="v7", inhaltstyp="audio/wav")
    assert k.groesse == 5004 and gesehen["pfad"] == "Apps/Test/ton.wav"
    assert gesehen["koerper"] == datei.read_bytes()
    assert gesehen["kopf"]["content-length"] == "5004" and gesehen["kopf"]["if-match"] == '"v7"'
    assert gesehen["kopf"]["content-type"] == "audio/wav"


async def test_nur_neu_setzt_if_none_match():
    def handler(anfrage):
        assert anfrage.headers["if-none-match"] == "*" and "if-match" not in anfrage.headers
        return httpx.Response(200, json=knoten_json())

    await wolke(handler).schreiben("Apps/Test/a.txt", b"x", nur_neu=True)


def _abriss_beim_hochladen(vorhanden):
    """Wie die echte Kellerwolke bei großem Inhalt: das PUT reißt ab, statt die Ablehnung (412) zu liefern."""
    def handler(anfrage):
        if anfrage.method == "PUT":
            raise httpx.ReadError("")
        if vorhanden is None:
            return httpx.Response(404, json={"detail": "Nicht gefunden"})
        return httpx.Response(200, json=knoten_json(**vorhanden))
    return handler


async def test_nur_neu_abriss_bei_vorhandener_datei_ist_die_ablehnung():
    with pytest.raises(StandVeraltet) as fehler:
        await wolke(_abriss_beim_hochladen({})).schreiben("Apps/Test/a.txt", b"x" * 100, nur_neu=True)
    assert isinstance(fehler.value.__cause__, NichtErreichbar)


async def test_abriss_ohne_verletzte_vorbedingung_bleibt_abbruch_mit_art():
    with pytest.raises(NichtErreichbar, match=r"nicht erreichbar \(ReadError\)"):
        await wolke(_abriss_beim_hochladen(None)).schreiben("Apps/Test/a.txt", b"x", nur_neu=True)
    with pytest.raises(NichtErreichbar):
        await wolke(_abriss_beim_hochladen({"etag": "v7"})).schreiben("Apps/Test/a.txt", b"x", stand="v7")


async def test_stand_abriss_bei_geaenderter_datei_ist_die_ablehnung():
    with pytest.raises(StandVeraltet):
        await wolke(_abriss_beim_hochladen({"etag": "v8"})).schreiben("Apps/Test/a.txt", b"x", stand="v7")
    with pytest.raises(StandVeraltet):
        await wolke(_abriss_beim_hochladen({"etag": "v8"})).neue_version(uuid4(), b"x", stand="v7")


async def test_alle_kinder_seitenweise():
    gesamt = [knoten_json(f"d{i:04}.txt") for i in range(1200)]

    def handler(anfrage):
        ab, anzahl = int(anfrage.url.params["ab"]), int(anfrage.url.params["anzahl"])
        return httpx.Response(200, json=gesamt[ab:ab + anzahl])

    namen = [k.name async for k in wolke(handler).alle_kinder(uuid4())]
    assert len(namen) == 1200 and namen[0] == "d0000.txt" and namen[-1] == "d1199.txt"


async def test_lesen_mit_bereich():
    def handler(anfrage):
        assert anfrage.headers["range"] == "bytes=10-19"
        return httpx.Response(206, content=b"0123456789")

    assert b"".join([d async for d in wolke(handler).lesen(uuid4(), start=10, ende=19)]) == b"0123456789"


async def test_herunterladen_nie_halb(tmp_path: Path):
    class Abbruch(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"erster Teil"
            raise httpx.ReadError("Verbindung weg")

    def handler(anfrage):
        return httpx.Response(200, stream=Abbruch())

    ziel = tmp_path / "unter" / "datei.bin"
    with pytest.raises(NichtErreichbar):
        await wolke(handler).herunterladen(uuid4(), ziel)
    assert not ziel.exists() and list(ziel.parent.iterdir()) == []

    def gut(anfrage):
        return httpx.Response(200, content=b"vollstaendig")

    assert (await wolke(gut).herunterladen(uuid4(), ziel)).read_bytes() == b"vollstaendig"


def sse(*staende, ende=None) -> bytes:
    teile = [": lebt\n\n"]
    for bis in staende:
        daten = {"eintraege": [{"seq": bis, "knoten_id": str(uuid4()), "typ": "erstellt", "zeit": JETZT}],
                 "bis": bis, "luecke": False}
        teile.append(f"id: {bis}\nevent: aenderungen\ndata: {json.dumps(daten)}\n\n")
    if ende:
        teile.append(f"event: ende\ndata: {ende}\n\n")
    return "".join(teile).encode()


async def test_ereignisse_lesen_und_ende():
    def handler(anfrage):
        return httpx.Response(200, content=sse(5, 7, ende="Kein Recht mehr"),
                              headers={"content-type": "text/event-stream"})

    gesehen = []
    with pytest.raises(KellerwolkeFehler, match="Kein Recht mehr"):
        async for stand in wolke(handler).ereignisse(uuid4(), 0):
            gesehen.append(stand.bis)
    assert gesehen == [5, 7]


async def test_beobachten_verbindet_neu_und_setzt_fort(monkeypatch):
    import appkern.kellerwolke.zugang as zugang

    async def sofort(_s):
        return None

    monkeypatch.setattr(zugang.asyncio, "sleep", sofort)
    runden = []

    def handler(anfrage):
        seit = int(anfrage.url.params["seit"])
        runden.append(seit)
        if len(runden) == 1:
            return httpx.Response(200, content=sse(3), headers={"content-type": "text/event-stream"})
        if len(runden) == 2:
            raise httpx.ConnectError("Pi startet neu", request=anfrage)
        return httpx.Response(200, content=sse(9), headers={"content-type": "text/event-stream"})

    gesehen = []
    async for stand in wolke(handler).beobachten(uuid4(), 0):
        gesehen.append(stand.bis)
        if len(gesehen) == 2:
            break
    assert gesehen == [3, 9]
    assert runden == [0, 3, 3]  # nach dem Abbruch am letzten Stand fortgesetzt


async def test_apps_des_kontos():
    def handler(anfrage: httpx.Request):
        assert anfrage.headers["Authorization"] == "Bearer kw_app_geheim"
        if anfrage.url.path != "/api/v1/ablage/apps":
            return httpx.Response(404, json={"detail": "Not Found"})
        return httpx.Response(200, json=[{"app": "Zusage", "aktiv": True}, {"app": "bombel", "aktiv": False}])

    assert [(z.app, z.aktiv) for z in await wolke(handler).apps()] == [("bombel", False), ("Zusage", True)]
    with pytest.raises(NichtGefunden):                              # ältere Kellerwolke
        await wolke(lambda a: httpx.Response(404, json={"detail": "Not Found"})).apps()


async def test_speicher_des_bestands():
    antwort = {"verfuegbar": True, "gesamt": 24, "frei": 14, "benutzt": 5, "quota": None}
    s = await wolke(lambda a: httpx.Response(200, json=antwort) if a.url.path == "/api/v1/ablage/speicher" else httpx.Response(404)).speicher()
    assert (s.verfuegbar, s.gesamt, s.frei, s.benutzt, s.quota) == (True, 24, 14, 5, None)
    with pytest.raises(NichtGefunden):                              # ältere Kellerwolke
        await wolke(lambda a: httpx.Response(404, json={"detail": "Not Found"})).speicher()


async def test_papierkorb_lesen_und_zurueckholen():
    ordner, bild = str(uuid4()), knoten_json("a.png")
    eintrag = {**bild, "geloescht_am": JETZT, "begleiter": [knoten_json("a.bild.json", rolle="bild", haupt_id=bild["id"])]}

    def handler(anfrage: httpx.Request):
        weg = anfrage.url.path
        if weg == "/api/v1/ablage/papierkorb":
            assert anfrage.url.params["ordner"] == ordner
            return httpx.Response(200, json=[eintrag] if anfrage.url.params["ab"] == "0" else [])
        if weg == f"/api/v1/ablage/papierkorb/{bild['id']}/inhalt":
            return httpx.Response(200, content=b"{}")
        if weg == f"/api/v1/ablage/knoten/{bild['id']}/wiederherstellen" and anfrage.method == "POST":
            return httpx.Response(200, json={**bild, "name": "a (2).png"})
        return httpx.Response(404, json={"detail": "Nicht im Papierkorb"})

    kw = wolke(handler)
    alle = [k async for k in kw.alle_im_papierkorb(ordner)]
    assert [(k.name, [b.rolle for b in k.begleiter]) for k in alle] == [("a.png", ["bild"])]
    assert await kw.papierkorb_ganz(bild["id"]) == b"{}"
    assert (await kw.wiederherstellen(bild["id"])).name == "a (2).png"
    with pytest.raises(NichtGefunden):
        await kw.wiederherstellen(uuid4())


async def test_alles_lesen_wurzel_volltext_text():
    """KW-3: oberste Ebene, Volltextsuche und Text einer Datei; ohne Freigabe antwortet die Kellerwolke mit 403."""
    from appkern.kellerwolke import KeinRecht
    gesehen = []

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append((r.method, r.url.path, dict(r.url.params), r.content))
        if r.url.path.endswith("/wurzel/kinder"):
            return httpx.Response(200, json=[knoten_json("Dokumente", "ordner", recht="lesen", pfad="Dokumente")])
        if r.url.path.endswith("/volltext"):
            if json.loads(r.content)["q"] == "verboten":
                return httpx.Response(403, json={"detail": 'Nur mit der Freigabe "Alles lesen"'})
            return httpx.Response(200, json=[knoten_json("Mietvertrag.pdf", recht="lesen", pfad="Dokumente/Mietvertrag.pdf", im_namen=True)])
        if r.url.path.endswith("/text"):
            return httpx.Response(200, json={"id": str(uuid4()), "name": "Mietvertrag.pdf", "lesbar": True, "text": "Frist",
                                             "zeichen": 5, "gekuerzt": False})
        return httpx.Response(404, json={"detail": "?"})

    async with wolke(handler) as k:
        assert [w.pfad for w in await k.wurzel()] == ["Dokumente"]
        t = (await k.volltext("Mietvertrag", 5))[0]
        assert (t.pfad, t.im_namen, t.recht) == ("Dokumente/Mietvertrag.pdf", True, "lesen")
        text = await k.text(t.id, grenze=1000)
        assert text.lesbar and text.text == "Frist"
        with pytest.raises(KeinRecht):
            await k.volltext("verboten")
    assert ("POST", "/api/v1/ablage/volltext") == gesehen[1][:2] and json.loads(gesehen[1][3]) == {"q": "Mietvertrag", "anzahl": 5}
    assert gesehen[2][2] == {"grenze": "1000"}


async def test_pruefsumme_und_verweis():
    gesehen = []
    ziel = knoten_json("bild.jpg", sha256="a" * 64)

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append((r.method, r.url.path, r.content))
        if r.url.path == "/api/v1/ablage/pruefsumme/" + "a" * 64:
            return httpx.Response(200, json=[ziel])
        if r.url.path.endswith("/loeschfolgen"):
            return httpx.Response(200, json={"folgen": [{"id": "x", "name": "bild.jpg", "art": "verweis", "pfad": "Apps/B/bild.jpg"}], "verborgen": 0})
        if r.url.path == "/api/v1/ablage/verweis":
            return httpx.Response(200, json=knoten_json("bild.jpg", typ="verweis", ziel_id=ziel["id"], sha256="a" * 64))
        return httpx.Response(404, json={"detail": "nicht da"})

    kw = wolke(handler)
    treffer = await kw.pruefsumme("A" * 64)
    assert treffer[0].sha256 == "a" * 64 and not treffer[0].ist_verweis
    v = await kw.verweis_anlegen(treffer[0].id, "Apps/Test/2026-11/bild.jpg")
    assert v.ist_verweis and str(v.ziel_id) == ziel["id"] and not v.verwaist
    assert json.loads(gesehen[-1][2]) == {"ziel_id": ziel["id"], "pfad": "Apps/Test/2026-11/bild.jpg"}
    assert (await kw.loeschfolgen(ziel["id"]))["folgen"][0]["art"] == "verweis"


# --- Fortsetzbares Hochladen (KINO-217) -----------------------------------------------------------------------------

class Uploadstelle:
    """Nachgestellte Upload-Sitzungen der Kellerwolke: hängt Teile am Versatz an; `stoerungen` bestimmt, was bei den
    ersten PATCH-Anfragen schiefgeht (502 vom Vorbau, Abriss nach dem Ankommen, falscher Versatz)."""

    def __init__(self, ordner_id: str, stoerungen=(), offen: dict | None = None) -> None:
        self.ordner_id, self.stoerungen, self.daten = ordner_id, list(stoerungen), bytearray()
        self.upload = offen
        self.patches = 0
        self.eingetragen = False

    def __call__(self, anfrage: httpx.Request):
        pfad, m = anfrage.url.path, anfrage.method
        if pfad == "/api/v1/ablage/pfad":
            ziel = anfrage.url.params["pfad"]
            if ziel == "Apps/Test/Archiv":
                return httpx.Response(200, json=knoten_json("Archiv", "ordner", id=self.ordner_id))
            if not self.eingetragen:
                return httpx.Response(404, json={"detail": "Nicht gefunden"})
            return httpx.Response(200, json=knoten_json("Teil 001.mp4", groesse=len(self.daten)))
        if pfad == "/api/v1/uploads" and m == "GET":
            return httpx.Response(200, json=[self.upload] if self.upload else [])
        if pfad == "/api/v1/uploads" and m == "POST":
            e = json.loads(anfrage.content)
            assert e["parent_id"] == self.ordner_id
            self.upload = {"id": str(uuid4()), "name": e["name"], "parent_id": e["parent_id"], "groesse": e["groesse"],
                           "empfangen": 0, "fertig": False}
            return httpx.Response(201, json=self.upload)
        if pfad.startswith("/api/v1/uploads/") and m == "GET":
            if self.upload is None:
                return httpx.Response(404, json={"detail": "Upload nicht gefunden"})
            return httpx.Response(200, json={**self.upload, "empfangen": len(self.daten)})
        if pfad.startswith("/api/v1/uploads/") and m == "PATCH":
            self.patches += 1
            stoerung = self.stoerungen.pop(0) if self.stoerungen else None
            if stoerung == 502:
                return httpx.Response(502, text="Bad Gateway")
            versatz = int(anfrage.headers["Upload-Offset"])
            if versatz != len(self.daten):
                return httpx.Response(409, json={"detail": "Falscher Versatz"}, headers={"Upload-Offset": str(len(self.daten))})
            self.daten += anfrage.content
            fertig = len(self.daten) == self.upload["groesse"]
            if fertig:
                self.eingetragen, upload = True, self.upload
                self.upload = None                                          # wie die Kellerwolke: Sitzung weg
            if stoerung == "abriss":                                        # angekommen, aber die Antwort fehlt
                raise httpx.ReadError("Verbindung weg", request=anfrage)
            if fertig:
                return httpx.Response(200, json={**upload, "empfangen": len(self.daten), "fertig": True})
            return httpx.Response(200, json={**self.upload, "empfangen": len(self.daten), "fertig": fertig})
        return httpx.Response(404, json={"detail": "Not Found"})


async def test_hochladen_in_teilen_ueber_stoerungen(tmp_path: Path, monkeypatch):
    import appkern.kellerwolke.zugang as z
    monkeypatch.setattr(z, "WARTEN_S", 0.01)
    datei = tmp_path / "teil.mp4"
    inhalt = bytes(range(256)) * 40                                         # 10.240 Bytes, Teile zu 3.000
    datei.write_bytes(inhalt)
    stelle = Uploadstelle(str(uuid4()), stoerungen=[None, 502, "abriss", None, "abriss"])   # zuletzt reißt das letzte Teil ab
    gemeldet = []

    async def melden(gesendet, groesse):
        gemeldet.append((gesendet, groesse))

    k = await wolke(stelle).mit_geduld(5).hochladen("Apps/Test/Archiv/Teil 001.mp4", datei, nur_neu=True, teil=3_000,
                                                     melden=melden)
    assert bytes(stelle.daten) == inhalt and k.name == "Teil 001.mp4"     # nichts doppelt, nichts fehlt
    assert gemeldet[0] == (0, len(inhalt)) and gemeldet[-1] == (len(inhalt), len(inhalt))


async def test_hochladen_ohne_geduld_uebersteht_einzelne_stoerungen(tmp_path: Path, monkeypatch):
    """Geduld 0 (wie in Tests): jede einzelne Unterbrechung wird trotzdem nachgesehen und fortgesetzt; aufgegeben wird
    erst nach mehreren Versuchen ohne Fortschritt."""
    import appkern.kellerwolke.zugang as z
    monkeypatch.setattr(z, "WARTEN_S", 0.01)
    datei = tmp_path / "teil.mp4"
    datei.write_bytes(b"b" * 9_000)
    stelle = Uploadstelle(str(uuid4()), stoerungen=[None, 502, "abriss", 502, 502, None])
    await wolke(stelle).mit_geduld(0).hochladen("Apps/Test/Archiv/Teil 001.mp4", datei, teil=3_000)
    assert bytes(stelle.daten) == b"b" * 9_000


async def test_hochladen_setzt_offene_sitzung_fort(tmp_path: Path):
    datei = tmp_path / "teil.mp4"
    datei.write_bytes(b"a" * 5_000)
    ordner = str(uuid4())
    stelle = Uploadstelle(ordner, offen={"id": str(uuid4()), "name": "Teil 001.mp4", "parent_id": ordner, "groesse": 5_000,
                                         "empfangen": 2_000, "fertig": False})
    stelle.daten += b"a" * 2_000                                            # vor dem Neustart schon angekommen
    await wolke(stelle).hochladen("Apps/Test/Archiv/Teil 001.mp4", datei, teil=10_000)
    assert len(stelle.daten) == 5_000 and stelle.patches == 1              # nur der Rest ging noch einmal


async def test_hochladen_gibt_auf_ohne_fortschritt(tmp_path: Path, monkeypatch):
    import appkern.kellerwolke.zugang as z
    monkeypatch.setattr(z, "WARTEN_S", 0.01)
    datei = tmp_path / "teil.mp4"
    datei.write_bytes(b"a" * 100)
    stelle = Uploadstelle(str(uuid4()), stoerungen=[502] * 1000)
    with pytest.raises(NichtErreichbar, match="nicht weiter"):
        await wolke(stelle).mit_geduld(0.05).hochladen("Apps/Test/Archiv/Teil 001.mp4", datei)


async def test_vorbau_502_wird_beim_lesen_wiederholt(monkeypatch):
    import appkern.kellerwolke.zugang as z
    monkeypatch.setattr(z, "WARTEN_S", 0.01)
    versuche = []

    def handler(anfrage):
        versuche.append(1)
        if len(versuche) < 3:
            return httpx.Response(502, text="Bad Gateway")
        return httpx.Response(200, json={"konto": "admin", "app": "Probe", "rechte": []})

    assert (await wolke(handler).mit_geduld(5).ich()).app == "Probe" and len(versuche) == 3


async def test_speicher_nennt_die_grenze_je_datei():
    antwort = {"verfuegbar": True, "gesamt": 24, "frei": 14, "benutzt": 5, "quota": None, "max_datei": 2_000_000_000}
    s = await wolke(lambda a: httpx.Response(200, json=antwort)).speicher()
    assert s.max_datei == 2_000_000_000
