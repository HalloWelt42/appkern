"""Anmeldeposten (hier mit der Kennung des Vorbaus am Mac) gegen eine nachgestellte Kellerwolke: Seitenaufrufe ohne Anmeldung landen auf der Anmeldeseite,
Schnittstellen bekommen 401; eine Anmeldung gilt nur für den Vorbau und nur für erlaubte Konten; Fehlversuche bremsen;
fällt die Kellerwolke aus, trägt eine bestätigte Sitzung weiter, eine unbestätigte nicht. Programme kommen mit dem
App-Schlüssel der Kellerwolke durch, nach denselben Regeln (HELF-169). Desktop-Apps melden sich als Gerät an und schicken
den Geräteschlüssel im Kopf X-Kellerwolke-Sitzung (NETZ-43); ohne Passwort koppeln sie sich mit einem Code aus der
Kellerwolke (NETZ-45)."""

from __future__ import annotations

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from appkern.posten.dienst import Einstellungen, erstellen
from appkern.posten.kellerwolke import Kellerwolke

KEKS = "vorbau_sitzung"

KONTEN = {"alpha": ("richtig", "admin", 1), "kind": ("auch", "mitglied", 2)}


#: App-Schlüssel -> (Konto, App)
SCHLUESSEL = {"kw_app_fundus": ("alpha", "Fundus"), "kw_app_spiel": ("kind", "Spiel")}


class ScheinKellerwolke:
    def __init__(self) -> None:
        self.sitzungen: dict[str, tuple[str, str]] = {}      # token -> (konto, app)
        self.aus = False
        self.abgemeldet: list[str] = []
        self.mit_rolle = True                                 # Kellerwolke ab 0.95.1 nennt die Rolle bei ablage/ich
        self.gefragt: list[str] = []
        self.geraete: list[dict] = []                         # was die Kellerwolke zum Koppeln mit Passwort bekam
        self.geraete_anmelden = True                          # Kellerwolke mit KW-26
        self.bremst = False
        self.codes: dict[str, str] = {}                       # gültiger Code -> Konto, je Code einmal einlösbar
        self.gekoppelt: list[dict] = []                       # was die Kellerwolke zum Koppeln mit Code bekam

    def __call__(self, r: httpx.Request) -> httpx.Response:
        if self.aus:
            raise httpx.ConnectError("weg", request=r)
        if r.url.path == "/api/v1/geraete/anmelden":
            return self._geraet(json.loads(r.content))
        if r.url.path == "/api/v1/geraete/koppeln":
            return self._koppeln(json.loads(r.content))
        if r.url.path == "/api/v1/auth/login":
            d = json.loads(r.content)
            konto = KONTEN.get(d["kennung"])
            if konto is None or konto[0] != d["passwort"]:
                return httpx.Response(401, json={"detail": "Anmeldung fehlgeschlagen"})
            token = f"t{len(self.sitzungen) + 1}"
            self.sitzungen[token] = (d["kennung"], d.get("fuer_app") or "")
            return httpx.Response(200, json={"token": token, "benutzer": {"id": konto[2], "name": d["kennung"], "rolle": konto[1]}})
        if r.url.path == "/api/v1/ablage/ich":
            schluessel = r.headers.get("authorization", "").removeprefix("Bearer ")
            self.gefragt.append(schluessel)
            if schluessel not in SCHLUESSEL:
                return httpx.Response(401, json={"detail": "Ungültiger App-Schlüssel"})
            name, app = SCHLUESSEL[schluessel]
            ich = {"app": app, "konto": name, "konto_id": str(KONTEN[name][2]), "rechte": []}
            return httpx.Response(200, json={**ich, "rolle": KONTEN[name][1]} if self.mit_rolle else ich)
        token = r.headers.get("x-kellerwolke-sitzung", "")
        if r.url.path == "/api/v1/auth/status":
            if token not in self.sitzungen:
                return httpx.Response(200, json={"angemeldet": False})
            name, app = self.sitzungen[token]
            return httpx.Response(200, json={"angemeldet": True, "app": app,
                                             "benutzer": {"id": KONTEN[name][2], "name": name, "rolle": KONTEN[name][1]}})
        if r.url.path == "/api/v1/auth/logout":
            self.sitzungen.pop(token, None)
            self.abgemeldet.append(token)
            return httpx.Response(204)
        return httpx.Response(404)

    def _geraet(self, d: dict) -> httpx.Response:
        if not self.geraete_anmelden:
            return httpx.Response(404, json={"detail": "Not Found"})
        if self.bremst:
            return httpx.Response(429, json={"detail": "Zu viele Versuche"}, headers={"Retry-After": "42"})
        # wie KW-26 (AnmeldenEingabe): fuer_app Pflicht, Gerätename 1 bis 60 Zeichen ohne Steuerzeichen, Art immer app
        if not d.get("fuer_app") or not re.fullmatch(r"[^\x00-\x1f]{1,60}", d.get("name", "").strip()):
            return httpx.Response(422, json={"detail": [{"msg": "ungültig"}]})
        self.geraete.append({k: v for k, v in d.items() if k != "passwort"})
        konto = KONTEN.get(d["kennung"])
        if konto is None or konto[0] != d["passwort"]:
            return httpx.Response(401, json={"detail": "Anmeldung fehlgeschlagen"})
        schluessel = f"kw_geraet_{len(self.geraete)}"
        self.sitzungen[schluessel] = (d["kennung"], d["fuer_app"])
        geraet = {"id": f"0000000{len(self.geraete)}-aaaa-bbbb-cccc-dddddddddddd", "name": d["name"], "art": "app",
                  "gekoppelt_am": "2026-12-02T20:00:00Z", "zuletzt_am": None, "zuletzt_adresse": None, "app": d["fuer_app"]}
        return httpx.Response(201, json={"schluessel": schluessel, "geraet": geraet,
                                         "benutzer": {"id": konto[2], "name": d["kennung"], "rolle": konto[1], "aktiv": True}})


    def _koppeln(self, d: dict) -> httpx.Response:
        if self.bremst:
            return httpx.Response(429, json={"detail": "Zu viele Versuche"}, headers={"Retry-After": "42"})
        # wie die Kellerwolke (KoppelnEingabe): Art webapp oder browser, Gerätename ohne Steuerzeichen
        if d.get("art") not in ("webapp", "browser") or not re.fullmatch(r"[^\x00-\x1f]{1,60}", d.get("name", "").strip()):
            return httpx.Response(422, json={"detail": [{"msg": "ungültig"}]})
        self.gekoppelt.append(d)
        kennung = self.codes.pop(d["code"], None)
        if kennung is None:
            return httpx.Response(404, json={"detail": "Dieser Code gilt nicht (mehr)."})
        konto = KONTEN[kennung]
        schluessel = f"kw_gekoppelt_{len(self.gekoppelt)}"
        self.sitzungen[schluessel] = (kennung, d.get("fuer_app") or "")
        geraet = {"id": f"1000000{len(self.gekoppelt)}-aaaa-bbbb-cccc-dddddddddddd", "name": d["name"], "art": d["art"],
                  "gekoppelt_am": "2026-12-04T20:00:00Z", "zuletzt_am": None, "zuletzt_adresse": None, "app": d.get("fuer_app")}
        return httpx.Response(201, json={"schluessel": schluessel, "geraet": geraet,
                                         "benutzer": {"id": konto[2], "name": kennung, "rolle": konto[1], "aktiv": True}})


@pytest.fixture
def aufbau():
    def bauen(**einstellungen):
        schein = ScheinKellerwolke()
        uhr = [1000.0]
        kw = Kellerwolke("https://kw.test", None, "Vorbau Mac", merken_s=60,
                         client=httpx.AsyncClient(base_url="https://kw.test", transport=httpx.MockTransport(schein)), uhr=lambda: uhr[0])
        e = Einstellungen(kellerwolke="https://kw.test", kennung="vorbau", app="Vorbau Mac", **einstellungen)
        c = TestClient(erstellen(e, kw), base_url="https://192.168.178.45:8459", follow_redirects=False)
        return c, schein, uhr
    return bauen


SEITE = {"accept": "text/html,application/xhtml+xml", "x-forwarded-method": "GET", "x-forwarded-uri": "/vorgaenge?seite=2"}


def anmelden(c, kennung="alpha", passwort="richtig", ziel="/vorgaenge?seite=2"):
    return c.post("/_vorbau/anmelden", data={"kennung": kennung, "passwort": passwort, "ziel": ziel}, headers={"x-vorbau-app": "Zusage"})


def test_ohne_anmeldung_seite_zur_anmeldung_schnittstelle_401(aufbau):
    c, _, _ = aufbau()
    r = c.get("/_vorbau/pruefen", headers=SEITE)
    assert r.status_code == 302 and r.headers["location"] == "/_vorbau/anmelden?ziel=%2Fvorgaenge%3Fseite%3D2"
    r = c.get("/_vorbau/pruefen", headers={"accept": "application/json", "x-forwarded-method": "GET", "x-forwarded-uri": "/api/x"})
    assert r.status_code == 401
    r = c.get("/_vorbau/pruefen", headers={**SEITE, "x-forwarded-method": "POST"})
    assert r.status_code == 401, "nur ein Seitenaufruf wird umgeleitet"
    seite = c.get("/_vorbau/anmelden?ziel=/x", headers={"x-vorbau-app": "Zusage"})
    assert seite.status_code == 200 and "<h1>Zusage</h1>" in seite.text and 'type="password"' in seite.text
    # ZUS-23: eine Web-App auf dem iPhone beginnt hier; ohne diese Zeilen kein Symbol und Browserleisten
    assert '<link rel="manifest" href="/site.webmanifest">' in seite.text
    assert 'rel="apple-touch-icon"' in seite.text and 'name="apple-mobile-web-app-capable" content="yes"' in seite.text
    assert 'name="mobile-web-app-capable" content="yes"' in seite.text and 'name="apple-mobile-web-app-title" content="Zusage"' in seite.text


def test_anmeldung_setzt_sicheren_keks_und_gilt(aufbau):
    c, schein, _ = aufbau()
    r = anmelden(c)
    assert r.status_code == 303 and r.headers["location"] == "/vorgaenge?seite=2"
    keks = r.headers["set-cookie"]
    assert keks.startswith(f"{KEKS}=") and "Secure" in keks and "HttpOnly" in keks and "SameSite=lax" in keks
    assert list(schein.sitzungen.values()) == [("alpha", "Vorbau Mac")], "die Sitzung gilt nur für den Vorbau"
    c.cookies.set(KEKS, r.cookies[KEKS])
    r = c.get("/_vorbau/pruefen", headers=SEITE)
    assert r.status_code == 200 and r.headers["x-vorbau-konto"] == "alpha"


def test_falsches_passwort_und_bremse(aufbau):
    c, _, _ = aufbau(fehlversuche=3)
    for _ in range(3):
        r = anmelden(c, passwort="falsch")
        assert r.status_code == 401 and "stimmen nicht" in r.text and KEKS not in r.headers.get("set-cookie", "")
    r = anmelden(c)
    assert r.status_code == 429 and "Zu viele" in r.text, "auch das richtige Passwort wartet, bis die Bremse löst"


def test_nur_erlaubte_konten(aufbau):
    c, schein, _ = aufbau()
    r = anmelden(c, "kind", "auch")
    assert r.status_code == 403 and "ist hier nicht zugelassen" in r.text and schein.sitzungen == {}, "die Sitzung ist sofort beendet"
    c2, _, _ = aufbau(erlaubt="kind")
    assert anmelden(c2, "kind", "auch").status_code == 303
    assert anmelden(c2).status_code == 403, "mit Liste gilt nur die Liste"


def test_fremde_und_volle_sitzungen_gelten_nicht(aufbau):
    c, schein, _ = aufbau()
    schein.sitzungen["voll"] = ("alpha", "")
    schein.sitzungen["andere"] = ("alpha", "Assistent")
    for token in ("voll", "andere", "erfunden"):
        c.cookies.set(KEKS, token)
        assert c.get("/_vorbau/pruefen", headers=SEITE).status_code == 302, token


def test_ausfall_der_kellerwolke(aufbau):
    c, schein, uhr = aufbau()
    token = anmelden(c).cookies[KEKS]
    schein.aus = True
    uhr[0] += 3600                                              # Merker abgelaufen, Kellerwolke weg
    c.cookies.set(KEKS, token)
    assert c.get("/_vorbau/pruefen", headers=SEITE).status_code == 200, "bestätigte Sitzung trägt durch den Ausfall"
    c.cookies.set(KEKS, "nie-bestaetigt")
    assert c.get("/_vorbau/pruefen", headers=SEITE).status_code == 503
    assert anmelden(c).status_code == 503 and "nicht erreichbar" in anmelden(c).text
    uhr[0] += 25 * 3600
    c.cookies.set(KEKS, token)
    assert c.get("/_vorbau/pruefen", headers=SEITE).status_code == 503, "nach einem Tag ohne Bestätigung nicht mehr"


def test_ziel_bleibt_auf_dem_rechner(aufbau):
    c, _, _ = aufbau()
    for boese in ("//boese.example/x", "https://boese.example", "boese", "/_vorbau/anmelden"):
        assert anmelden(c, ziel=boese).headers["location"] == "/", boese


def test_abmelden(aufbau):
    c, schein, _ = aufbau()
    token = anmelden(c).cookies[KEKS]
    c.cookies.set(KEKS, token)
    r = c.post("/_vorbau/abmelden")
    assert r.status_code == 303 and r.headers["location"] == "/_vorbau/anmelden" and token in schein.abgemeldet
    assert f'{KEKS}=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]


def test_statisch_ohne_pfadausbruch(aufbau):
    c, _, _ = aufbau()
    assert c.get("/_vorbau/statisch/barlow-latin-400-normal.woff2").status_code == 200
    assert c.get("/_vorbau/statisch/..%2F..%2Fposten.py").status_code == 404


def test_eigene_kennung_ergibt_keks_pfad_und_koepfe():
    """Zusage auf dem Pi: eigener Posten, nichts heißt dort Vorbau."""
    e = Einstellungen(kellerwolke="https://kw.test", kennung="zusage", app="Zusage")
    assert (e.keks, e.pfad, e.kopf("App"), e.kopf("Konto")) == ("zusage_sitzung", "/_zusage", "X-Zusage-App", "X-Zusage-Konto")
    c = TestClient(erstellen(e), base_url="https://192.168.178.49:8459", follow_redirects=False)
    r = c.get("/_zusage/pruefen", headers=SEITE)
    assert r.status_code == 302 and r.headers["location"].startswith("/_zusage/anmelden?ziel=")
    seite = c.get("/_zusage/anmelden")
    assert "<h1>Zusage</h1>" in seite.text and 'action="/_zusage/anmelden"' in seite.text and "/_zusage/statisch/barlow" in seite.text
    assert c.get("/_zusage/statisch/barlow-latin-400-normal.woff2").status_code == 200


def test_name_der_app_mit_umlaut_aus_dem_kopf(aufbau):
    """Der Vorschaltdienst schickt den Namen als UTF-8; die Seite zeigt ihn richtig (NAME-10)."""
    c, _, _ = aufbau()
    seite = c.get("/_vorbau/anmelden?ziel=/x", headers={"x-vorbau-app": "BücherFreunde".encode("utf-8")})
    assert "BücherFreunde" in seite.text and "BÃ" not in seite.text


def app(schluessel: str, **mehr) -> dict:
    """Ein Programm ruft: ohne Keks, mit dem App-Schlüssel; auch wenn es Seiten haben will."""
    return {**SEITE, "authorization": f"Bearer {schluessel}", **mehr}


def test_programm_mit_app_schluessel_kommt_durch(aufbau):
    c, schein, _ = aufbau()
    r = c.get("/_vorbau/pruefen", headers=app("kw_app_fundus"))
    assert r.status_code == 200 and r.headers["x-vorbau-konto"] == "alpha"
    assert c.get("/_vorbau/pruefen", headers=app("kw_app_fundus")).status_code == 200
    assert schein.gefragt == ["kw_app_fundus"], "bestätigt gilt eine Weile ohne Nachfrage"


def test_app_schluessel_nach_denselben_regeln_und_nie_zur_anmeldeseite(aufbau):
    c, _, _ = aufbau()
    for schluessel in ("kw_app_falsch", "kw_app_spiel"):            # unbekannt; Konto ohne Rolle admin
        r = c.get("/_vorbau/pruefen", headers=app(schluessel))
        assert r.status_code == 401 and "App-Schlüssel" in r.json()["detail"], schluessel
    c2, _, _ = aufbau(erlaubt="kind")
    assert c2.get("/_vorbau/pruefen", headers=app("kw_app_spiel")).status_code == 200
    assert c2.get("/_vorbau/pruefen", headers=app("kw_app_fundus")).status_code == 401, "mit Liste gilt nur die Liste"


def test_anderer_kopf_authorization_bleibt_sache_der_app(aufbau):
    """Ein fremdes Token (kein App-Schlüssel der Kellerwolke) fragt die Kellerwolke nie; ohne Keks geht es wie bisher
    zur Anmeldung."""
    c, schein, _ = aufbau()
    r = c.get("/_vorbau/pruefen", headers=app("eigenes-token-der-app"))
    assert r.status_code == 302 and schein.gefragt == []
    r = c.get("/_vorbau/pruefen", headers={**SEITE, "authorization": "Basic a3c6eA=="})
    assert r.status_code == 302 and schein.gefragt == []


def test_keks_geht_vor_app_schluessel(aufbau):
    c, schein, _ = aufbau()
    c.cookies.set(KEKS, anmelden(c).cookies[KEKS])
    assert c.get("/_vorbau/pruefen", headers=app("kw_app_falsch")).status_code == 200 and schein.gefragt == []


def test_app_schluessel_im_ausfall(aufbau):
    c, schein, uhr = aufbau()
    assert c.get("/_vorbau/pruefen", headers=app("kw_app_fundus")).status_code == 200
    schein.aus = True
    uhr[0] += 3600
    assert c.get("/_vorbau/pruefen", headers=app("kw_app_fundus")).status_code == 200, "bestätigt trägt durch den Ausfall"
    assert c.get("/_vorbau/pruefen", headers=app("kw_app_spiel")).status_code == 503
    uhr[0] += 25 * 3600
    assert c.get("/_vorbau/pruefen", headers=app("kw_app_fundus")).status_code == 503


def test_kellerwolke_ohne_rolle_laesst_nur_die_liste_durch(aufbau):
    """Vor Kellerwolke 0.95.1 fehlt die Rolle: ohne Liste kommt kein Programm durch (lieber zu als offen)."""
    c, schein, _ = aufbau()
    schein.mit_rolle = False
    assert c.get("/_vorbau/pruefen", headers=app("kw_app_fundus")).status_code == 401
    c2, schein2, _ = aufbau(erlaubt="alpha")
    schein2.mit_rolle = False
    assert c2.get("/_vorbau/pruefen", headers=app("kw_app_fundus")).status_code == 200


# Desktop-Apps (NETZ-43): Anmeldung als Gerät, danach der Geräteschlüssel im Kopf statt des Kekses.

KOPF = "x-kellerwolke-sitzung"
PROGRAMM = {"accept": "application/json", "x-forwarded-method": "GET", "x-forwarded-uri": "/api/v1/zustand"}


def geraet(c, kennung="alpha", passwort="richtig", name="Klartext auf Prüfrechner"):
    return c.post("/_vorbau/geraet", json={"kennung": kennung, "passwort": passwort, "name": name})


def test_geraet_anmelden_ergibt_schluessel_fuer_den_kopf(aufbau):
    c, schein, uhr = aufbau()
    r = geraet(c, " alpha ", name=" Klartext auf Prüfrechner ")
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store" and "set-cookie" not in r.headers
    d = r.json()
    assert d == {"schluessel": "kw_geraet_1", "konto": "alpha",
                 "geraet": {"id": "00000001-aaaa-bbbb-cccc-dddddddddddd", "name": "Klartext auf Prüfrechner"},
                 "abmelden": "/_vorbau/abmelden"}
    assert schein.geraete == [{"kennung": "alpha", "name": "Klartext auf Prüfrechner", "fuer_app": "Vorbau Mac"}]
    uhr[0] += 3600                                              # nicht nur gemerkt: die Kellerwolke bestätigt den Kopf
    r = c.get("/_vorbau/pruefen", headers={**PROGRAMM, KOPF: d["schluessel"]})
    assert r.status_code == 200 and r.headers["x-vorbau-konto"] == "alpha"
    assert c.get("/_vorbau/pruefen", headers={**SEITE, KOPF: d["schluessel"]}).status_code == 200, "auch für Seiten"


def test_abweisung_an_programme_mit_kennzeichen_und_pfad(aufbau):
    c, schein, _ = aufbau()
    r = c.get("/_vorbau/pruefen", headers=PROGRAMM)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Kellerwolke-Sitzung"
    assert r.json() == {"detail": "Anmeldung nötig", "anmelden": "/_vorbau/geraet", "koppeln": "/_vorbau/koppeln"}
    schein.sitzungen["voll"] = ("alpha", "")                  # eine volle Sitzung der Kellerwolke gilt hier nicht
    for schluessel in ("kw_geraet_erfunden", "voll"):
        r = c.get("/_vorbau/pruefen", headers={**SEITE, KOPF: schluessel})
        assert r.status_code == 401, "ein Kopf wird nie auf die Anmeldeseite geschickt"
        assert r.headers["www-authenticate"] == "Kellerwolke-Sitzung" and r.json()["anmelden"] == "/_vorbau/geraet"


def test_browser_unveraendert(aufbau):
    c, _, _ = aufbau()
    r = c.get("/_vorbau/pruefen", headers=SEITE)
    assert r.status_code == 302 and r.headers["location"] == "/_vorbau/anmelden?ziel=%2Fvorgaenge%3Fseite%3D2"
    assert "www-authenticate" not in r.headers
    c.cookies.set(KEKS, anmelden(c).cookies[KEKS])
    assert c.get("/_vorbau/pruefen", headers=SEITE).status_code == 200
    assert c.get("/_vorbau/pruefen", headers={**SEITE, KOPF: "kw_geraet_erfunden"}).status_code == 200, "der Keks geht vor"


def test_geraet_falsches_passwort_und_bremse(aufbau):
    c, _, _ = aufbau(fehlversuche=2)
    for _ in range(2):
        r = geraet(c, passwort="falsch")
        assert r.status_code == 401 and "www-authenticate" not in r.headers and "schluessel" not in r.json()
    r = geraet(c)
    assert r.status_code == 429 and 0 < int(r.headers["retry-after"]) <= 600, "die Bremse gilt mit der Anmeldeseite"
    assert anmelden(c).status_code == 429


def test_geraet_mit_nicht_zugelassenem_konto_ist_sofort_getrennt(aufbau):
    c, schein, _ = aufbau()
    r = geraet(c, "kind", "auch")
    assert r.status_code == 403 and "nicht zugelassen" in r.json()["detail"] and "schluessel" not in r.json()
    assert schein.abgemeldet == ["kw_geraet_1"] and schein.sitzungen == {}
    c2, _, _ = aufbau(erlaubt="kind")
    assert geraet(c2, "kind", "auch").status_code == 201


def test_geraet_ohne_kellerwolke_und_mit_fehlern(aufbau):
    c, schein, _ = aufbau()
    assert geraet(c, name="").status_code == 422 and schein.geraete == []
    assert geraet(c, name="x" * 61).status_code == 422
    r = geraet(c, name="Klartext\x07")
    assert r.status_code == 422 and "Gerätename" in r.json()["detail"], "die Kellerwolke lehnt ab: keine Störung (503)"
    schein.bremst = True
    r = geraet(c)
    assert r.status_code == 429 and r.headers["retry-after"] == "42"
    schein.bremst, schein.geraete_anmelden = False, False
    assert geraet(c).status_code == 404, "eine Kellerwolke ohne Anmeldung von Geräten"
    schein.aus = True
    assert geraet(c).status_code == 503


def test_abmelden_per_kopf_trennt_das_geraet(aufbau):
    c, schein, _ = aufbau()
    d = geraet(c).json()
    r = c.post(d["abmelden"], headers={KOPF: d["schluessel"]})
    assert r.status_code == 204 and "set-cookie" not in r.headers and schein.abgemeldet == [d["schluessel"]]
    r = c.get("/_vorbau/pruefen", headers={**PROGRAMM, KOPF: d["schluessel"]})
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Kellerwolke-Sitzung", "getrennt gilt sofort"
    d = geraet(c).json()
    schein.aus = True
    assert c.post(d["abmelden"], headers={KOPF: d["schluessel"]}).status_code == 503, "nicht getrennt: die App sagt es"


def test_geraeteschluessel_im_ausfall(aufbau):
    c, schein, uhr = aufbau()
    schluessel = geraet(c).json()["schluessel"]
    schein.aus = True
    uhr[0] += 3600
    assert c.get("/_vorbau/pruefen", headers={**PROGRAMM, KOPF: schluessel}).status_code == 200
    r = c.get("/_vorbau/pruefen", headers={**PROGRAMM, KOPF: "kw_geraet_nie"})
    assert r.status_code == 503 and "www-authenticate" not in r.headers, "Ausfall ist keine Abweisung"


# Browser (Sec-Fetch-*) genau wie vor NETZ-43: der Kopf gehört der App dahinter, eine Abweisung ohne Kennzeichen.

BROWSER = {"sec-fetch-mode": "cors", "sec-fetch-site": "same-origin", "sec-fetch-dest": "empty"}
SKRIPT = {**BROWSER, "accept": "*/*", "x-forwarded-method": "GET", "x-forwarded-uri": "/api/v1/app"}


def test_browser_skript_ohne_keks_bekommt_401_ohne_kennzeichen(aufbau):
    """Eine Appkern-Oberfläche beendet bei einem Kennzeichen ihre eigene Anmeldung; der abgelaufene Keks des Postens
    darf das nicht auslösen. Ihre eigene Sitzung im Kopf fragt der Posten nicht bei der Kellerwolke nach."""
    c, schein, _ = aufbau()
    for koepfe in (SKRIPT, {**SKRIPT, KOPF: "sitzung-der-app"}, {**SKRIPT, KOPF: "kw_geraet_erfunden"}):
        r = c.get("/_vorbau/pruefen", headers=koepfe)
        assert r.status_code == 401 and "www-authenticate" not in r.headers and r.json() == {"detail": "Anmeldung nötig"}
    schein.aus = True
    r = c.get("/_vorbau/pruefen", headers={**SKRIPT, KOPF: "sitzung-der-app"})
    assert r.status_code == 401, "ohne Keks fragt der Posten die Kellerwolke gar nicht"
    seite = {**SEITE, "sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}
    r = c.get("/_vorbau/pruefen", headers={**seite, KOPF: "sitzung-der-app"})
    assert r.status_code == 302 and "www-authenticate" not in r.headers


def test_browser_mit_keks_und_eigener_sitzung_der_app(aufbau):
    c, schein, _ = aufbau()
    c.cookies.set(KEKS, anmelden(c).cookies[KEKS])
    r = c.get("/_vorbau/pruefen", headers={**SKRIPT, KOPF: "sitzung-der-app"})
    assert r.status_code == 200 and r.headers["x-vorbau-konto"] == "alpha"
    # Abmelden aus dem Browser beendet den Keks, nie die Sitzung der App im Kopf
    r = c.post("/_vorbau/abmelden", headers={**BROWSER, KOPF: "sitzung-der-app"})
    assert r.status_code == 303 and schein.abgemeldet == ["t1"]


def test_geraeteschluessel_gilt_nur_ohne_sec_fetch(aufbau):
    """Ein Geräteschlüssel aus einem Browser zählt nicht; die Desktop-App schickt keine Sec-Fetch-Köpfe."""
    c, _, _ = aufbau()
    schluessel = geraet(c).json()["schluessel"]
    assert c.get("/_vorbau/pruefen", headers={**PROGRAMM, KOPF: schluessel}).status_code == 200
    assert c.get("/_vorbau/pruefen", headers={**SKRIPT, KOPF: schluessel}).status_code == 401


# Koppeln mit Code (NETZ-45): die App kennt nur den Vorbau, den Namen seiner Sitzung in der Kellerwolke setzt der Posten.

def koppeln(c, code="ABCD2345", name="Klartext auf Prüfrechner"):
    return c.post("/_vorbau/koppeln", json={"code": code, "name": name})


def test_koppeln_mit_code_ergibt_schluessel_fuer_den_posten(aufbau):
    c, schein, uhr = aufbau()
    schein.codes["ABCD2345"] = "alpha"
    r = koppeln(c, " abcd-2345 ", " Klartext auf Prüfrechner ")
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store" and "set-cookie" not in r.headers
    d = r.json()
    assert d == {"schluessel": "kw_gekoppelt_1", "konto": "alpha",
                 "geraet": {"id": "10000001-aaaa-bbbb-cccc-dddddddddddd", "name": "Klartext auf Prüfrechner"},
                 "abmelden": "/_vorbau/abmelden"}
    assert schein.gekoppelt == [{"code": "ABCD2345", "name": "Klartext auf Prüfrechner", "art": "webapp",
                                 "fuer_app": "Vorbau Mac"}], "gebunden an den Posten, wie getippt eingelöst"
    uhr[0] += 3600
    r = c.get("/_vorbau/pruefen", headers={**PROGRAMM, KOPF: d["schluessel"]})
    assert r.status_code == 200 and r.headers["x-vorbau-konto"] == "alpha"
    assert koppeln(c, "ABCD2345").status_code == 404, "ein Code gilt nur einmal"


def test_falscher_code_und_bremse(aufbau):
    c, schein, _ = aufbau(fehlversuche=2)
    for _ in range(2):
        r = koppeln(c, "FALSCH12")
        assert r.status_code == 404 and "neuen" in r.json()["detail"] and "schluessel" not in r.json()
    schein.codes["ABCD2345"] = "alpha"
    r = koppeln(c)
    assert r.status_code == 429 and 0 < int(r.headers["retry-after"]) <= 600, "falsche Codes bremsen wie Passwörter"
    assert geraet(c).status_code == 429 and anmelden(c).status_code == 429
    assert schein.codes == {"ABCD2345": "alpha"}, "gebremst geht nichts an die Kellerwolke"


def test_koppeln_mit_nicht_zugelassenem_konto_ist_sofort_getrennt(aufbau):
    c, schein, _ = aufbau()
    schein.codes["KIND2345"] = "kind"
    r = koppeln(c, "KIND2345")
    assert r.status_code == 403 and "nicht zugelassen" in r.json()["detail"] and "schluessel" not in r.json()
    assert schein.abgemeldet == ["kw_gekoppelt_1"] and schein.sitzungen == {}


def test_koppeln_mit_fehlern_und_ohne_kellerwolke(aufbau):
    c, schein, _ = aufbau()
    for code in ("", "äöü-", "x" * 33):
        assert koppeln(c, code).status_code == 422 and schein.gekoppelt == []
    assert koppeln(c, "äöü-").json() == {"detail": "Der Code besteht aus Buchstaben und Ziffern"}
    assert koppeln(c, name="").status_code == 422 and schein.gekoppelt == []
    r = koppeln(c, name="Klartext\x07")
    assert r.status_code == 422 and "Gerätename" in r.json()["detail"], "die Kellerwolke lehnt ab: keine Störung (503)"
    schein.bremst = True
    r = koppeln(c)
    assert r.status_code == 429 and r.headers["retry-after"] == "42"
    schein.bremst, schein.aus = False, True
    assert koppeln(c).status_code == 503
