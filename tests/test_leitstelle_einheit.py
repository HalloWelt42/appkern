"""Leitstellen-Zugang gegen eine nachgestellte Fassade (httpx.MockTransport), wie ANBINDUNG.md Abschnitt 9 es
verlangt: Köpfe (Schlüssel, Titel, Priorität), Antwort am Stück und als Strom mit Warten, Abbruch mit Teiltext,
Fehlerarten mit Grundwort und Retry-After, Einbettungen, Modellliste, Dienste mit Hochladen und Herunterladen."""

import json
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest

from appkern.leitstelle import (
    Abgebrochen, DienstFehler, DienstWeg, Ende, Gesperrt, Halt, KeinModell, Leitstelle, Nachricht, NichtErlaubt,
    NichtErreichbar, NichtGefunden, SchluesselUngueltig, Stueck, Ungueltig, Wartet,
)


def leitstelle(handler) -> Leitstelle:
    return Leitstelle("http://ls.test/v1", "ls_geheim", "Transkription",
                      client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def fehler(status, code, text="nein", **kopf):
    return httpx.Response(status, json={"error": {"message": text, "type": "leitstelle", "code": code}}, headers=kopf)


def sse(*teile: str) -> bytes:
    return "".join(teile).encode()


def stueck(text=None, ende=None, usage=None, model="gross"):
    roh = {"model": model, "choices": [{"index": 0, "delta": {"content": text} if text else {}, "finish_reason": ende}]}
    if usage:
        roh["usage"] = usage
    return f"data: {json.dumps(roh)}\n\n"


def test_schluessel_nie_in_der_ausgabe():
    ls = Leitstelle("http://ls.test", "ls_geheim", "App")
    assert "geheim" not in repr(ls) and "geheim" not in repr(ls.dienst("klangwerk-hoeren"))


async def test_chat_am_stueck_mit_koepfen():
    gesehen = {}

    def handler(request: httpx.Request):
        gesehen["pfad"] = request.url.path
        gesehen["kopf"] = dict(request.headers)
        gesehen["koerper"] = json.loads(request.content)
        return httpx.Response(200, json={"model": "gross", "choices": [{"message": {"content": "Hallo"}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}},
                              headers={"X-Leitstelle-Auftrag": "a1", "X-Leitstelle-Modell": "qwen-80b", "X-Leitstelle-Knoten": "studio"})

    async with leitstelle(handler) as ls:
        antwort = await ls.chat([Nachricht.system("Kurz."), "Grüß mich"], titel="Prüfen für Übersetzung",
                                prioritaet="hintergrund", temperature=0.2)
    assert antwort.text == "Hallo" and antwort.modell == "qwen-80b" and antwort.knoten == "studio"
    assert antwort.auftrag == "a1" and antwort.verbrauch.gesamt == 7 and not antwort.abgebrochen
    assert gesehen["pfad"] == "/v1/chat/completions"
    assert gesehen["kopf"]["authorization"] == "Bearer ls_geheim"
    assert gesehen["kopf"]["x-leitstelle-titel"].isascii()
    assert unquote(gesehen["kopf"]["x-leitstelle-titel"]) == "Transkription: Prüfen für Übersetzung"
    assert gesehen["kopf"]["x-leitstelle-prioritaet"] == "hintergrund"
    assert gesehen["koerper"] == {"messages": [{"role": "system", "content": "Kurz."}, {"role": "user", "content": "Grüß mich"}],
                                  "temperature": 0.2}                       # ohne model: die Kette der App gilt


async def test_strom_mit_warten_stuecken_und_verbrauch():
    def handler(request):
        koerper = json.loads(request.content)
        assert koerper["stream"] is True and koerper["model"] == "schnell"
        inhalt = sse(": wartet, Modell wird geladen, etwa 40 s\n\n", ": wartet, Speicher knapp\n\n",
                     stueck("Hal"), stueck("lo"), stueck(ende="stop"),
                     f"data: {json.dumps({'choices': [], 'usage': {'prompt_tokens': 3, 'completion_tokens': 2, 'total_tokens': 5}})}\n\n",
                     "data: [DONE]\n\n")
        return httpx.Response(200, content=inhalt, headers={"content-type": "text/event-stream", "X-Leitstelle-Auftrag": "a2"})

    async with leitstelle(handler) as ls:
        ereignisse = [e async for e in ls.chat_strom(["Hallo?"], modell="schnell")]
    assert ereignisse[:2] == [Wartet(grund="Modell wird geladen", sekunden=40), Wartet(grund="Speicher knapp")]
    assert [e.text for e in ereignisse if isinstance(e, Stueck)] == ["Hal", "lo"]
    ende = ereignisse[-1]
    assert isinstance(ende, Ende) and ende.ende == "stop" and not ende.abgebrochen
    assert ende.auftrag == "a2" and ende.modell == "gross" and ende.verbrauch.gesamt == 5


async def test_abbruch_liefert_den_teiltext():
    def handler(request):
        if json.loads(request.content).get("stream"):
            return httpx.Response(200, content=sse(stueck("Bis hier"), stueck(ende="leitstelle_abbruch"), "data: [DONE]\n\n"))
        return httpx.Response(200, json={"choices": [{"message": {"content": "Bis hier"}, "finish_reason": "leitstelle_abbruch"}]})

    async with leitstelle(handler) as ls:
        ereignisse = [e async for e in ls.chat_strom(["x"])]
        antwort = await ls.chat(["x"])
    assert ereignisse[-1].abgebrochen and ereignisse[0].text == "Bis hier"
    assert antwort.abgebrochen and antwort.text == "Bis hier"


@pytest.mark.parametrize("status,code,art", [
    (401, "unbekannter_schluessel", SchluesselUngueltig), (403, "zone_nicht_erlaubt", NichtErlaubt),
    (404, "kein_modell", KeinModell), (429, "gesperrt", Gesperrt), (503, "halt", Halt),
    (503, "modell_passt_nicht", DienstWeg), (502, "dienst_fehler", DienstFehler), (409, "nutzer", Abgebrochen),
    (400, "eingabe", Ungueltig),
])
async def test_fehlerarten_nach_grundwort(status, code, art):
    zaehler = {"n": 0}

    def handler(request):
        zaehler["n"] += 1
        kopf = {"Retry-After": "30"} if status in (429, 503) else {}
        return fehler(status, code, "Die Leitstelle sagt nein.", **kopf)

    async with leitstelle(handler) as ls:
        with pytest.raises(art) as f:
            await ls.chat(["x"])
    assert f.value.grund == code and f.value.meldung == "Die Leitstelle sagt nein." and f.value.status == status
    assert f.value.nochmal_in == (30 if status in (429, 503) else None)
    assert zaehler["n"] == 1                                                   # nie von selbst wiederholt


async def test_fehler_im_strom_und_vor_dem_strom():
    def handler(request):
        if request.headers.get("x-leitstelle-titel", "").endswith("vorher"):
            return fehler(503, "halt", "Halt am Hauptregler", **{"Retry-After": "30"})
        daten = json.dumps({"error": {"message": "Dienst weg", "type": "leitstelle", "code": "dienst_nicht_erreichbar"}})
        return httpx.Response(200, content=sse(stueck("Teil"), f"data: {daten}\n\ndata: [DONE]\n\n"))

    async with leitstelle(handler) as ls:
        with pytest.raises(Halt) as f:
            [e async for e in ls.chat_strom(["x"], titel="vorher")]
        assert f.value.nochmal_in == 30
        gesehen = []
        with pytest.raises(DienstWeg):
            async for e in ls.chat_strom(["x"]):
                gesehen.append(e)
        assert gesehen == [Stueck(text="Teil")]


async def test_nicht_erreichbar():
    def handler(request):
        raise httpx.ConnectError("weg")

    async with leitstelle(handler) as ls:
        with pytest.raises(NichtErreichbar):
            await ls.modelle()
        with pytest.raises(NichtErreichbar):
            [e async for e in ls.chat_strom(["x"])]


async def test_modelle_und_einbettungen():
    def handler(request):
        if request.url.path == "/v1/models":
            assert "x-leitstelle-titel" not in request.headers
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": "gross", "object": "model", "x-leitstelle": {"name": "Qwen 80B", "geladen": True, "knoten": "studio",
                                                                    "extern": False, "faehigkeiten": ["text"], "gb": 48.0, "neu": 1}},
                {"id": "klangwerk-hoeren", "object": "model"},
                {"id": "klangwerk-ton", "object": "model", "x-leitstelle": {"name": "Tonbearbeitung", "aufgabe": ""}},
                {"id": "klangwerk-klonen", "object": "model", "x-leitstelle": {"name": "Qwen3-TTS 1.7B Base", "aufgabe": "Sprachausgabe"}}]})
        assert json.loads(request.content) == {"input": ["a", "b"]}
        return httpx.Response(200, json={"model": "nomic", "data": [{"index": 1, "embedding": [0.2]}, {"index": 0, "embedding": [0.1]}]},
                              headers={"X-Leitstelle-Knoten": "studio"})

    async with leitstelle(handler) as ls:
        modelle = await ls.modelle()
        einbettung = await ls.einbetten(["a", "b"])
    assert [(m.id, m.geladen, m.gb) for m in modelle] == [("gross", True, 48.0), ("klangwerk-hoeren", False, None),
                                                         ("klangwerk-ton", False, None), ("klangwerk-klonen", False, None)]
    # Modellname mit Aufgabe (HELF-84); ältere Leitstellen ohne Aufgabe, Dienste ohne Modell nur mit der Aufgabe als Name
    assert [m.anzeige for m in modelle] == ["Qwen 80B", "klangwerk-hoeren", "Tonbearbeitung", "Qwen3-TTS 1.7B Base · Sprachausgabe"]
    assert einbettung.vektoren == [[0.1], [0.2]] and einbettung.modell == "nomic"
    assert einbettung.knoten == "studio"           # der Rechner, der gerechnet hat (HELF-542)


async def test_dienst_hochladen_json_und_herunterladen(tmp_path: Path):
    ton = tmp_path / "termin.wav"
    ton.write_bytes(b"RIFF" + b"\x00" * 2000)

    def handler(request):
        assert request.url.path.startswith("/v1/dienste/klangwerk-hoeren/")
        assert unquote(request.headers["x-leitstelle-titel"]) == "Transkription: Folge 12"
        if request.url.path.endswith("/stt"):
            assert b'name="file"; filename="termin.wav"' in request.content and b'name="language"' in request.content
            return httpx.Response(200, json={"text": "Hallo", "language": "de"})
        if request.url.path.endswith("/audio/x.wav"):
            return httpx.Response(200, content=b"A" * 5000)
        return httpx.Response(422, json={"detail": "Pfad passt nicht"})

    async with leitstelle(handler) as ls:
        hoeren = ls.dienst("klangwerk-hoeren")
        with open(ton, "rb") as datei:
            ergebnis = await hoeren.json("POST", "/stt", titel="Folge 12", data={"language": "de"},
                                         files={"file": ("termin.wav", datei, "audio/wav")})
        ziel = await hoeren.herunterladen("audio/x.wav", tmp_path / "x.wav", titel="Folge 12")
        with pytest.raises(Ungueltig) as f:
            await hoeren.anfrage("GET", "/etwas", titel="Folge 12")
    assert ergebnis == {"text": "Hallo", "language": "de"}
    assert ziel.read_bytes() == b"A" * 5000 and not list(tmp_path.glob(".*.teil"))
    assert f.value.meldung == "Pfad passt nicht"


async def test_herunterladen_hinterlaesst_bei_fehler_nichts(tmp_path: Path):
    def handler(request):
        return httpx.Response(404, json={"detail": "weg"})

    async with leitstelle(handler) as ls:
        with pytest.raises(NichtGefunden):
            await ls.dienst("klangwerk-sprechen").herunterladen("tts/audio/a.wav", tmp_path / "a.wav")
    assert list(tmp_path.iterdir()) == []


async def test_uebersetzer_geht_unveraendert_durch():
    gesehen = {}

    def handler(request: httpx.Request):
        gesehen.update(pfad=request.url.path, abfrage=str(request.url.query, "ascii"), koerper=request.content, kopf=dict(request.headers))
        return httpx.Response(200, json={"treffer": []})

    antwort = await leitstelle(handler).uebersetzer("POST", "uebersetzungen/anfordern", content=b'{"a":1}', typ="application/json", params={"x": "1"})
    assert antwort.json() == {"treffer": []}
    assert (gesehen["pfad"], gesehen["abfrage"], gesehen["koerper"]) == ("/v1/uebersetzer/uebersetzungen/anfordern", "x=1", b'{"a":1}')
    assert gesehen["kopf"]["content-type"] == "application/json" and gesehen["kopf"]["authorization"] == "Bearer ls_geheim"


def test_keine_lese_zeitgrenze_fuer_arbeit():
    ls = Leitstelle("http://ls.test", "k", "App")
    assert ls._client.timeout.read is None and ls._client.timeout.connect == 10.0


def test_gehoerte_segmente_mit_versatz_ohne_leere():
    from appkern.leitstelle.hoeren import Gehoert, segmente_aus
    roh = [{"start": 0.0, "end": 1.2, "text": " Guten Tag. ", "words": [{"word": " Guten", "start": 0.0, "end": 0.5},
                                                                          {"word": " Tag.", "start": 0.5, "end": 1.2}]},
           {"start": 1.2, "end": 1.4, "text": "  ", "words": []}]
    s = segmente_aus(roh, versatz=10.0)
    assert len(s) == 1 and (s[0].start, s[0].ende, s[0].text) == (10.0, 11.2, "Guten Tag.")
    assert [(w.wort, w.start) for w in s[0].woerter] == [("Guten", 10.0), ("Tag.", 10.5)]
    assert Gehoert(segmente=s).text == "Guten Tag."


async def test_schemaantwort_aus_dem_denkfeld():
    """Denkende Modelle legen in LM Studio die Schema-Ausgabe ins Denkfeld; ohne Schema bleibt das Denken Denken."""
    def handler(request: httpx.Request):
        return httpx.Response(200, json={"model": "qwen3.8", "choices": [{"message": {
            "content": "", "reasoning_content": '{"a": 1}'}, "finish_reason": "stop"}]})

    async with leitstelle(handler) as ls:
        mit = await ls.chat(["x"], response_format={"type": "json_schema", "json_schema": {"name": "n", "schema": {}}})
        ohne = await ls.chat(["x"])
    assert (mit.text, mit.denken) == ('{"a": 1}', '{"a": 1}') and (ohne.text, ohne.denken) == ("", '{"a": 1}')


async def test_erlaubnisliste_extern_und_steckbriefe():
    """Die Erlaubnisliste aus den Einstellungen der App geht als Kopf X-Leitstelle-Extern mit jeder Anfrage; leer fehlt
    der Kopf (dann nie nach extern). Steckbriefe kommen gefiltert; neue Wörter einer neueren Leitstelle brechen nichts."""
    gesehen = {}

    def handler(request):
        gesehen[request.url.path] = request
        if request.url.path == "/v1/steckbriefe":
            return httpx.Response(200, json={"object": "list", "data": [{"id": "Qwen/Qwen3.8-27B", "name": "Qwen3.8-27B", "geladen": True,
                "steckbrief": {"zweck": "Übersetzen", "eignung": ["lange_texte", "kuenftig"], "zone": "extern", "anfragen_je_minute": 10,
                               "gemessen": {"auftraege": 3, "token_je_s": 40.0}, "herkunft": {"zweck": "hand"}, "neu": True}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    async with leitstelle(handler) as ls:
        await ls.chat(["x"])
        assert "x-leitstelle-extern" not in gesehen["/v1/chat/completions"].headers
        ls.extern = ("Qwen/Qwen3.8-27B", "Qwen3.6 35B")
        await ls.chat(["x"])
        assert unquote(gesehen["/v1/chat/completions"].headers["x-leitstelle-extern"]) == "Qwen/Qwen3.8-27B,Qwen3.6 35B"
        s = await ls.steckbriefe(eignung="lange_texte", sprache="de")
    assert dict(gesehen["/v1/steckbriefe"].url.params) == {"eignung": "lange_texte", "sprache": "de"}
    assert s[0].id == "Qwen/Qwen3.8-27B" and s[0].steckbrief.zone == "extern" and s[0].steckbrief.eignung == ["lange_texte", "kuenftig"]
    assert s[0].steckbrief.gemessen.token_je_s == 40.0 and s[0].steckbrief.herkunft == {"zweck": "hand"}


async def test_bindung_an_eine_instanz():
    """Rechnen und Abholen gehen an dieselbe Instanz: die erste Antwort nennt sie (X-Leitstelle-Instanz), die folgenden
    Aufrufe in der Bindung schicken sie mit; außerhalb der Bindung nicht. "instanz_weg" heißt: von vorn (DienstWeg)."""
    from appkern.leitstelle import DienstWeg as Weg

    gesehen = []

    def handler(request):
        gesehen.append(request)
        if request.url.path.endswith("/ton/aufbereiten"):
            return httpx.Response(200, json={"ok": True}, headers={"X-Leitstelle-Instanz": "ton.2@agent"})
        if request.url.path.endswith("/weg"):
            return httpx.Response(409, json={"error": {"code": "instanz_weg", "message": "läuft nicht mehr"}})
        return httpx.Response(200, content=b"daten")

    async with leitstelle(handler) as ls:
        ton = ls.dienst("klangwerk-ton")
        async with ton.gebunden():
            await ton.json("POST", "/ton/aufbereiten")
            assert "x-leitstelle-instanz" not in gesehen[-1].headers
            daten = b"".join([d async for d in ton.strom("/ton/ergebnis/a.wav")])
            assert daten == b"daten" and gesehen[-1].headers["x-leitstelle-instanz"] == "ton.2@agent"
        await ton.json("POST", "/ton/aufbereiten")
        assert "x-leitstelle-instanz" not in gesehen[-1].headers
        with pytest.raises(Weg):
            await ton.anfrage("GET", "/weg")


async def test_rechner_schlaeft_nennt_die_rechner_auch_im_strom_und_in_der_dienstfassade():
    """503 rechner_schlaeft wird zu RechnerSchlaeft (Unterart von DienstWeg) mit den Rechnern aus error.x-leitstelle;
    ebenso ein Fehler mitten im Strom und eine Absage der Dienstfassade."""
    from appkern.leitstelle import RechnerSchlaeft
    satz = "Mac Studio schläft; der Auftrag kann erst laufen, wenn er wach ist."
    inhalt = {"error": {"message": satz, "type": "leitstelle", "code": "rechner_schlaeft", "x-leitstelle": {"rechner": ["Mac Studio"]}}}

    def handler(request):
        if request.url.path.startswith("/v1/dienste/") or not json.loads(request.content or b"{}").get("stream"):
            return httpx.Response(503, json=inhalt, headers={"Retry-After": "60"})
        return httpx.Response(200, content=sse(f"data: {json.dumps(inhalt)}\n\ndata: [DONE]\n\n"))

    async with leitstelle(handler) as ls:
        with pytest.raises(RechnerSchlaeft) as f:
            await ls.chat(["x"])
        assert isinstance(f.value, DienstWeg) and f.value.rechner == ("Mac Studio",) and f.value.nochmal_in == 60
        assert f.value.status == 503 and f.value.meldung == satz
        with pytest.raises(RechnerSchlaeft) as f:
            [e async for e in ls.chat_strom(["x"])]
        assert f.value.rechner == ("Mac Studio",)
        with pytest.raises(RechnerSchlaeft) as f:
            await ls.dienst("klangwerk-hoeren").json("POST", "hoeren")
        assert f.value.rechner == ("Mac Studio",)


async def test_alte_leitstelle_ohne_rechner():
    def handler(request):
        return fehler(503, "dienst_nicht_erreichbar", "weg", **{"Retry-After": "30"})

    async with leitstelle(handler) as ls:
        with pytest.raises(DienstWeg) as f:
            await ls.chat(["x"])
    assert f.value.rechner == ()


async def test_werkzeugaufrufe_am_stueck_und_ergebnis_zurueck():
    gesehen = {}

    def handler(request: httpx.Request):
        gesehen["koerper"] = json.loads(request.content)
        return httpx.Response(200, json={"model": "gross", "choices": [{"finish_reason": "tool_calls", "message": {
            "content": "", "tool_calls": [{"id": "r1", "type": "function",
                                           "function": {"name": "get_weather", "arguments": "{\"ort\": \"Zeitz\"}"}}]}}]},
                              headers={"X-Leitstelle-Lage": "angespannt"})

    werkzeug = {"type": "function", "function": {"name": "get_weather", "parameters": {"type": "object"}}}
    async with leitstelle(handler) as ls:
        antwort = await ls.chat(["Wetter?"], tools=[werkzeug])
    assert antwort.ende == "tool_calls" and antwort.lage == "angespannt"
    assert [(a.id, a.name, a.argumente) for a in antwort.werkzeugaufrufe] == [("r1", "get_weather", "{\"ort\": \"Zeitz\"}")]
    assert gesehen["koerper"]["tools"] == [werkzeug]
    folge = [Nachricht.nutzer("Wetter?"), Nachricht.assistent("", antwort.werkzeugaufrufe), Nachricht.ergebnis("r1", "11 Grad")]
    roh = [n.fuer_fassade() for n in folge]
    assert roh[1]["tool_calls"] == [{"id": "r1", "type": "function", "function": {"name": "get_weather", "arguments": "{\"ort\": \"Zeitz\"}"}}]
    assert roh[2] == {"role": "tool", "content": "11 Grad", "tool_call_id": "r1"}
    assert "tool_calls" not in roh[0] and "tool_call_id" not in roh[0]


async def test_werkzeugaufrufe_im_strom_zusammengesetzt():
    def teil(delta, ende=None):
        return f"data: {json.dumps({'model': 'gross', 'choices': [{'index': 0, 'delta': delta, 'finish_reason': ende}]})}\n\n"

    def handler(request: httpx.Request):
        return httpx.Response(200, headers={"content-type": "text/event-stream", "X-Leitstelle-Lage": "ruhig"}, content=sse(
            teil({"content": "Ich schaue nach. "}),
            teil({"tool_calls": [{"index": 0, "id": "a", "function": {"name": "system_", "arguments": ""}}]}),
            teil({"tool_calls": [{"index": 0, "function": {"name": "status", "arguments": "{\"rech"}}]}),
            teil({"tool_calls": [{"index": 1, "id": "b", "function": {"name": "list_events", "arguments": "{}"}}]}),
            teil({"tool_calls": [{"index": 0, "function": {"arguments": "ner\": \"mac\"}"}}]}, "tool_calls"),
            "data: [DONE]\n\n"))

    async with leitstelle(handler) as ls:
        ereignisse = [e async for e in ls.chat_strom(["Lage?"], tools=[])]
    assert [e.text for e in ereignisse if isinstance(e, Stueck)] == ["Ich schaue nach. "]
    ende = ereignisse[-1]
    assert isinstance(ende, Ende) and ende.ende == "tool_calls" and ende.lage == "ruhig"
    assert [(a.id, a.name, a.argumente) for a in ende.werkzeugaufrufe] == [
        ("a", "system_status", "{\"rechner\": \"mac\"}"), ("b", "list_events", "{}")]


async def test_einbettung_meldet_die_lage():
    def handler(request: httpx.Request):
        return httpx.Response(200, json={"model": "bge-m3", "data": [{"index": 0, "embedding": [0.1, 0.2]}]},
                              headers={"X-Leitstelle-Lage": "engpass"})

    async with leitstelle(handler) as ls:
        e = await ls.einbetten(["a"], prioritaet="hintergrund")
    assert e.lage == "engpass" and e.vektoren == [[0.1, 0.2]]


async def test_bildablage_abholen_und_quittieren():
    """IMG-3: ein Bildarchiv holt die Bildablage der Leitstelle ab (PROTOKOLL 6.3): Liste, Bild, Quittung."""
    gesehen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        gesehen.append((request.method, str(request.url.path) + ("?" + request.url.query.decode() if request.url.query else "")))
        assert request.headers["authorization"] == "Bearer ls_geheim"
        if request.url.path == "/v1/bildablage":
            return httpx.Response(200, json={"bilder": [{"kennung": "k1", "anwendung": "Redaktion", "auftrag": "a1", "familie": "moss",
                                                          "beschreibung": "Ein Leuchtturm", "seed": 5, "breite": 512, "hoehe": 512,
                                                          "schritte": 8, "nummer": 0, "bytes": 4, "erzeugt_s": 1.5}],
                                             "wartend": 1, "bytes": 4})
        if request.method == "GET":
            return httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
        return httpx.Response(204)

    l = leitstelle(handler)
    ablage = await l.bildablage(5)
    assert ablage.wartend == 1 and ablage.bilder[0].beschreibung == "Ein Leuchtturm" and ablage.bilder[0].anwendung == "Redaktion"
    assert await l.abgelegtes_bild("k1") == b"\x89PNG"
    await l.abgeholt("k1")
    assert gesehen == [("GET", "/v1/bildablage?anzahl=5"), ("GET", "/v1/bildablage/k1"), ("DELETE", "/v1/bildablage/k1")]


async def test_einordnung_masse_und_wichtig_aus_dem_kontext():
    """LS-23, LS-24 (Leitstelle docs/ARBEITSLOGIK.md): innerhalb von als_masse und als_wichtig trägt jede Anfrage den
    Kopf, auch Einbettungen und Dienste; wichtig schließt Masse aus; außerhalb nichts."""
    from appkern.leitstelle import als_masse, als_wichtig
    gesehen: list[dict[str, str]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append({k: v for k, v in r.headers.items() if k.startswith("x-leitstelle-") and k in ("x-leitstelle-art", "x-leitstelle-wichtig")})
        if r.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1]}], "model": "bge"})
        return httpx.Response(200, json={"ok": True})

    async with leitstelle(handler) as ls:
        await ls.einbetten(["a"], modell="bge")
        with als_masse():
            await ls.einbetten(["a"], modell="bge")
            await ls.dienst("klangwerk-sprechen").json("POST", "/v1/audio/speech", json={"input": "x"})
            with als_wichtig():
                await ls.einbetten(["a"], modell="bge")
        await ls.einbetten(["a"], modell="bge")
    assert gesehen == [{}, {"x-leitstelle-art": "masse"}, {"x-leitstelle-art": "masse"}, {"x-leitstelle-wichtig": "ja"}, {}]


async def test_halten_beantragt_mehr_zeit():
    """HELF-265: innerhalb von halten trägt jede Anfrage die Sekunden, auch zusammen mit Masse und Wichtig; 0 gibt frei."""
    from appkern.leitstelle import als_masse, als_wichtig, halten
    gesehen: list[tuple[str | None, str | None, str | None]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append(tuple(r.headers.get(f"x-leitstelle-{k}") for k in ("halten", "art", "wichtig")))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1]}], "model": "bge"})

    async with leitstelle(handler) as ls:
        await ls.einbetten(["a"], modell="bge")
        with halten(300.4):
            await ls.einbetten(["a"], modell="bge")
            with als_masse():
                await ls.einbetten(["a"], modell="bge")
            with als_wichtig(), halten(0):
                await ls.einbetten(["a"], modell="bge")
        await ls.einbetten(["a"], modell="bge")
    assert gesehen == [(None, None, None), ("300", None, None), ("300", "masse", None), ("0", None, "ja"), (None, None, None)]


async def test_vorgabe_eines_dienstes():
    """LS-28: eine Leitstelle mit Vorgabe schickt mit jeder Anfrage Rechnerwunsch (prozentkodiert, in Reihenfolge) und
    Vorrang, auch an Dienste, gelesen beim Senden (eine geänderte Einstellung gilt sofort); eine Priorität beim Aufruf
    geht vor; das Original bleibt ohne."""
    gesehen: list[dict[str, str]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append({k: v for k, v in r.headers.items() if k in ("x-leitstelle-rechner", "x-leitstelle-prioritaet")})
        if r.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1]}], "model": "bge"})
        return httpx.Response(200, json={"ok": True})

    vorgabe = {"rechner": ["MacBook 32 GB", "mac-128"], "vorrang": "hoch"}
    async with leitstelle(handler) as ls:
        vorlesen = ls.mit_vorgabe(lambda: (vorgabe["rechner"], vorgabe["vorrang"]))
        await vorlesen.dienst("klangwerk-sprechen").json("POST", "/v1/audio/speech", json={"input": "x"})
        await vorlesen.einbetten(["a"], modell="bge", prioritaet="hintergrund")
        vorgabe.update(rechner=[], vorrang=None)
        await vorlesen.einbetten(["a"], modell="bge")
        await ls.einbetten(["a"], modell="bge")
    assert gesehen == [{"x-leitstelle-rechner": "MacBook%2032%20GB,mac-128", "x-leitstelle-prioritaet": "hoch"},
                       {"x-leitstelle-rechner": "MacBook%2032%20GB,mac-128", "x-leitstelle-prioritaet": "hintergrund"}, {}, {}]


async def test_einschaetzung_vor_dem_senden():
    gesendet: list[dict] = []

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.path == "/v1/einschaetzung" and r.headers["authorization"] == "Bearer ls_geheim"
        gesendet.append(json.loads(r.content))
        return httpx.Response(200, json={"sofort": False, "wartezeit_s": 42.0, "rechner": "MacBook 32 GB", "vor_dir": 2,
                                         "grund": "MacBook 32 GB ist für einen wichtigen Auftrag von Atelier freigehalten",
                                         "wichtige": [{"anwendung": "Atelier", "faehigkeit": "bild_erzeugen", "rechner": "MacBook 32 GB",
                                                       "zustand": "eingereiht", "seit_s": 5.0}], "abgelehnt": None})

    from appkern.leitstelle import als_wichtig
    async with leitstelle(handler) as ls:
        with als_wichtig():
            e = await ls.einschaetzung("musik", alternativen=["musik-klein"])
    assert gesendet == [{"model": "musik", "alternativen": ["musik-klein"], "art": "einzel", "wichtig": True}]
    assert not e.sofort and e.wichtige[0].anwendung == "Atelier"
    assert e.satz == "Wartet etwa 42 s auf MacBook 32 GB: MacBook 32 GB ist für einen wichtigen Auftrag von Atelier freigehalten; 2 vorher dran"


async def test_ohne_modell_ist_kein_modell():
    """Leitstelle seit 0.37.0 (LS-19): ohne Modell 400 modell_fehlt; für die App dieselbe Art wie ein unbekanntes Modell."""
    async with leitstelle(lambda r: fehler(400, "modell_fehlt", "Die Anwendung muss ihr Modell nennen")) as ls:
        with pytest.raises(KeinModell):
            await ls.chat(["Hallo"])


async def test_einordnen_schickt_fragen_und_liest_die_antwort():
    """PROTOKOLL 6.7 der Leitstelle: Text, Fragen und Modell im Körper, Masse als Kopf aus dem Kontext."""
    gesehen: list[tuple[dict, str | None]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.path == "/v1/einordnen" and r.headers["authorization"] == "Bearer ls_geheim"
        gesehen.append((json.loads(r.content), r.headers.get("x-leitstelle-art")))
        return httpx.Response(200, headers={"X-Leitstelle-Auftrag": "a-1"}, json={
            "antworten": {"bereich": {"wahl": "garten", "wahrscheinlichkeiten": {"garten": 0.8, "finanzen": 0.2}, "mittel": None, "runden": 1},
                          "dringend": {"wahl": "nein", "wahrscheinlichkeiten": {"ja": 0.1, "nein": 0.9}}},
            "modell": "Qwen3 Next 80B", "anfragen": 2, "dauer_ms": 410})

    from appkern.leitstelle import Frage, als_masse
    async with leitstelle(handler) as ls:
        with als_masse():
            e = await ls.einordnen("Rechnung vom Gärtner", {
                "bereich": Frage(frage="Welcher Bereich?", moeglichkeiten={"garten": "Garten", "finanzen": "Finanzen"}),
                "dringend": Frage(frage="Dringend?", art="ja_nein")}, modell="gross", anweisung="Haushaltsbelege")
    koerper, art = gesehen[0]
    assert art == "masse" and koerper["model"] == "gross" and koerper["anweisung"] == "Haushaltsbelege"
    assert koerper["fragen"]["dringend"] == {"frage": "Dringend?", "art": "ja_nein", "moeglichkeiten": {}}
    assert e.antworten["bereich"].wahl == "garten" and e.antworten["dringend"].wahrscheinlichkeiten["nein"] == 0.9
    assert e.anfragen == 2 and e.auftrag == "a-1" and e.modell == "Qwen3 Next 80B"


async def test_hoeren_reicht_den_hinweis_weiter(tmp_path: Path):
    from appkern.leitstelle import hoeren
    ton = tmp_path / "lied.mp3"
    ton.write_bytes(b"ID3" + b"\x00" * 500)
    gesehen: list[bytes] = []

    def handler(request):
        gesehen.append(request.content)
        return httpx.Response(200, json={"segments": [{"start": 1, "end": 2, "text": " Hallo ",
                                                       "words": [{"word": " Hallo", "start": 1, "end": 2}]}], "language": "de"})

    async with leitstelle(handler) as ls:
        mit = await hoeren(ls, "klangwerk-hoeren", ton, "auto", titel="Lied", hinweis="Liedtext, gesungen")
        await hoeren(ls, "klangwerk-hoeren", ton, "auto", titel="Lied")
    assert b'name="prompt"' in gesehen[0] and "Liedtext, gesungen".encode() in gesehen[0]
    assert b'name="prompt"' not in gesehen[1]
    assert mit.text == "Hallo" and mit.segmente[0].woerter[0].wort == "Hallo"
