"""SQLite persistence for production records and their audit history."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, timedelta
from pathlib import Path

SHIFTS = ("Day", "Night")
COLUMNS = ("date", "shift", "target", "produced", "rejects")
EXAMPLE = (
    (0, "Day", 850, 834, 18), (0, "Night", 800, 802, 20),
    (1, "Day", 850, 869, 13), (1, "Night", 800, 791, 21),
    (2, "Day", 850, 889, 16), (2, "Night", 800, 813, 14),
    (3, "Day", 850, 829, 19), (3, "Night", 800, 780, 24),
    (4, "Day", 850, 863, 15),
)
INSERT = """INSERT INTO shifts (dataset, date, shift, target, produced, rejects)
            VALUES (?, ?, ?, ?, ?, ?)"""


class Conflict(ValueError):
    """A duplicate or stale version of a record."""


@contextmanager
def connect(database):
    with closing(sqlite3.connect(database, timeout=5)) as connection, connection:
        yield connection


def monday(day):
    return day - timedelta(days=day.weekday())


def initialize(database, today):
    demo_week = monday(today) - timedelta(days=7)
    with connect(database) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS shifts (
                dataset TEXT NOT NULL CHECK (dataset IN ('demo', 'live')),
                date TEXT NOT NULL,
                shift TEXT NOT NULL CHECK (shift IN ('Day', 'Night')),
                target INTEGER NOT NULL CHECK (target > 0),
                produced INTEGER NOT NULL CHECK (produced >= 0),
                rejects INTEGER NOT NULL CHECK (rejects BETWEEN 0 AND produced),
                PRIMARY KEY (dataset, date, shift)
            )
        """)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(shifts)")}
        if "revision" not in columns:
            connection.execute("ALTER TABLE shifts ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS shift_audit (
                date TEXT NOT NULL,
                shift TEXT NOT NULL,
                revision INTEGER NOT NULL,
                actor TEXT NOT NULL,
                changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                previous TEXT,
                current TEXT NOT NULL,
                PRIMARY KEY (date, shift, revision)
            )
        """)
        connection.executemany(
            INSERT + " ON CONFLICT (dataset, date, shift) DO NOTHING",
            [("demo", (demo_week + timedelta(days=offset)).isoformat(),
              shift, target, produced, rejects)
             for offset, shift, target, produced, rejects in EXAMPLE],
        )
    return demo_week


def read_week(database, dataset, week):
    with connect(database) as connection:
        return connection.execute("""
            SELECT date, shift, target, produced, rejects
            FROM shifts
            WHERE dataset = ? AND date >= ? AND date < ?
            ORDER BY date, shift
        """, (dataset, week.isoformat(), (week + timedelta(days=7)).isoformat())).fetchall()


def shift_record(connection, day, shift):
    return connection.execute("""
        SELECT target, produced, rejects, revision
        FROM shifts WHERE dataset = 'live' AND date = ? AND shift = ?
    """, (day, shift)).fetchone()


def load_shift(database, day, shift):
    with connect(database) as connection:
        # Read the row and its audit history from the same snapshot.
        connection.execute("BEGIN")
        record = shift_record(connection, day, shift)
        audit = connection.execute("""
            SELECT revision, actor, changed_at, previous, current
            FROM shift_audit WHERE date = ? AND shift = ? ORDER BY revision DESC
        """, (day, shift)).fetchall()
    return record, audit


def parse_shift(fields, today):
    try:
        day = date.fromisoformat(fields.get("date", ""))
        counts = tuple(int(fields.get(key, "")) for key in COLUMNS[2:])
    except ValueError as error:
        raise ValueError("Enter a date and whole numbers for target, produced, and rejects.") from error
    shift = fields.get("shift")
    if day > today or day.year < 1901 or shift not in SHIFTS:
        raise ValueError("Choose a recognized shift and a production date up to today.")
    target, produced, rejects = counts
    if not (1 <= target <= 1_000_000 and 0 <= rejects <= produced <= 1_000_000):
        raise ValueError("Enter a positive target and rejects between zero and produced. Counts are capped at 1,000,000.")
    return day, shift, counts


def save_shift(database, fields, today, actor, revision=None):
    day, shift, counts = parse_shift(fields, today)
    key = (day.isoformat(), shift)
    with connect(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = shift_record(connection, *key)
        if revision is None:
            if previous:
                raise Conflict("That date and shift already exist. Open Edit to correct the existing entry.")
            connection.execute(INSERT, ("live", *key, *counts))
            version = 1
        else:
            if not previous or previous[3] != revision:
                raise Conflict("This record changed. Reload it before making another correction.")
            if previous[:3] == counts:
                return day
            version = revision + 1
            connection.execute("""
                UPDATE shifts SET target = ?, produced = ?, rejects = ?, revision = ?
                WHERE dataset = 'live' AND date = ? AND shift = ?
            """, (*counts, version, *key))
        connection.execute("""
            INSERT INTO shift_audit (date, shift, revision, actor, previous, current)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (*key, version, actor, json.dumps(previous[:3]) if previous else None,
              json.dumps(counts)))
    return day


def backup(database, destination):
    database, destination = Path(database), Path(destination)
    if not database.is_file():
        raise FileNotFoundError(database)
    with destination.open("xb"):
        pass
    with connect(database) as source, connect(destination) as target:
        source.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Backup failed its integrity check.")
