"""Persistent per-profile Luxcavation budget; Korean server reset is 06:00 KST.

A slot is durably reserved BEFORE pressing Start. A verified normal settlement
for a known stage or matching reward screen confirms the spent quota (not
necessarily every reward item). Uncertain reservations are not automatically retried that day:
there is no atomic transaction between a local database and the game server.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import uuid

KST = timezone(timedelta(hours=9))
KINDS = ("EXP", "thread")


def server_day(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Expected an aware timestamp")
    return (now.astimezone(KST) - timedelta(hours=6)).date().isoformat()


class DailyLuxLedger:
    def __init__(self, path, day=server_day):
        self.path = Path(path)
        self.day = day

    @contextmanager
    def _transaction(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                id TEXT PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL,
                confirmed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("CREATE INDEX IF NOT EXISTS daily_kind ON attempts(day, kind)")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _kind(kind):
        if kind not in KINDS:
            raise ValueError("Unknown Luxcavation kind")

    def progress(self, kind):
        self._kind(kind)
        with self._transaction() as db:
            used, confirmed = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(confirmed),0) FROM attempts WHERE day=? AND kind=?",
                (self.day(), kind),
            ).fetchone()
        return confirmed, used - confirmed

    def reserve(self, kind, target):
        self._kind(kind)
        if type(target) is not int or target < 0:
            raise ValueError("Invalid daily target")
        with self._transaction() as db:
            day = self.day()
            used = db.execute("SELECT COUNT(*) FROM attempts WHERE day=? AND kind=?", (day, kind)).fetchone()[0]
            if used >= target:
                return None
            token = uuid.uuid4().hex
            db.execute("INSERT INTO attempts(id,day,kind) VALUES(?,?,?)", (token, day, kind))
            return token

    def confirm(self, token, kind):
        self._kind(kind)
        with self._transaction() as db:
            row = db.execute("SELECT kind FROM attempts WHERE id=?", (token,)).fetchone()
            if row != (kind,):
                raise ValueError("Settlement does not match reserved battle")
            db.execute("UPDATE attempts SET confirmed=1 WHERE id=?", (token,))

    def reconcile_existing(self, kind):
        """Use a confirmed reward from an existing battle; don't double-count its pending slot."""
        self._kind(kind)
        with self._transaction() as db:
            day = self.day()
            pending = db.execute(
                "SELECT id FROM attempts WHERE day=? AND kind=? AND confirmed=0 ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (day, kind),
            ).fetchone()
            if pending:
                db.execute("UPDATE attempts SET confirmed=1 WHERE id=?", pending)
            else:
                db.execute("INSERT INTO attempts(id,day,kind,confirmed) VALUES(?,?,?,1)",
                           (uuid.uuid4().hex, day, kind))
