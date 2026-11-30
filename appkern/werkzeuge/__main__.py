"""Befehle für die Entwicklung, im Wurzelordner einer App (oder des Appkerns) aufzurufen:

    python -m appkern.werkzeuge vor-dem-commit       Fassung hochzählen (nur neue Kennung, wenn version.json schon
                                                     vorgemerkt ist), vormerken, vorgemerkte Dateien prüfen
    python -m appkern.werkzeuge pruefen [PFAD ...]   Zeichen, Stil und Marken prüfen (ohne Pfade: alle Dateien im Repo)
    python -m appkern.werkzeuge marken [PFAD ...]    nur die Marken der Gestaltung, mit Zahl je Regel und Datei
    python -m appkern.werkzeuge regeln [PFAD ...]    nur die harten Architekturregeln (architektur/regeln.toml), ohne
                                                     Pfade über das ganze Repo; Ausnahmen nur mit Freigabe am Ticket
    python -m appkern.werkzeuge nachricht DATEI      Commit-Nachricht prüfen (beginnt mit Ticket-Kennung "ABC-12: ")
    python -m appkern.werkzeuge gestaltung [--pruefen]   (nur im Appkern) Daten der Seite Gestaltung und Seite im
                                                     Handbuch aus Marken und Katalog neu schreiben oder prüfen
    python -m appkern.werkzeuge fassung [patch|minor|major|id]
    python -m appkern.werkzeuge appkern              Appkern in Oberfläche und Backend auf den neuesten Commit heben
    python -m appkern.werkzeuge ausrollen [--ziel DATEI] [--ergaenzung DATEI] [--umgebung DATEI] [--auslaufen] [--zugaenge-erneuern]  auf den Pi nach deploy/ausrollen.toml (oder DATEI)
"""

import argparse
import subprocess
import sys
from pathlib import Path

from . import gestaltung
from .befund import Befund
from .ausrollen import ZIEL_DATEI, Abbruch, ausrollen
from .fassung import hochzaehlen
from .marken import marken_pruefen, strenge, zusammenfassung
from .regeln import regeln_pruefen, regelwerk
from .stil import schalen_klassen, stil_pruefen
from .stand import anheben
from .zeichen import zeichen_pruefen


def _git(*args: str, wurzel: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=wurzel, check=True, capture_output=True, text=True).stdout


def _wurzel() -> Path:
    return Path(_git("rev-parse", "--show-toplevel").strip())


def _schale(wurzel: Path) -> set[str] | None:
    """Klassen der Schale aus dem eingebundenen Appkern; None im Appkern selbst (dort ist der Stil die Schale) und in
    einer App mit eigener Schale (sie lädt den Stil des Appkerns nicht, nutzt nur seine Bausteine; dann kann keine
    ihrer Regeln die Schale mit ändern)."""
    paket = wurzel / "frontend" / "node_modules" / "appkern-oberflaeche" / "oberflaeche"
    if (wurzel / "oberflaeche" / "stil" / "schale.css").is_file() or not paket.is_dir():
        return None
    if not _laedt_stil(wurzel / "frontend" / "src"):
        return None
    return schalen_klassen(paket / "stil", paket / "teile")


def _laedt_stil(quellen: Path) -> bool:
    """Lädt die Oberfläche der App den Stil oder die Schale des Appkerns?"""
    for datei in quellen.rglob("*"):
        if datei.suffix in (".ts", ".js", ".svelte", ".css", ".html") and datei.is_file():
            text = datei.read_text(encoding="utf-8", errors="replace")
            if "appkern-oberflaeche/stil.css" in text or "<Schale" in text:
                return True
    return False


def pruefen(wurzel: Path, dateien: list[Path]) -> int:
    """Zeichen und Stil halten den Commit immer auf; die Marken der Gestaltung nur, wenn gestaltung.toml sie scharf
    schaltet, sonst werden sie gemeldet (so wird eine App erst sauber und dann scharf geschaltet)."""
    befunde = zeichen_pruefen(dateien, wurzel) + stil_pruefen(dateien, wurzel, _schale(wurzel)) + regeln_pruefen(dateien, wurzel)
    marken = marken_pruefen(dateien, wurzel)
    scharf = strenge(wurzel) == "scharf"
    for b in befunde + (marken if scharf else []):
        print(b, file=sys.stderr)
    if marken and not scharf:
        print(f"Hinweis: {len(marken)} Befunde der Gestaltung gemeldet ({zusammenfassung(marken)}); "
              "python -m appkern.werkzeuge marken zeigt sie, scharf in gestaltung.toml, sobald keiner mehr da ist",
              file=sys.stderr)
    if gestaltung.ist_quelle(wurzel):
        for rel in gestaltung.veraltet(wurzel):
            befunde.append(Befund(datei=str(rel), zeile=1, regel="Gestaltung veraltet",
                                  text="aus Marken und Katalog neu schreiben: python -m appkern.werkzeuge gestaltung"))
            print(befunde[-1], file=sys.stderr)
    alle = befunde + (marken if scharf else [])
    if alle:
        print(f"Abbruch: {len(alle)} Befunde (Zeichen nur gerade, Stil ohne !important, einseitige Streifen und "
              "Regeln auf Klassen der Schale" + (", harte Architekturregeln aus architektur/regeln.toml, Ausnahme nur mit "
              "Freigabe des Nutzers am Ticket" if regelwerk(wurzel) else "") + (", nur Marken des Appkerns, Ausnahme mit Kommentar und Grund" if scharf else "")
              + ")", file=sys.stderr)
    return 1 if alle else 0


def marken_zeigen(wurzel: Path, dateien: list[Path]) -> int:
    marken = marken_pruefen(dateien, wurzel)
    je_datei: dict[str, int] = {}
    for b in marken:
        print(b)
        je_datei[b.datei] = je_datei.get(b.datei, 0) + 1
    for datei, zahl in sorted(je_datei.items(), key=lambda x: -x[1]):
        print(f"{zahl:5d}  {datei}")
    stufe = strenge(wurzel)
    print(f"{len(marken)} Befunde der Gestaltung ({zusammenfassung(marken) or 'keine'}); Strenge: {stufe}")
    return 1 if marken and stufe == "scharf" else 0


def regeln_zeigen(wurzel: Path, dateien: list[Path]) -> int:
    """Nur die harten Architekturregeln; Befunde halten auf."""
    if regelwerk(wurzel) is None:
        print("Hinweis: keine architektur/regeln.toml in dieser App", file=sys.stderr)
        return 0
    befunde = regeln_pruefen(dateien, wurzel)
    for b in befunde:
        print(b, file=sys.stderr)
    print(f"{len(befunde)} Befunde der Architekturregeln" if befunde else "Architekturregeln eingehalten",
          file=sys.stderr if befunde else sys.stdout)
    return 1 if befunde else 0


NACHRICHT = __import__("re").compile(r"^[A-Z]{2,6}-\d+(, [A-Z]{2,6}-\d+)*: \S")


def nachricht_pruefen(datei: Path) -> int:
    """Jede Commit-Nachricht beginnt mit der Ticket-Kennung (\"ATL-12: ...\"); Zusammenführungen ausgenommen."""
    erste = next((z for z in datei.read_text(encoding="utf-8").splitlines() if z.strip() and not z.startswith("#")), "")
    if erste.startswith(("Merge ", "Revert ")) or NACHRICHT.match(erste):
        return 0
    print(f"Abbruch: Commit-Nachricht beginnt nicht mit einer Ticket-Kennung (etwa \"ATL-12: ...\"): {erste[:80]}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    teiler = argparse.ArgumentParser(prog="python -m appkern.werkzeuge")
    befehle = teiler.add_subparsers(dest="befehl", required=True)
    befehle.add_parser("vor-dem-commit")
    p = befehle.add_parser("pruefen")
    p.add_argument("pfade", nargs="*", type=Path)
    rg = befehle.add_parser("regeln")
    rg.add_argument("pfade", nargs="*", type=Path)
    na = befehle.add_parser("nachricht")
    na.add_argument("datei", type=Path)
    m = befehle.add_parser("marken")
    m.add_argument("pfade", nargs="*", type=Path)
    f = befehle.add_parser("fassung")
    f.add_argument("art", nargs="?", default="patch", choices=["patch", "minor", "major", "id"])
    befehle.add_parser("appkern")
    g = befehle.add_parser("gestaltung")
    g.add_argument("--pruefen", action="store_true")
    aus = befehle.add_parser("ausrollen")
    aus.add_argument("--sofort", action="store_true", help="nicht auf laufende Aufträge warten (bricht sie ab)")
    aus.add_argument("--zugaenge-erneuern", action="store_true",
                     help="Schlüssel der Zugänge erneuern (der alte gilt sofort nicht mehr; etwa bei Verdacht)")
    aus.add_argument("--auslaufen", action="store_true",
                     help="anhalten, den laufenden Schritt auslaufen lassen, ausrollen, danach weiter wie vorher ([auslaufen] im Ziel)")
    aus.add_argument("--ziel", type=Path, default=ZIEL_DATEI, metavar="DATEI",
                     help="Angaben des Ziels, relativ zum Ordner der App (Vorgabe deploy/ausrollen.toml)")
    aus.add_argument("--ergaenzung", type=Path, metavar="DATEI",
                     help="private Angaben des Hauses (TOML: rechner, wurzel, adresse, namen, leitstelle); füllt, was das Ziel nicht nennt")
    aus.add_argument("--umgebung", type=Path, metavar="DATEI",
                     help="Werte des Verbunds für die .env auf dem Gerät (SCHLUESSEL=WERT, etwa aus handbuch ziel <app> --env)")
    a = teiler.parse_args(argv)
    wurzel = _wurzel()

    if a.befehl == "fassung":
        print(hochzaehlen(wurzel / "version.json", a.art))
        return 0
    if a.befehl == "ausrollen":
        return ausrollen(wurzel, a.sofort, a.ziel, a.auslaufen, a.ergaenzung, a.zugaenge_erneuern, a.umgebung)
    if a.befehl == "gestaltung":
        if not gestaltung.ist_quelle(wurzel):
            print("Abbruch: die Gestaltung entsteht nur im Appkern (Marken und Katalog fehlen hier)", file=sys.stderr)
            return 2
        if a.pruefen:
            veraltet = gestaltung.veraltet(wurzel)
            for rel in veraltet:
                print(f"veraltet: {rel}", file=sys.stderr)
            return 1 if veraltet else 0
        for rel in gestaltung.schreiben(wurzel):
            print(f"geschrieben: {rel}")
        return 0
    if a.befehl == "appkern":
        try:
            print(f"Appkern auf {anheben(wurzel)[:7]} (Oberfläche und Backend)")
        except Abbruch as f:
            print(f"Abbruch: {f}", file=sys.stderr)
            return 1
        return 0
    if a.befehl == "nachricht":
        return nachricht_pruefen(a.datei)
    if a.befehl in ("pruefen", "marken", "regeln"):
        if a.pfade:
            dateien = [q.resolve() for q in a.pfade for q in ([q] if q.is_file() else sorted(q.rglob("*")))]
        else:
            dateien = [wurzel / n for n in _git("ls-files", wurzel=wurzel).splitlines()]
        if a.befehl == "regeln":
            return regeln_zeigen(wurzel, dateien)
        return pruefen(wurzel, dateien) if a.befehl == "pruefen" else marken_zeigen(wurzel, dateien)
    # vor dem Commit
    vorgemerkt = _git("diff", "--cached", "--name-only", "--diff-filter=ACM", wurzel=wurzel).splitlines()
    hochzaehlen(wurzel / "version.json", "id" if "version.json" in vorgemerkt else "patch")
    _git("add", "version.json", wurzel=wurzel)
    if gestaltung.ist_quelle(wurzel):
        # die erzeugte Gestaltung (Seite in den Apps, Seite im Handbuch) zieht mit Marken und Katalog mit
        for rel in gestaltung.schreiben(wurzel):
            _git("add", str(rel), wurzel=wurzel)
            vorgemerkt.append(str(rel))
    return pruefen(wurzel, [wurzel / n for n in vorgemerkt])


if __name__ == "__main__":
    sys.exit(main())
