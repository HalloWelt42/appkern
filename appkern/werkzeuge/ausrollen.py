"""Ausrollen einer App auf den Pi, für jede App gleich (Lehren 3 bis 6 der Transkription). Angaben in
`deploy/ausrollen.toml` (oder einer anderen Datei mit `--ziel`, etwa für einen Probestand in eigenem Ordner mit
eigenen Ports); was das Haus angeht (Rechner, Ordner, Adresse, Namen im Zertifikat, Leitstelle), steht nicht im Repo,
sondern kommt mit `--ergaenzung` aus einer privaten Datei und füllt nur, was die Angaben selbst nicht nennen.
Aufgerufen vom Mac aus über `tools/ausrollen.sh`. Bricht beim ersten Fehler ab:

1. nur gepushte Stände, Tests hier grün, Appkern in Oberfläche und Backend auf demselben Commit
2. auf dem Pi: Docker mit Compose; nutzt die App Ton, meldet die Leitstelle den Tondienst (gerechnet wird auf dem Mac,
   der Pi liefert nur Daten; fehlt er, ist das eine Warnung, kein Abbruch: der Mac kann gerade schlafen)
3. Zertifikat der Hausstelle für den Vorschaltdienst, noch mindestens 60 Tage gültig, sonst neu ausgestellt
4. Stand holen, Abbild bauen (der alte Stand läuft weiter)
5. warten, bis die App keinen laufenden Auftrag hat, dann Datenbank sichern nach der Regel der Sicherung (im eben
   gebauten Abbild, mit den Einstellungen der App: nur, wenn die jüngste älter als 24 Stunden ist und sich etwas
   geändert hat; höchstens drei bleiben) und neu starten; der Vorschaltdienst startet jedes Mal neu (geänderte
   eingehängte Dateien bemerkt Docker nicht).
   Mit `--auslaufen` (für Apps, die tagelang durcharbeiten, Angaben unter [auslaufen] in deploy/ausrollen.toml): statt
   auf eine Lücke zu warten, hält die App an, der laufende Schritt läuft aus (Wartendes bleibt in der Warteschlange),
   dann wird ausgerollt und danach der Zustand von vorher hergestellt und geprüft, dass die Arbeit wieder läuft. Der
   Zustand von vorher liegt bis dahin in deploy/.auslaufen-vorher.json; bricht etwas ab, stellt ihn der nächste Lauf
   mit --auslaufen zuerst wieder her.
6. über HTTPS melden Server, gebaute Oberfläche und version.json dieselbe Fassung; die Seite kommt über HTTP/2; Symbole
   für Tab, Startbildschirm und Web-App sowie das Manifest antworten mit 200 und dem richtigen Typ, die Symbole des
   Startbildschirms sind deckend (sonst zeigt iOS keins), außer die App stellt `symbole = "durchsichtig"` ein
7. nur nach einem gelungenen Ausrollen: auf dem Pi verwaiste Abbilder entfernen (der vorige Stand jeder App, die dort
   baut) und den Baucache auf `baucache_gb` kürzen (Vorgabe 20, `BAUCACHE_GB` in der Umgebung geht vor); nach einem
   Fehlschlag bleibt alles, das alte Abbild ist dann der Rückweg
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import tomllib
from typing import Literal
from pathlib import Path

from collections.abc import Mapping

import httpx
from pydantic import BaseModel, Field, model_validator

from .regeln import regeln_pruefen
from appkern.einstellungen.dienst import umgebung_vorsilbe

SCHWELLE_S = 60 * 86400
BAUCACHE_GB = 20         # Vorgabe: so viel Baucache bleibt nach dem Aufräumen (Einstellung baucache_gb, BAUCACHE_GB)
SICHERUNGEN = "sicherungen"   # Ordner der Sicherungen im Ordner der App (im Abbild /app/sicherungen, siehe Vorlage)
IM_ABBILD = "/sicherung"      # dort sieht der Aufruf der Sicherung im Abbild Daten und Sicherungen (eigens eingebunden)
SYMBOLE = {"favicon.ico": "image/", "favicon-32.png": "image/png", "apple-touch-icon.png": "image/png",
           "icon-192.png": "image/png", "icon-512.png": "image/png", "icon-maskable-512.png": "image/png",
           "site.webmanifest": "application/manifest+json"}
DECKEND = ("icon-192.png", "icon-512.png", "apple-touch-icon.png")


class Zugaenge(BaseModel):
    """Zugänge, die das Ausrollen besorgt (HELF-77, docs/ZUGAENGE.md): kein Schlüssel wird mehr von Hand eingetragen."""

    name: str = Field(min_length=1)       # Name der App in Leitstelle und Kellerwolke
    leitstelle: list[str] = []            # Fähigkeiten, die die App in der Leitstelle braucht (text, einbettung ...)
    bildarchiv: bool = False              # in der Leitstelle ein Bildarchiv: holt erzeugte Bilder anderer Apps ab (Bildablage)
    kellerwolke: str | None = None        # Konto der Kellerwolke, dem die App gehört: dann auch ihr App-Schlüssel dort

    @model_validator(mode="after")
    def _etwas(self) -> "Zugaenge":
        if not self.leitstelle and not self.kellerwolke:
            raise ValueError("[zugaenge] nennt weder Fähigkeiten der Leitstelle noch ein Konto der Kellerwolke")
        return self


class Ziel(BaseModel):
    kennung: str            # Name des App-Dienstes in compose.pi.yml, der Zertifikate und der Datenbank
    rechner: str            # ssh-Ziel, etwa pi@192.168.1.20
    wurzel: str             # Ordner der App auf dem Pi
    adresse: str            # https://... des Vorschaltdienstes
    repo: str               # woher der Pi den Stand holt
    namen: list[str]        # Namen und Adressen im Zertifikat
    zweig: str = "main"
    compose: str = "compose.pi.yml"    # Compose-Datei im Ordner der App; das Projekt heißt wie der Ordner
    ton: bool = False       # die App nutzt die Tonarbeit über den Tondienst: die Leitstelle muss ihn melden
    leitstelle: str | None = None   # Adresse der Leitstelle, vom Pi aus erreichbar (nötig mit Ton)
    auslaufen: Auslaufen | None = None   # Weg für --auslaufen (Apps, die tagelang durcharbeiten)
    baucache_gb: int = Field(BAUCACHE_GB, ge=1)   # so viel Baucache bleibt nach dem Aufräumen auf dem Rechner, in GB
    # "deckend": Startbildschirm-Symbole ohne durchsichtige Stellen (sonst füllt iOS sie schwarz oder zeigt keins);
    # "durchsichtig": die App will ihr Symbol freigestellt auch dort (Entscheidung des Nutzers, mit Grund in der Datei)
    symbole: Literal["deckend", "durchsichtig"] = "deckend"
    zugaenge: Zugaenge | None = None   # Zugänge, die das Ausrollen besorgt (Abschnitt [zugaenge])

    @model_validator(mode="after")
    def _ton_braucht_leitstelle(self) -> "Ziel":
        if self.ton and not self.leitstelle:
            raise ValueError("Mit ton = true braucht das Ziel leitstelle (Prüfung des Tondienstes)")
        return self

    @model_validator(mode="after")
    def _zugaenge_brauchen_leitstelle(self) -> "Ziel":
        if self.zugaenge and self.zugaenge.leitstelle and not self.leitstelle:
            raise ValueError("Mit [zugaenge] braucht das Ziel leitstelle (dort entsteht der Zugang)")
        return self

    @model_validator(mode="after")
    def _eigener_name(self) -> "Ziel":
        """<kennung>.local steht in jedem Zertifikat: der Vorschaltdienst nimmt ihn als Vorgabe, wenn ein Gerät ohne
        Servernamen anfragt (Zugriff über die Adresse), so steht keine Heimadresse in seiner Einstellung."""
        name = f"{self.kennung}.local"
        if name not in self.namen:
            self.namen = [*self.namen, name]
        return self

    @property
    def einrichtungscode_ort(self) -> str:
        return f"{self.rechner}:{self.wurzel}/daten/einrichtungscode"

    @property
    def datenbank(self) -> str:
        """Die Datenbank der App, relativ zu ihrem Ordner."""
        return f"daten/{self.kennung}.sqlite"


class Auslaufen(BaseModel):
    """Befehle im Container der App (docker compose exec) für das Ausrollen mit --auslaufen."""

    anhalten: str           # hält die App an und gibt ihren Zustand davor aus (eine Zeile JSON)
    ruhig: str              # Rückgabe 0, wenn nichts mehr in Arbeit ist; sonst 1 und der Grund
    fortsetzen: str         # liest den Zustand davor von der Eingabe und stellt ihn her
    laeuft: str | None = None   # Rückgabe 0, wenn die Arbeit wieder läuft (geprüft nach dem Fortsetzen)
    hoechstens_s: int = 1800    # so lange darf der laufende Schritt auslaufen


class Abbruch(Exception):
    pass


ZIEL_DATEI = Path("deploy") / "ausrollen.toml"


def laden(wurzel: Path, datei: Path = ZIEL_DATEI, ergaenzung: Path | None = None,
          umgebung: Mapping[str, str] = os.environ) -> Ziel:
    """Die Angaben des Ziels; eine Ergänzung (TOML) füllt nur Felder, die die Angaben nicht selbst nennen, auch in
    Abschnitten (etwa das Konto der Kellerwolke in [zugaenge], wenn die App dort nur ihre Fähigkeiten nennt).
    `BAUCACHE_GB` in der Umgebung geht vor (derselbe Name wie im Ausrollen der Leitstelle)."""
    roh = tomllib.loads((wurzel / datei).read_text(encoding="utf-8"))
    if ergaenzung is not None:
        _ergaenzen(roh, tomllib.loads(Path(ergaenzung).read_text(encoding="utf-8")))
    if umgebung.get("BAUCACHE_GB"):
        roh["baucache_gb"] = umgebung["BAUCACHE_GB"]
    return Ziel.model_validate(roh)


def _ergaenzen(ziel: dict, ergaenzung: Mapping) -> None:
    """Füllt in `ziel`, was fehlt; Abschnitte, die beide haben, Feld für Feld."""
    for schluessel, wert in ergaenzung.items():
        if isinstance(ziel.get(schluessel), dict) and isinstance(wert, Mapping):
            _ergaenzen(ziel[schluessel], wert)
        else:
            ziel.setdefault(schluessel, wert)


def _lauf(befehl: list[str], *, ort: Path | None = None) -> str:
    erg = subprocess.run(befehl, cwd=ort, capture_output=True, text=True)
    if erg.returncode != 0:
        raise Abbruch((erg.stdout + erg.stderr).strip() or f"{befehl[0]} endete mit {erg.returncode}")
    return erg.stdout.strip()


def _ssh(z: Ziel, skript: str) -> str:
    return _lauf(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", z.rechner, skript])


def _schritt(titel: str) -> None:
    print(f"\n== {titel}", flush=True)


def appkern_staende(wurzel: Path) -> tuple[str, str | None]:
    """(Commit der Oberfläche aus package-lock.json, Commit des Backends aus requirements.txt oder None)."""
    lock = json.loads((wurzel / "frontend" / "package-lock.json").read_text())
    oberflaeche = lock["packages"]["node_modules/appkern-oberflaeche"]["resolved"].rsplit("#", 1)[1]
    m = re.search(r"appkern(?:\[[^\]]*\])? @ https://github\.com/HalloWelt42/appkern/archive/([0-9a-f]{7,40})\.tar\.gz",
                  (wurzel / "backend" / "requirements.txt").read_text())
    return oberflaeche, m.group(1) if m else None


def stand_und_tests(z: Ziel, wurzel: Path) -> None:
    _schritt("Stand und Tests")
    if _lauf(["git", "status", "--porcelain"], ort=wurzel):
        raise Abbruch("Erst committen.")
    _lauf(["git", "fetch", "-q", "origin"], ort=wurzel)
    if _lauf(["git", "rev-parse", "HEAD"], ort=wurzel) != _lauf(["git", "rev-parse", f"origin/{z.zweig}"], ort=wurzel):
        raise Abbruch(f"Erst pushen ({z.zweig} ist nicht auf origin).")
    # Harte Architekturregeln über das ganze Repo: auch was an den Haken vorbei committet wurde, geht nicht in Betrieb
    regelbefunde = regeln_pruefen([wurzel / n for n in _lauf(["git", "ls-files"], ort=wurzel).splitlines()], wurzel)
    if regelbefunde:
        print("\n".join(str(b) for b in regelbefunde[:20]))
        raise Abbruch(f"{len(regelbefunde)} Befunde der Architekturregeln (python -m appkern.werkzeuge regeln)")
    tests = subprocess.run([".venv/bin/python", "-m", "pytest", "-q", "--tb=short"], cwd=wurzel / "backend",
                           capture_output=True, text=True)
    print((tests.stdout.strip().splitlines() or [""])[-1])
    if tests.returncode != 0:
        protokoll = testprotokoll(wurzel.name, tests.stdout + tests.stderr)
        print(fehlerzeilen(tests.stdout))
        raise Abbruch(f"Tests nicht grün (ganze Ausgabe: {protokoll})")
    oberflaeche, backend = appkern_staende(wurzel)
    if backend != oberflaeche:
        raise Abbruch(f"Appkern in Oberfläche ({oberflaeche[:7]}) und Backend ({(backend or 'nicht festgelegt')[:7]}) "
                      "verschieden: tools/appkern.sh ausführen")
    print(f"Appkern {oberflaeche[:7]} in Oberfläche und Backend")
    rahmen_nachweis(wurzel)


# Befundfreie Rahmenläufe der Ansichtsprüfung (oberflaeche/werkzeuge/ansicht.mjs --rahmen), je Git-Baum von frontend/
RAHMEN_STEMPEL = Path.home() / "Library" / "Caches" / "Appkern" / "rahmen"


def rahmen_nachweis(wurzel: Path, stempel: Path = RAHMEN_STEMPEL) -> None:
    """Telefonrahmen und Tippen ohne Zoom (HELF-13, HELF-69) für genau diesen Stand von frontend/ geprüft: sonst weicht
    eine App wieder unbemerkt von stil/rahmen.css ab. Apps ohne Telefonansicht tragen "rahmen": false in ansicht.json."""
    einstellung = wurzel / "frontend" / "ansicht.json"
    if einstellung.exists() and json.loads(einstellung.read_text()).get("rahmen") is False:
        print("Rahmen: ohne Telefonansicht (ansicht.json)")
        return
    baum = _lauf(["git", "rev-parse", "HEAD:frontend"], ort=wurzel)
    if not (stempel / f"{baum}.json").exists():
        raise Abbruch(f"Rahmen am Telefon für diesen Stand nicht geprüft (frontend {baum[:7]}): Probebetrieb starten und "
                      "tools/ansicht.sh <adresse> --rahmen ausführen (Befunde beheben, nur ein befundfreier Lauf zählt)")
    print(f"Rahmen am Telefon geprüft für frontend {baum[:7]}")


PROTOKOLLE = Path.home() / "Library" / "Logs" / "Ausrollen"
FEHLERZEILEN = 40


def testprotokoll(app: str, ausgabe: str) -> Path:
    """Die ganze Ausgabe eines roten Testlaufs aufheben: ein wackelnder Test lässt sich sonst nie aufklären."""
    PROTOKOLLE.mkdir(parents=True, exist_ok=True)
    pfad = PROTOKOLLE / f"{app}-tests-{time.strftime('%Y%m%d-%H%M%S')}.log"
    pfad.write_text(ausgabe)
    return pfad


def fehlerzeilen(ausgabe: str) -> str:
    """Kopf und Grund jedes Fehlschlags (Zeilen mit ___ und E) samt der Zusammenfassung, höchstens FEHLERZEILEN."""
    zeilen = [z for z in ausgabe.splitlines() if z.startswith(("____", "E ", "FAILED", "ERROR"))]
    return "\n".join(zeilen[:FEHLERZEILEN] + ([f"... ({len(zeilen) - FEHLERZEILEN} weitere)"] if len(zeilen) > FEHLERZEILEN else []))


def pi_pruefen(z: Ziel) -> None:
    _schritt("Pi prüfen")
    print(_ssh(z, """set -e
  docker compose version >/dev/null || { echo "Docker Compose fehlt"; exit 1; }
  echo "Docker: $(docker --version)\""""))
    if z.ton:
        # die Leitstelle trägt ein Zertifikat der Hausstelle: mit deren Wurzel prüfen, die die App auf dem Pi schon hat
        # (ab dem ersten Ausrollen); ohne sie scheiterte curl am Zertifikat und die Leitstelle galt als nicht lesbar
        wurzel = shlex.quote(f"{z.wurzel}/zertifikate/rootCA.pem")
        adresse = shlex.quote(f"{str(z.leitstelle).rstrip('/')}/v1/models")
        print(tondienst(_ssh(z, f"if [ -f {wurzel} ]; then curl -sf -m 15 --cacert {wurzel} {adresse}; "
                                f"else curl -sf -m 15 {adresse}; fi || true")))


def tondienst(modelle_json: str) -> str:
    """Meldung zur Tonarbeit aus der Modellliste der Leitstelle (ohne Schlüssel aus dem Heimnetz lesbar)."""
    try:
        daten = json.loads(modelle_json).get("data") or []
    except (ValueError, AttributeError):
        return "WARNUNG: Leitstelle nicht lesbar; ohne Tondienst scheitert jede Tonarbeit der App"
    namen = [m["id"] for m in daten if "ton" in ((m.get("x-leitstelle") or {}).get("faehigkeiten") or [])]
    if not namen:
        return "WARNUNG: die Leitstelle meldet keinen Tondienst (Fähigkeit ton); Tonarbeit scheitert, bis er da ist"
    return f"Tondienst: {', '.join(namen)}"


def zertifikat(z: Ziel) -> None:
    _schritt("Zertifikat")
    pem = f"{z.wurzel}/zertifikate/{z.kennung}.pem"
    gueltig = subprocess.run(["ssh", "-o", "BatchMode=yes", z.rechner,
                              f"test -f {shlex.quote(pem)} && openssl x509 -in {shlex.quote(pem)} -noout -checkend {SCHWELLE_S}"],
                             capture_output=True)
    if gueltig.returncode == 0:
        print("vorhanden, noch mindestens 60 Tage gültig")
        return
    if not shutil.which("mkcert"):
        raise Abbruch("mkcert fehlt auf diesem Mac")
    hausstelle = _hausstelle()
    with tempfile.TemporaryDirectory() as arbeit:
        a = Path(arbeit)
        _lauf(["mkcert", "-cert-file", f"{z.kennung}.pem", "-key-file", f"{z.kennung}-schluessel.pem", *z.namen], ort=a)
        shutil.copy(hausstelle, a / "rootCA.pem")
        ordner = f"{z.wurzel}/zertifikate"
        _ssh(z, f"mkdir -p {shlex.quote(ordner)}")
        _lauf(["scp", "-q", str(a / f"{z.kennung}.pem"), str(a / f"{z.kennung}-schluessel.pem"), str(a / "rootCA.pem"),
               f"{z.rechner}:{ordner}/"])
        _ssh(z, f"chmod 644 {shlex.quote(ordner)}/{z.kennung}.pem {shlex.quote(ordner)}/rootCA.pem && "
                f"chmod 640 {shlex.quote(ordner)}/{z.kennung}-schluessel.pem")
        bis = _lauf(["openssl", "x509", "-in", str(a / f"{z.kennung}.pem"), "-noout", "-enddate"]).split("=", 1)[1]
        print(f"ausgestellt, gültig bis {bis}")


def stand_holen(z: Ziel) -> None:
    _schritt("Stand holen")
    w, k = shlex.quote(z.wurzel), z.kennung
    print(_ssh(z, f"""set -e
  mkdir -p {w}
  cd {w}
  if [ ! -d .git ]; then git clone -q {shlex.quote(z.repo)} /tmp/{k}-klon && cp -a /tmp/{k}-klon/. . && rm -rf /tmp/{k}-klon; fi
  git pull --ff-only -q
  echo "Stand: $(git log --oneline -1)\""""))


def sichern(z: Ziel) -> None:
    """Vor dem Neustart nach der Regel der Sicherung (`appkern.sicherung`): eine neue nur, wenn die jüngste älter ist
    als die Einstellung "Sicherung vor dem Ausrollen" der App (Vorgabe 24 Stunden) und sich die Datenbank seitdem
    geändert hat; danach bleiben höchstens "Aufbewahrte Sicherungen" (Vorgabe 3). Läuft im eben gebauten Abbild der
    App mit ihrer Umgebung, so gelten dieselben Werte wie in der App; Datenordner und Ordner der Sicherungen sind dafür
    eigens eingebunden, die laufende App bleibt unberührt."""
    _schritt("Datenbank sichern")
    print(_ssh(z, sicherungs_skript(z)))


def sicherungs_skript(z: Ziel) -> str:
    """Das Skript auf dem Pi: Ordner als Nutzer des Pi anlegen (sonst legte Docker sie für root an), dann der Aufruf."""
    daten, datei = Path(z.datenbank).parent, Path(z.datenbank).name
    q = shlex.quote
    return f"""set -e
  cd {q(z.wurzel)}
  mkdir -p {q(str(daten))} {SICHERUNGEN}
  docker compose -f {q(z.compose)} run --rm --no-deps -T \\
    -v {q(f"{z.wurzel}/{daten}")}:{IM_ABBILD}/daten -v {q(f"{z.wurzel}/{SICHERUNGEN}")}:{IM_ABBILD}/{SICHERUNGEN} \\
    {q(z.kennung)} python -m appkern.sicherung vor-ausrollen --kennung {q(z.kennung)} \\
    --datenbank {q(f"{IM_ABBILD}/daten/{datei}")} --ordner {IM_ABBILD}/{SICHERUNGEN}"""


RUHE_HOECHSTENS_S = 4 * 3600     # so lange wartet das Ausrollen höchstens auf laufende Aufträge
# Auf dem Pi: jede Sekunde die Zahl laufender Aufträge der App; antwortet sie nicht, gibt es nichts zu verlieren
RUHE_SKRIPT = """zaehlen() { curl -sf -m 10 --cacert %(ca)s %(adresse)s | python3 -c 'import sys, json; print(int(json.load(sys.stdin).get("auftraege_laufend") or 0))' 2>/dev/null || echo 0; }
n=$(zaehlen)
if [ "$n" = 0 ]; then echo "Keine laufenden Aufträge"; exit 0; fi
echo "$n Aufträge laufen, warte auf eine Lücke ..."
ende=$(( $(date +%%s) + %(hoechstens)d ))
while [ "$(zaehlen)" != 0 ]; do
  if [ "$(date +%%s)" -gt "$ende" ]; then echo "noch nicht ruhig"; exit 3; fi
  sleep 1
done
echo "Ruhig"
"""


def ruhe_abwarten(z: Ziel, sofort: bool) -> None:
    """Nie laufende Aufträge abschießen (Lehre 29): warten, bis die App auf dem Pi keinen mehr hat, und zwar nach dem
    Bauen, unmittelbar vor dem Neustart (sonst beginnt während des Bauens ein neuer). Geprüft wird auf dem Pi selbst
    jede Sekunde: Aufträge, die dicht aufeinander folgen (etwa KI-Transkripte), lassen nur kurze Lücken. Die Zahl steht
    öffentlich in /api/v1/app."""
    if sofort:
        return
    _schritt("Laufende Aufträge abwarten")
    skript = RUHE_SKRIPT % {"ca": shlex.quote(f"{z.wurzel}/zertifikate/rootCA.pem"),
                            "adresse": shlex.quote(f"{z.adresse}/api/v1/app"), "hoechstens": RUHE_HOECHSTENS_S}
    try:
        print(_ssh(z, skript))
    except Abbruch as f:
        raise Abbruch(f"Nach {RUHE_HOECHSTENS_S // 3600} Stunden laufen noch Aufträge; mit --sofort trotzdem ausrollen") from f


VORHER = Path("deploy") / ".auslaufen-vorher.json"
NACHLAUF_S = 180                 # so lange darf die Arbeit nach dem Fortsetzen brauchen, bis sie wieder läuft


def _im_container(z: Ziel, befehl: str, eingabe: str | None = None) -> subprocess.CompletedProcess:
    """Ein Befehl im Container der App; Rückgabe und Ausgabe kommen zurück, ohne abzubrechen."""
    c = shlex.quote(z.compose)
    skript = f"cd {shlex.quote(z.wurzel)} && docker compose -f {c} exec -T {shlex.quote(z.kennung)} sh -c {shlex.quote(befehl)}"
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", z.rechner, skript], input=eingabe,
                          capture_output=True, text=True)


def fortsetzen(z: Ziel, wurzel: Path) -> None:
    """Den Zustand von vor dem Auslaufen herstellen und prüfen, dass die Arbeit wieder läuft."""
    a = z.auslaufen
    datei = wurzel / VORHER
    if a is None or not datei.exists():
        return
    _schritt("Fortsetzen wie vorher")
    erg = _im_container(z, a.fortsetzen, datei.read_text())
    print((erg.stdout + erg.stderr).strip())
    if erg.returncode != 0:
        raise Abbruch(f"Fortsetzen ging nicht; der Zustand von vorher liegt in {VORHER}, der nächste Lauf mit --auslaufen stellt ihn her")
    datei.unlink()
    if a.laeuft:
        ende = time.monotonic() + NACHLAUF_S
        while True:
            erg = _im_container(z, a.laeuft)
            if erg.returncode == 0 or time.monotonic() > ende:
                break
            time.sleep(10)
        print((erg.stdout + erg.stderr).strip())
        if erg.returncode != 0:
            print(f"Warnung: nach {NACHLAUF_S} s arbeitet die App noch nicht wieder (siehe oben); bitte nachsehen")


def auslaufen(z: Ziel, wurzel: Path) -> None:
    """Anhalten und den laufenden Schritt auslaufen lassen; der Zustand davor bleibt in deploy/.auslaufen-vorher.json."""
    a = z.auslaufen
    if a is None:
        raise Abbruch("--auslaufen braucht [auslaufen] in deploy/ausrollen.toml (anhalten, ruhig, fortsetzen)")
    _schritt("Anhalten und auslaufen lassen")
    datei = wurzel / VORHER
    # Angehalten wird immer: liegt der Zustand von vorher noch aus einem abgebrochenen Lauf da, kann die App inzwischen
    # wieder laufen (etwa von Hand fortgesetzt), und ohne Anhalten käme die Ruhe nie (HELF-542). Der ältere Zustand
    # bleibt dann die Wahrheit von vorher, das Anhalten selbst ändert nichts an einer schon angehaltenen App.
    erg = _im_container(z, a.anhalten)
    if erg.returncode != 0:
        raise Abbruch(f"Anhalten ging nicht: {(erg.stdout + erg.stderr).strip()}")
    if not datei.exists():
        datei.write_text(erg.stdout.strip().splitlines()[-1] if erg.stdout.strip() else "{}")
    print(f"Zustand vorher: {datei.read_text().strip()}")
    ende = time.monotonic() + a.hoechstens_s
    zuletzt = ""
    while True:
        erg = _im_container(z, a.ruhig)
        grund = (erg.stdout + erg.stderr).strip()
        if erg.returncode == 0:
            print(grund or "nichts mehr in Arbeit")
            return
        if grund != zuletzt:
            print(f"läuft aus: {grund}", flush=True)
            zuletzt = grund
        if time.monotonic() > ende:
            fortsetzen(z, wurzel)
            raise Abbruch(f"Nach {a.hoechstens_s // 60} Minuten ist noch etwas in Arbeit ({grund}); nichts ausgerollt, "
                          "der Zustand von vorher ist wieder hergestellt")
        time.sleep(5)


def zugaenge_besorgen(z: Ziel, erneuern: bool = False, client: httpx.Client | None = None) -> None:
    """Die Zugänge der App (HELF-77, docs/ZUGAENGE.md), als feste Einstellungen in ihrer .env (<KENNUNG>_FEST_...,
    Rechte 600); ein Schlüssel geht nur über die Eingabe von ssh dorthin und erscheint nie in einer Ausgabe.
    Leitstelle: fehlt die App, wird sie mit den erklärten Fähigkeiten angelegt; gibt es sie, kommen fehlende Fähigkeiten
    dazu (nie weniger) und ihr Schlüssel wird übernommen, erneuert nur auf Wunsch.
    Kellerwolke: ihr Werkzeug app_zugang auf ihrem Rechner legt den App-Zugang an oder gibt ihm einen neuen Schlüssel
    (vorhandene gibt die Kellerwolke nicht noch einmal heraus); das geschieht, solange die .env noch keinen hat, sonst
    nur auf Wunsch."""
    if z.zugaenge is None:
        return
    _schritt("Zugänge")
    # Ohne env_file kämen die festen Werte nicht im Container an, und ein erneuerter Schlüssel ließe die App ohne Zugang
    if _ssh(z, f"cd {shlex.quote(z.wurzel)} && grep -c 'env_file' {shlex.quote(z.compose)} || true") in ("", "0"):
        raise Abbruch(f"{z.compose} lädt die .env nicht (env_file fehlt); die Zugänge kämen nicht in der App an")
    if z.zugaenge.leitstelle:
        _leitstelle_zugang(z, erneuern, client)
    if z.zugaenge.kellerwolke:
        _kellerwolke_zugang(z, erneuern)


def _fest(z: Ziel, feld: str) -> str:
    return f"{umgebung_vorsilbe(z.kennung)}_FEST_{feld}"


def _in_umgebung(z: Ziel, schluessel: str) -> bool:
    """Ob die .env der App einen Wert für `schluessel` hat (nur gezählt, nie gelesen)."""
    return _ssh(z, f"cd {shlex.quote(z.wurzel)} 2>/dev/null && grep -c '^{schluessel}=' .env || true") not in ("", "0")


def _hausstelle() -> Path:
    """Das Stammzertifikat der Hausstelle (mkcert) auf diesem Mac: damit sind alle Zertifikate im Haus ausgestellt."""
    if not shutil.which("mkcert"):
        raise Abbruch("mkcert fehlt auf diesem Mac")
    hausstelle = Path(_lauf(["mkcert", "-CAROOT"])) / "rootCA.pem"
    if not hausstelle.is_file():
        raise Abbruch(f"Die Hausstelle fehlt: {hausstelle}")
    return hausstelle


def _hausclient(adresse: str) -> httpx.Client:
    """Ein Client für einen Dienst im Haus: über HTTPS prüft er gegen die Hausstelle (die Dienste tragen ihre
    Zertifikate, HELF-167), nie ohne Prüfung."""
    if adresse.startswith("https://"):
        return httpx.Client(base_url=adresse, timeout=30, verify=ssl.create_default_context(cafile=str(_hausstelle())))
    return httpx.Client(base_url=adresse, timeout=30)


def _leitstelle_zugang(z: Ziel, erneuern: bool, client: httpx.Client | None) -> None:
    assert z.zugaenge is not None
    schon = _in_umgebung(z, _fest(z, "LEITSTELLE_SCHLUESSEL"))
    eigen = client is None
    c = client or _hausclient(z.leitstelle or "")
    try:
        def json_von(antwort: httpx.Response) -> dict:
            if antwort.status_code >= 400:
                raise Abbruch(f"Leitstelle {antwort.request.method} {antwort.request.url.path}: {antwort.status_code} {antwort.text[:200]}")
            return antwort.json()

        erklaert = set(z.zugaenge.leitstelle)
        anwendungen = json_von(c.get("/api/lage")).get("anwendungen", [])
        a = next((x for x in anwendungen if x["name"].lower() == z.zugaenge.name.lower()), None)
        if a is None:
            neu = json_von(c.post("/api/anwendungen", json={"name": z.zugaenge.name, "faehigkeiten": sorted(erklaert),
                                                            **({"bildarchiv": True} if z.zugaenge.bildarchiv else {})}))
            schluessel, was = neu["schluessel"], f"in der Leitstelle angelegt ({', '.join(sorted(erklaert))})" + (
                ", als Bildarchiv" if z.zugaenge.bildarchiv else "")
        else:
            fehlen = erklaert - set(a["faehigkeiten"])
            archiv_neu = z.zugaenge.bildarchiv and not a.get("bildarchiv")
            if fehlen or archiv_neu:
                # nur, was das Lagebild der Anwendung nennt: Felder, die eine neuere Leitstelle nicht mehr führt (etwa die
                # früheren Ausweichketten), fehlen dort und gehen nicht mit (HELF-542)
                daten = {k: a[k] for k in ("name", "prioritaet", "zonen", "extern_erlaubt", "gleichzeitig", "ketten", "docker_projekte")
                         if k in a}
                json_von(c.put(f"/api/anwendungen/{a['kennung']}", json={**daten, "faehigkeiten": sorted(set(a["faehigkeiten"]) | erklaert),
                                                                        **({"bildarchiv": True} if archiv_neu else {})}))
            pfad = f"/api/anwendungen/{a['kennung']}/schluessel" + ("/neu" if erneuern else "")
            schluessel = json_von(c.post(pfad))["schluessel"] if erneuern or not schon else None
            was = ("Schlüssel erneuert" if erneuern else "Schlüssel übernommen" if schluessel else "vorhanden, Schlüssel bleibt") + (
                f"; Fähigkeiten dazu: {', '.join(sorted(fehlen))}" if fehlen else "") + ("; jetzt Bildarchiv" if archiv_neu else "")
    finally:
        if eigen:
            c.close()
    if schluessel:
        _umgebung_setzen(z, {_fest(z, "LEITSTELLE_SCHLUESSEL"): schluessel, _fest(z, "LEITSTELLE_ADRESSE"): z.leitstelle or ""})
    print(f"Leitstelle: {z.zugaenge.name} {was}", flush=True)


def _kellerwolke_zugang(z: Ziel, erneuern: bool) -> None:
    """Schlüssel und Adresse der Kellerwolke als feste Einstellungen: die Adresse, die die App gerade nutzt (sonst die aus
    der privaten Wahrheit); mit beiden braucht auch eine frische App keine Einrichtung von Hand."""
    assert z.zugaenge is not None and z.zugaenge.kellerwolke
    feld, feld_adresse = _fest(z, "KELLERWOLKE_SCHLUESSEL"), _fest(z, "KELLERWOLKE_ADRESSE")
    info = _app_info(z)
    if not _in_umgebung(z, feld_adresse):
        adresse = info.get("kellerwolke") or haus_ziel("kellerwolke")[2]
        _umgebung_setzen(z, {feld_adresse: adresse})
        print(f"Kellerwolke: Adresse fest ({adresse})", flush=True)
    if not erneuern and _in_umgebung(z, feld):
        print(f"Kellerwolke: {z.zugaenge.name} vorhanden, Schlüssel bleibt", flush=True)
        return
    rechner, wurzel, _ = haus_ziel("kellerwolke")
    eingerichtet = bool(info.get("besitzer"))
    schluessel, meldung = app_zugang(rechner, wurzel, z.zugaenge.kellerwolke, z.zugaenge.name)
    if eingerichtet and " angelegt" in meldung:
        # Die App hat schon einen Zugang, aber nicht unter diesem Namen oder Konto: der neue zeigte auf einen leeren Zweig.
        # Die laufende App behält ihren Schlüssel; den neuen, leeren Zugang in der Kellerwolke wieder löschen.
        raise Abbruch(f"Kellerwolke: {meldung}, obwohl die App schon eingerichtet ist; Name oder Konto in [zugaenge] "
                      "prüfen und den neuen Zugang in der Kellerwolke löschen (Einstellungen, Zugänge)")
    _umgebung_setzen(z, {feld: schluessel})
    print(f"Kellerwolke: {meldung}", flush=True)


def _app_info(z: Ziel) -> dict:
    """Was die laufende App über sich sagt (/api/v1/app: besitzer, Adresse der Kellerwolke); leer, wenn sie noch nicht
    läuft oder nicht erreichbar ist."""
    try:
        return json.loads(_curl(z, "--max-time", "10", f"{z.adresse}/api/v1/app") or "{}")
    except (Abbruch, ValueError):
        return {}


def haus_ziel(name: str) -> tuple[str, str, str]:
    """Rechner, Ordner und Adresse eines Dienstes des Hauses aus der privaten Wahrheit (handbuch ziel <name>)."""
    erg = subprocess.run(["handbuch", "ziel", name, "--toml"], capture_output=True, text=True)
    if erg.returncode != 0:
        raise Abbruch(f"{name}: kein Ziel in der privaten Wahrheit (handbuch ziel {name})")
    ziel = tomllib.loads(erg.stdout)
    if not ziel.get("rechner") or not ziel.get("wurzel") or not ziel.get("adresse"):
        raise Abbruch(f"{name}: in der privaten Wahrheit fehlen rechner, wurzel oder adresse")
    return ziel["rechner"], ziel["wurzel"], ziel["adresse"]


def app_zugang(rechner: str, wurzel: str, konto: str, app: str) -> tuple[str, str]:
    """Der App-Zugang in der Kellerwolke über ihr Werkzeug (tools/app_zugang.py auf ihrem Rechner): legt ihn an oder gibt
    ihm einen neuen Schlüssel. Der Schlüssel kommt nur über die Ausgabe von ssh zurück (eine Datei mit 600, gleich
    wieder gelöscht); zurück kommen Schlüssel und Meldung des Werkzeugs (ohne Schlüssel)."""
    skript = (f"cd {shlex.quote(wurzel)} && d=$(mktemp) && trap 'rm -f \"$d\"' EXIT && "
              f"backend/.venv/bin/python tools/app_zugang.py --konto {shlex.quote(konto)} --app {shlex.quote(app)} "
              f"--datei \"$d\" --erneuern >&2 && cat \"$d\"")
    erg = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", rechner, skript], capture_output=True, text=True)
    meldung = erg.stderr.strip().splitlines()[-1] if erg.stderr.strip() else ""
    schluessel = erg.stdout.strip()
    if erg.returncode != 0 or not schluessel:
        raise Abbruch(f"Kellerwolke: Zugang {app} nicht besorgt: {meldung[:200]}")
    return schluessel, meldung


def _umgebung_setzen(z: Ziel, werte: Mapping[str, str]) -> None:
    """Zeilen der .env auf dem Rechner setzen (übrige bleiben); die Werte gehen nur über die Eingabe von ssh."""
    skript = ("import json, os, sys\n"
              "neu = json.load(sys.stdin)\n"
              "os.umask(0o077)\n"
              "alt = [z for z in (open('.env').read().splitlines() if os.path.exists('.env') else []) if z.split('=', 1)[0] not in neu]\n"
              "open('.env', 'w').write(''.join(z + chr(10) for z in alt + [k + '=' + w for k, w in neu.items()]))\n"
              "os.chmod('.env', 0o600)\n")
    befehl = f"mkdir -p {shlex.quote(z.wurzel)} && cd {shlex.quote(z.wurzel)} && python3 -c {shlex.quote(skript)}"
    erg = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", z.rechner, befehl],
                         input=json.dumps(dict(werte)), capture_output=True, text=True)
    if erg.returncode != 0:
        raise Abbruch(f".env auf {z.rechner} nicht geschrieben: {(erg.stderr or erg.stdout).strip()[:200]}")


def bauen(z: Ziel) -> None:
    """Das neue Abbild entsteht, während der alte Stand weiterläuft."""
    _schritt("Bauen")
    _ssh(z, f"cd {shlex.quote(z.wurzel)} && docker compose -f {shlex.quote(z.compose)} build --quiet")


def starten(z: Ziel) -> None:
    """Startet mit dem Ort des Einrichtungscodes in der Umgebung (die Compose-Datei nennt ihn nicht, er gehört dem Haus)."""
    _schritt("Starten")
    c = shlex.quote(z.compose)
    ort = shlex.quote(z.einrichtungscode_ort)
    _ssh(z, f"cd {shlex.quote(z.wurzel)} && EINRICHTUNGSCODE_ORT={ort} docker compose -f {c} up -d --remove-orphans && "
            f"docker compose -f {c} restart vorne")


def _curl(z: Ziel, *args: str) -> str:
    hausstelle = Path(_lauf(["mkcert", "-CAROOT"])) / "rootCA.pem"
    return _lauf(["curl", "-s", "--cacert", str(hausstelle), *args])


def _deckend(daten: bytes) -> bool:
    """Ohne durchsichtige Stellen; gerechnet mit dem Python des Systems (Pillow gehört nicht ins Abbild der App)."""
    pruefung = ("import io, sys\nfrom PIL import Image\nb = Image.open(io.BytesIO(sys.stdin.buffer.read())).convert('RGBA')\n"
                "sys.exit(0 if b.getchannel('A').getextrema()[0] == 255 else 1)")
    return subprocess.run(["python3", "-c", pruefung], input=daten, capture_output=True).returncode == 0


def pruefen(z: Ziel, wurzel: Path) -> None:
    _schritt("Prüfen")
    w = shlex.quote(z.wurzel)
    _ssh(z, f"cd {w} && for i in $(seq 1 30); do curl -sf --cacert zertifikate/rootCA.pem {shlex.quote(z.adresse)}/api/v1/app "
            ">/dev/null && exit 0; sleep 2; done; echo 'Die App antwortet nicht'; exit 1")
    info = json.loads(_ssh(z, f"curl -sf --cacert {w}/zertifikate/rootCA.pem {shlex.quote(z.adresse)}/api/v1/app"))
    fassung = json.loads((wurzel / "version.json").read_text())["version"]
    print(f"Server {info['fassung']}, Oberfläche {info.get('oberflaeche')}, version.json {fassung}, Appkern {info['appkern']}")
    if not info["fassung"] == fassung == info.get("oberflaeche"):
        raise Abbruch("Fassungen passen nicht zusammen")
    if _curl(z, "-o", "/dev/null", "-w", "%{http_version}", "--http2", f"{z.adresse}/") != "2":
        raise Abbruch(f"Die Seite kommt nicht über HTTP/2: Vorschaltdienst prüfen (docker compose -f {z.compose} logs vorne)")
    for pfad, typ in SYMBOLE.items():
        antwort = _curl(z, "-o", "/dev/null", "-w", "%{http_code} %{content_type}", f"{z.adresse}/{pfad}")
        if not antwort.startswith(f"200 {typ}"):
            raise Abbruch(f"Symbol {pfad}: {antwort} (erwartet 200 {typ})")
    hausstelle = Path(_lauf(["mkcert", "-CAROOT"])) / "rootCA.pem"
    if z.symbole == "deckend":
        for pfad in DECKEND:
            daten = subprocess.run(["curl", "-s", "--cacert", str(hausstelle), f"{z.adresse}/{pfad}"], capture_output=True).stdout
            if not _deckend(daten):
                raise Abbruch(f"Symbol {pfad} hat durchsichtige Stellen (iOS zeigt dann keins): python3 tools/symbole.py")
    print(f"HTTP/2 über den Vorschaltdienst, Symbole {z.symbole}, Manifest in Ordnung")


#: Zugang zum Softwareregal für die Meldung gebauter Stände (GSP-7): adresse und schluessel (Meldeschlüssel, darf nur melden)
MELDER = Path(os.environ.get("SOFTWAREREGAL_MELDER", Path.home() / ".config" / "softwareregal" / "melder.toml"))


def bau_melden(z: Ziel, wurzel: Path, melder: Path = MELDER, client: httpx.Client | None = None) -> None:
    """Meldet den ausgerollten Stand ans Softwareregal: App, Fassung, Commit, Image und Rechner. Ohne melder.toml
    geschieht nichts; ein Fehler ist nur eine Warnung (ausgerollt ist ja schon)."""
    if not melder.is_file():
        return
    _schritt("Bau melden")
    try:
        zugang = tomllib.loads(melder.read_text(encoding="utf-8"))
        fassung = json.loads((wurzel / "version.json").read_text())["version"]
        commit = _lauf(["git", "rev-parse", "HEAD"], ort=wurzel).strip()
        c = shlex.quote(z.compose)
        image = _ssh(z, f"cd {shlex.quote(z.wurzel)} && docker inspect --format '{{{{.Image}}}}' "
                        f"$(docker compose -f {c} ps -q {shlex.quote(z.kennung)})").strip()
        meldung = {"app": z.kennung, "fassung": fassung, "commit": commit, "art": "image", "name": f"{z.kennung}:{fassung}",
                   "kennung": image, "rechner": z.rechner.split("@")[-1]}
        with (client or _hausclient(zugang["adresse"].rstrip("/"))) as http:
            r = http.post("/api/v1/bauten", json=meldung, headers={"X-Softwareregal-Melder": zugang["schluessel"]})
        if r.status_code != 201:
            print(f"Warnung: das Softwareregal nimmt den Bau nicht an ({r.status_code}: {r.text[:200]})")
        else:
            print(f"Bau {fassung} ({commit[:8]}) im Softwareregal verbucht")
    except (Abbruch, OSError, KeyError, ValueError, httpx.HTTPError) as f:
        print(f"Warnung: Bau nicht gemeldet: {f}")


def aufraeumen(z: Ziel) -> None:
    """Nach einem gelungenen Ausrollen auf dem Pi: verwaiste Abbilder entfernen (ohne Namen, etwa der vorige Stand jeder
    App, die dort baut; Abbilder in Benutzung nie) und den Baucache auf `baucache_gb` kürzen. Jedes Ausrollen baut auf
    dem Pi neu; ohne Aufräumen lief Docker dort voll. Scheitert es, ist das eine Warnung: ausgerollt ist trotzdem."""
    _schritt("Aufräumen")
    try:
        abbilder = _ssh(z, "docker image prune -f")
        baucache = _ssh(z, f"docker builder prune -f --max-used-space {z.baucache_gb}GB")
    except Abbruch as f:
        print(f"Warnung: Aufräumen ging nicht ({f}); beim nächsten Ausrollen wieder")
        return
    print(aufgeraeumt(abbilder, baucache, z.baucache_gb))


def aufgeraeumt(abbilder: str, baucache: str, grenze_gb: int) -> str:
    """Die Zeile für das Protokoll aus den Ausgaben von `docker image prune` und `docker builder prune`."""
    frei_abbilder = re.search(r"^Total reclaimed space:\s*(\S+)", abbilder, re.MULTILINE)
    frei_baucache = re.search(r"^Total:\s*(\S+)", baucache, re.MULTILINE)
    return (f"Aufgeräumt: verwaiste Abbilder {frei_abbilder.group(1) if frei_abbilder else '0B'}, "
            f"Baucache {frei_baucache.group(1) if frei_baucache else '0B'} freigegeben (Grenze {grenze_gb} GB)")


def umgebung_lesen(datei: Path) -> dict[str, str]:
    """Zeilen SCHLUESSEL=WERT (Ausgabe von `handbuch ziel <app> --env`); Leerzeilen und Kommentare zählen nicht."""
    werte: dict[str, str] = {}
    for zeile in datei.read_text(encoding="utf-8").splitlines():
        zeile = zeile.strip()
        if zeile and not zeile.startswith("#") and "=" in zeile:
            k, w = zeile.split("=", 1)
            if k.strip().replace("_", "").isalnum():
                werte[k.strip()] = w.strip()
    return werte


def umgebung_uebernehmen(z: Ziel, datei: Path | None) -> None:
    """Die Werte des Verbunds für die App (Adressen anderer Dienste unter ihrem Namen im Heimnetz, KINO-56) in die
    .env auf dem Gerät; andere Zeilen bleiben. Ohne Datei nichts."""
    if datei is None:
        return
    werte = umgebung_lesen(datei)
    _schritt("Umgebung aus dem Verbund")
    if not werte:
        print("keine Werte")
        return
    _umgebung_setzen(z, werte)
    print(", ".join(sorted(werte)))


def ausrollen(wurzel: Path, sofort: bool = False, datei: Path = ZIEL_DATEI, auslaufen_lassen: bool = False,
              ergaenzung: Path | None = None, zugaenge_erneuern: bool = False, umgebung: Path | None = None) -> int:
    try:
        z = laden(wurzel, datei, ergaenzung)
    except (OSError, ValueError) as f:
        print(f"\nAbbruch: Ziel nicht lesbar: {f}", file=sys.stderr)
        return 1
    try:
        stand_und_tests(z, wurzel)
        pi_pruefen(z)
        zertifikat(z)
        stand_holen(z)
        bauen(z)
        if auslaufen_lassen:
            auslaufen(z, wurzel)
        else:
            ruhe_abwarten(z, sofort)
        sichern(z)
        zugaenge_besorgen(z, zugaenge_erneuern)
        umgebung_uebernehmen(z, umgebung)
        starten(z)
        pruefen(z, wurzel)
        fortsetzen(z, wurzel)
        bau_melden(z, wurzel)
    except Abbruch as f:
        print(f"\nAbbruch: {f}", file=sys.stderr)
        return 1
    aufraeumen(z)
    print(f"\nAusgerollt: {z.adresse}")
    return 0
