"""Wie eine Anmeldung der Kellerwolke im Verbund unterwegs ist: der Kopf mit der Sitzung oder dem Geräteschlüssel und das
Kennzeichen einer Abweisung (401). Eine Stelle für die Anmeldung der Apps, den Verbund und den Posten.

Nur eine Abweisung mit dem Kennzeichen heißt: diese Anmeldung gilt hier nicht (mehr). Ein 401 ohne Kennzeichen ist ein
Fehler, den ein Dienst weiterreicht, und beendet nie die eigene Anmeldung.
"""

from __future__ import annotations

KOPF = "X-Kellerwolke-Sitzung"
KENNZEICHEN = "Kellerwolke-Sitzung"
ABGEWIESEN = {"WWW-Authenticate": KENNZEICHEN}

__all__ = ["ABGEWIESEN", "KENNZEICHEN", "KOPF"]
