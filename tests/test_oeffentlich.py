"""Ausstattung öffentlicher Seiten (oberflaeche/oeffentlich): Einbau in die gebaute Seite, Vorschau beim Teilen, Dienst."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

BAUEN = Path(__file__).resolve().parents[1] / "oberflaeche" / "oeffentlich" / "bauen.mjs"
KOPF = '<html lang="de"><head><title>Probe</title><meta name="description" content="Zeigt &amp; prüft" />{mehr}</head><body></body></html>'

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node fehlt")


def _seite(tmp_path, dateien):
    for name, inhalt in dateien.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(inhalt, encoding="utf-8")
    return tmp_path


def _bauen(ordner, *angaben):
    return subprocess.run(["node", str(BAUEN), str(ordner), "--projekt", "Probe", *angaben], capture_output=True, text=True, check=True).stdout


def _wert(dienst, name):
    return json.loads(re.search(rf"^const {name} = (.*);$", dienst, re.M).group(1))


def test_laedt_die_bausteine_einmal_in_jeder_seite(tmp_path):
    _seite(tmp_path, {"index.html": KOPF.format(mehr=""), "hilfe/index.html": KOPF.format(mehr=""), "entwuerfe/a.html": "<p>roh</p>"})
    _bauen(tmp_path, "--name", "Probe & Co", "--ohne", "entwuerfe")
    vorher = (tmp_path / "index.html").read_text(encoding="utf-8")
    _bauen(tmp_path, "--name", "Probe & Co", "--ohne", "entwuerfe")
    assert (tmp_path / "index.html").read_text(encoding="utf-8") == vorher
    assert vorher.count('src="/Probe/oeffentlich/seite.js?projekt=Probe&amp;name=Probe+%26+Co"') == 1
    assert "oeffentlich/seite.js" in (tmp_path / "hilfe/index.html").read_text(encoding="utf-8")
    assert (tmp_path / "entwuerfe/a.html").read_text(encoding="utf-8") == "<p>roh</p>"
    assert (tmp_path / "oeffentlich/seite.js").exists() and not (tmp_path / "dienst.js").exists()


def test_vorschau_ergaenzt_nur_was_fehlt(tmp_path):
    eigen = '<meta property="og:title" content="Eigener Titel" />'
    _seite(tmp_path, {"index.html": KOPF.format(mehr=eigen), "hilfe/index.html": KOPF.format(mehr=""), "vorschau.jpg": "x"})
    _bauen(tmp_path)
    start = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert start.count("og:title") == 1 and "Eigener Titel" in start
    assert 'property="og:description" content="Zeigt &amp; prüft"' in start
    assert 'property="og:image" content="https://hallowelt42.github.io/Probe/vorschau.jpg"' in start
    assert 'property="og:url" content="https://hallowelt42.github.io/Probe/hilfe/"' in (tmp_path / "hilfe/index.html").read_text(encoding="utf-8")


def test_dienst_kennt_den_vorrat(tmp_path):
    _seite(tmp_path, {"index.html": KOPF.format(mehr=""), "404.html": KOPF.format(mehr=""), "assets/index-BABXdf1F.js": "1", "assets/sterne-BABXdf1F.bin": "3",
                      "assets/alt-BABXdf1F.woff": "2", "daten/liste.json": "[]", "daten/sterne.json": "{}", "gross.mp3": "x" * 3_000_001})
    _bauen(tmp_path, "--dienst")
    dienst = (tmp_path / "dienst.js").read_text(encoding="utf-8")
    assert sorted(_wert(dienst, "DATEIEN")) == ["assets/index-BABXdf1F.js", "assets/sterne-BABXdf1F.bin", "daten/liste.json", "index.html", "oeffentlich/seite.js"]
    assert _wert(dienst, "FEST") == ["assets/index-BABXdf1F.js", "assets/sterne-BABXdf1F.bin"]
    assert _wert(dienst, "PROJEKT") == "Probe" and "__" not in dienst
    # die Zahl der Sterne ändert sich täglich, der Dienst soll davon nicht neu werden
    (tmp_path / "daten/sterne.json").write_text('{"sterne": 5}', encoding="utf-8")
    _bauen(tmp_path, "--dienst")
    assert (tmp_path / "dienst.js").read_text(encoding="utf-8") == dienst


def test_seite_an_der_wurzel_der_domain(tmp_path):
    _seite(tmp_path, {"index.html": KOPF.format(mehr=""), "hilfe/index.html": KOPF.format(mehr=""), "vorschau.jpg": "x"})
    _bauen(tmp_path, "--projekt", "HalloWelt42.github.io", "--dienst")
    hilfe = (tmp_path / "hilfe/index.html").read_text(encoding="utf-8")
    assert 'src="/oeffentlich/seite.js?' in hilfe
    assert 'property="og:url" content="https://hallowelt42.github.io/hilfe/"' in hilfe
    assert 'property="og:image" content="https://hallowelt42.github.io/vorschau.jpg"' in hilfe
    # Der Dienst beantwortet nur eigene Adressen, die Projektseiten daneben gehen an ihm vorbei
    probe = """
      const beantwortet = {}; let hoerer;
      globalThis.self = { location: new URL(process.argv[2]), addEventListener: (art, f) => { if (art === "fetch") hoerer = f; } };
      globalThis.fetch = async () => new Response(""); globalThis.caches = { open: async () => ({ match: async () => undefined }) };
      await import(process.argv[1]);
      for (const pfad of process.argv.slice(3)) {
        beantwortet[pfad] = false;
        hoerer({ request: { url: new URL(pfad, self.location).href, method: "GET", mode: "navigate", headers: new Headers() }, respondWith: () => (beantwortet[pfad] = true) });
      }
      console.log(JSON.stringify(beantwortet));"""

    def beantwortet(dienst, *pfade):
        aus = subprocess.run(["node", "--input-type=module", "-e", probe, str(tmp_path / "dienst.js"), dienst, *pfade], capture_output=True, text=True, check=True)
        return json.loads(aus.stdout)

    assert beantwortet("https://hallowelt42.github.io/dienst.js", "/", "/hilfe/", "/Countdown/", "/Countdown/index.html") == {
        "/": True, "/hilfe/": True, "/Countdown/": False, "/Countdown/index.html": False}
    # In einem Projektordner zeigt die App weiter auch Adressen, die nur sie kennt
    assert beantwortet("https://hallowelt42.github.io/Probe/dienst.js", "/Probe/nur-in-der-app", "/Countdown/") == {
        "/Probe/nur-in-der-app": True, "/Countdown/": False}


def test_vorrat_springt_ein_wenn_das_netz_haengt(tmp_path):
    _seite(tmp_path, {"index.html": KOPF.format(mehr="")})
    _bauen(tmp_path, "--dienst")
    probe = """
      let hoerer; const uhren = [];
      globalThis.setTimeout = (f, _ms, ...w) => uhren.push(() => f(...w));
      globalThis.self = { location: new URL("https://hallowelt42.github.io/Probe/dienst.js"), addEventListener: (art, f) => { if (art === "fetch") hoerer = f; } };
      const [netz, vorrat] = process.argv.slice(2);
      globalThis.fetch = () => netz === "haengt" ? new Promise(() => {}) : netz === "weg" ? Promise.reject(new TypeError("weg")) : Promise.resolve(new Response("netz"));
      globalThis.caches = { open: async () => ({ match: async () => vorrat === "voll" ? new Response("vorrat") : undefined }) };
      await import(process.argv[1]);
      let antwort;
      hoerer({ request: { url: "https://hallowelt42.github.io/Probe/", method: "GET", mode: "navigate", headers: new Headers() }, respondWith: (a) => (antwort = a) });
      if (netz === "haengt") uhren.forEach((f) => f());
      console.log(await antwort.then((a) => a.text(), () => "fehler"));"""

    def antwort(netz, vorrat):
        aus = subprocess.run(["node", "--input-type=module", "-e", probe, str(tmp_path / "dienst.js"), netz, vorrat], capture_output=True, text=True, check=True)
        return aus.stdout.strip()

    assert antwort("da", "voll") == "netz"
    assert antwort("haengt", "voll") == "vorrat"
    assert antwort("weg", "voll") == "vorrat"
    assert antwort("weg", "leer") == "fehler"
