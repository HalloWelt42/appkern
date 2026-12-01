"""Protokoll einer App: was geschah, nachvollziehbar und durchsuchbar (Aufträge, Dateien, Änderungen).

Ein Eintrag hat Zeit, Ereignis (Punkt-Schreibweise, etwa `auftrag.fertig`, `datei.geloescht`), Stufe, Bezug (Art,
Kennung, Name) und Text. Eintragen wirft nie: ein Protokoll darf die eigentliche Arbeit nicht kippen. Geheimnisse
gehören nicht hinein; die App schreibt Namen von Einstellungen, nie ihre Werte.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from collections.abc import Sequence
from typing import Any

from appkern.datenbank import Datenbank

from .modelle import Eintrag, Seite, Stufe

logger = logging.getLogger("appkern.protokoll")

SCHEMA = [
    """
    CREATE TABLE protokoll (
        id         TEXT PRIMARY KEY,
        zeit       TEXT NOT NULL,
        ereignis   TEXT NOT NULL,
        stufe      TEXT NOT NULL CHECK (stufe IN ('info','warnung','fehler')),
        bezug_art  TEXT,
        bezug_id   TEXT,
        bezug_name TEXT,
        text       TEXT NOT NULL DEFAULT '',
        daten      TEXT
    );
    CREATE INDEX protokoll_zeit_idx ON protokoll (zeit);
    CREATE INDEX protokoll_bezug_idx ON protokoll (bezug_id);
    """,
    # quittiert (KINO-121): gesehen und erledigt; der Eintrag bleibt im Verlauf, zählt aber nicht mehr als offen
    "ALTER TABLE protokoll ADD COLUMN quittiert_am TEXT",
]


class Protokoll:
    def __init__(self, db: Datenbank, *, aufbewahren_tage: int = 90) -> None:
        self.db = db
        self.aufbewahren_tage = aufbewahren_tage

    async def starten(self) -> None:
        await self.db.einrichten("protokoll", SCHEMA)

    async def eintragen(self, ereignis: str, text: str = "", *, stufe: Stufe = "info", bezug_art: str | None = None,
                        bezug_id: str | None = None, bezug_name: str | None = None,
                        daten: dict[str, Any] | None = None) -> None:
        try:
            await self.db.ausfuehren(
                "INSERT INTO protokoll (id, zeit, ereignis, stufe, bezug_art, bezug_id, bezug_name, text, daten) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), datetime.now(timezone.utc).isoformat(), ereignis, stufe, bezug_art, bezug_id,
                 bezug_name, text, json.dumps(daten, ensure_ascii=False) if daten else None))
        except Exception:  # noqa: BLE001 - siehe oben: nie die Arbeit kippen
            logger.exception("Protokolleintrag %s ging nicht", ereignis)

    async def liste(self, *, ereignis: str | None = None, stufe: Stufe | None = None, bezug_id: str | None = None,
                    tag: str | None = None, ab: str | None = None, suche: str | None = None, grenze: int = 100,
                    versatz: int = 0, ereignisse: Sequence[str] = (), stufen: Sequence[Stufe] = (),
                    arten: Sequence[str] = (), ohne: Sequence[str] = (), bis: str | None = None) -> Seite:
        """Neueste zuerst, seitenweise. `ereignis` als Anfang (`auftrag.` trifft alle Auftragsereignisse), `tag` als
        JJJJ-MM-TT (UTC) für genau diesen Tag, `ab` für alles ab diesem Tag, `suche` in Name und Text.

        Für Sichten, die mehrere Ereignisse zu einem Bereich zusammenfassen: `ereignisse` (einer dieser Anfänge),
        `stufen` (eine dieser Stufen), `arten` (`daten.art` eines Auftrags ist eine davon), `ohne` (keiner dieser
        Anfänge) und `bis` (ISO-Zeitpunkt, nichts Neueres: die Liste bleibt beim Blättern stehen, auch wenn Neues
        dazukommt)."""
        bedingungen, werte = [], []
        if ereignisse:
            bedingungen.append("(" + " OR ".join(["ereignis LIKE ? ESCAPE '\\'"] * len(ereignisse)) + ")")
            werte += [_like(e) + "%" for e in ereignisse]
        for o in ohne:
            bedingungen.append("ereignis NOT LIKE ? ESCAPE '\\'")
            werte.append(_like(o) + "%")
        if stufen:
            bedingungen.append(f"stufe IN ({','.join('?' * len(stufen))})")
            werte += list(stufen)
        if arten:
            bedingungen.append(f"json_extract(daten, '$.art') IN ({','.join('?' * len(arten))})")
            werte += list(arten)
        if bis:
            bedingungen.append("zeit <= ?")
            werte.append(bis)
        if ab:
            bedingungen.append("substr(zeit, 1, 10) >= ?")
            werte.append(ab)
        if ereignis:
            bedingungen.append("ereignis LIKE ? ESCAPE '\\'")
            werte.append(_like(ereignis) + "%")
        if stufe:
            bedingungen.append("stufe=?")
            werte.append(stufe)
        if bezug_id:
            bedingungen.append("bezug_id=?")
            werte.append(bezug_id)
        if tag:
            bedingungen.append("substr(zeit, 1, 10)=?")
            werte.append(tag)
        if suche:
            bedingungen.append("(coalesce(bezug_name, '') LIKE ? ESCAPE '\\' OR text LIKE ? ESCAPE '\\')")
            werte += [f"%{_like(suche)}%"] * 2
        wo = f"WHERE {' AND '.join(bedingungen)}" if bedingungen else ""
        gesamt = (await self.db.zeile(f"SELECT count(*) AS n FROM protokoll {wo}", werte))["n"]
        zeilen = await self.db.zeilen(f"SELECT * FROM protokoll {wo} ORDER BY zeit DESC, id LIMIT ? OFFSET ?",
                                      [*werte, max(1, min(grenze, 500)), max(0, versatz)])
        return Seite(eintraege=[Eintrag(**{**z, "daten": json.loads(z["daten"]) if z["daten"] else None}) for z in zeilen],
                     gesamt=gesamt)

    async def quittieren(self, eintrag_id: str | None = None) -> int:
        """Einen Eintrag (oder ohne Kennung alle Warnungen und Fehler) als erledigt vermerken (KINO-121): er bleibt im
        Verlauf, blass, und zählt nicht mehr als offen. Liefert, wie viele es traf."""
        jetzt = datetime.now(timezone.utc).isoformat()
        if eintrag_id:
            return await self.db.ausfuehren("UPDATE protokoll SET quittiert_am=? WHERE id=? AND quittiert_am IS NULL", (jetzt, eintrag_id))
        return await self.db.ausfuehren("UPDATE protokoll SET quittiert_am=? WHERE stufe IN ('warnung','fehler') AND quittiert_am IS NULL",
                                        (jetzt,))

    async def offene(self) -> int:
        """Wie viele Warnungen und Fehler noch nicht quittiert sind."""
        zeile = await self.db.zeile("SELECT count(*) AS n FROM protokoll WHERE stufe IN ('warnung','fehler') AND quittiert_am IS NULL")
        return int(zeile["n"]) if zeile else 0

    async def aufraeumen(self) -> int:
        """Einträge älter als `aufbewahren_tage` löschen (tägliche Pflege)."""
        return await self.loeschen(aelter_als_tage=self.aufbewahren_tage)

    @staticmethod
    def _bedingung(stufen: Sequence[Stufe], aelter_als_tage: int | None) -> tuple[str, list[Any]]:
        teile, werte = ["1=1"], []
        if stufen:
            teile.append(f"stufe IN ({','.join('?' * len(stufen))})")
            werte += list(stufen)
        if aelter_als_tage is not None:
            teile.append("zeit < ?")
            werte.append((datetime.now(timezone.utc) - timedelta(days=aelter_als_tage)).isoformat())
        return " AND ".join(teile), werte

    async def zaehlen(self, *, stufen: Sequence[Stufe] = (), aelter_als_tage: int | None = None) -> int:
        """Vorschau zum Aufräumen (KINO-40): so viele Einträge träfe `loeschen`."""
        sql, werte = self._bedingung(stufen, aelter_als_tage)
        zeile = await self.db.zeile(f"SELECT count(*) AS n FROM protokoll WHERE {sql}", tuple(werte))
        return int(zeile["n"]) if zeile else 0

    async def loeschen(self, *, stufen: Sequence[Stufe] = (), aelter_als_tage: int | None = None) -> int:
        """Einträge löschen, wahlweise nur bestimmter Stufen und nur ältere; ohne Angabe alle."""
        sql, werte = self._bedingung(stufen, aelter_als_tage)
        return await self.db.ausfuehren(f"DELETE FROM protokoll WHERE {sql}", tuple(werte))


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
