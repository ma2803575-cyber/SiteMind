"""SQLite storage layer: schema, connections and query helpers."""

from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
VOICE_DIR = os.path.join(INSTANCE_DIR, "voice")
UPLOAD_DIR = os.path.join(INSTANCE_DIR, "uploads")
THUMB_DIR = os.path.join(INSTANCE_DIR, "thumbs")
DB_PATH = os.environ.get("SITEMIND_DB", os.path.join(INSTANCE_DIR, "sitemind.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    code        TEXT,
    location    TEXT,
    start_date  TEXT,
    end_date    TEXT,
    description TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS work_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,
    category      TEXT,
    weight        REAL NOT NULL DEFAULT 0,      -- share of total project value, %
    planned_start TEXT NOT NULL,
    planned_end   TEXT NOT NULL,
    actual_pct    REAL NOT NULL DEFAULT 0,      -- reported by the site engineer
    crew_planned  INTEGER NOT NULL DEFAULT 0,   -- expected workers on this item
    notes         TEXT,
    updated_at    TEXT
);

CREATE TABLE IF NOT EXISTS progress_updates (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    work_item_id INTEGER NOT NULL REFERENCES work_items(id) ON DELETE CASCADE,
    pct          REAL NOT NULL,
    note         TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS photos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    work_item_id  INTEGER REFERENCES work_items(id) ON DELETE SET NULL,
    filename      TEXT NOT NULL,
    thumb_filename TEXT,
    original_name TEXT,
    captured_at   TEXT NOT NULL,               -- when the photo was taken (from EXIF if present)
    uploaded_at   TEXT NOT NULL,
    location_label TEXT,
    gps_lat       REAL,
    gps_lon       REAL,
    width         INTEGER,
    height        INTEGER,
    n_detections  INTEGER DEFAULT 0,
    n_personnel   INTEGER DEFAULT 0,
    n_equipment   INTEGER DEFAULT 0,
    n_safety_gear INTEGER DEFAULT 0,
    n_safety_risk INTEGER DEFAULT 0,
    model_version TEXT,
    note          TEXT
);

CREATE TABLE IF NOT EXISTS detections (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id   INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    class_name TEXT NOT NULL,
    label      TEXT NOT NULL,
    category   TEXT NOT NULL,
    confidence REAL NOT NULL,
    x1 REAL, y1 REAL, x2 REAL, y2 REAL
);

CREATE TABLE IF NOT EXISTS alerts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    work_item_id INTEGER REFERENCES work_items(id) ON DELETE CASCADE,
    photo_id     INTEGER REFERENCES photos(id) ON DELETE CASCADE,
    detection_id INTEGER REFERENCES detections(id) ON DELETE SET NULL,
    kind         TEXT NOT NULL,
    severity     TEXT NOT NULL,                -- high | medium | low
    title        TEXT NOT NULL,
    message      TEXT,
    created_at   TEXT NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS risk_scores (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    work_item_id INTEGER NOT NULL REFERENCES work_items(id) ON DELETE CASCADE,
    computed_at  TEXT NOT NULL,
    probability  REAL NOT NULL,
    level        TEXT NOT NULL,
    factors_json TEXT,
    model_version TEXT
);

CREATE TABLE IF NOT EXISTS daily_reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    report_date TEXT NOT NULL,
    stats_json  TEXT,
    summary_ar  TEXT,
    summary_en  TEXT,
    created_at  TEXT NOT NULL,
    UNIQUE(project_id, report_date)
);

CREATE TABLE IF NOT EXISTS voice_notes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    work_item_id  INTEGER REFERENCES work_items(id) ON DELETE SET NULL,
    audio_filename TEXT,
    transcript    TEXT NOT NULL,
    parsed_json   TEXT,
    progress_pct  REAL,
    crew          INTEGER,
    equipment     INTEGER,
    note          TEXT,
    model         TEXT,
    duration      REAL,
    report_date   TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_det_photo ON detections(photo_id);
CREATE INDEX IF NOT EXISTS idx_voice_date ON voice_notes(report_date);
CREATE INDEX IF NOT EXISTS idx_det_class ON detections(class_name);
CREATE INDEX IF NOT EXISTS idx_photos_captured ON photos(captured_at);
CREATE INDEX IF NOT EXISTS idx_photos_item ON photos(work_item_id);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at);
"""


def connect() -> sqlite3.Connection:
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    os.makedirs(THUMB_DIR, exist_ok=True)
    os.makedirs(VOICE_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = connect()
    with conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
    conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns that older databases do not have, so an existing demo keeps working."""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(photos)")}
    for col in ("n_safety_gear", "n_safety_risk"):
        if col not in have:
            conn.execute(f"ALTER TABLE photos ADD COLUMN {col} INTEGER DEFAULT 0")


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    conn = connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple = ()) -> int:
    conn = connect()
    try:
        with conn:
            cur = conn.execute(sql, params)
            return cur.lastrowid
    finally:
        conn.close()


def executemany(sql: str, seq: list[tuple]) -> None:
    conn = connect()
    try:
        with conn:
            conn.executemany(sql, seq)
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Schedule maths
# --------------------------------------------------------------------------

def planned_pct(planned_start: str, planned_end: str, on: date) -> float:
    """Planned % complete for a work item on a date (straight-line plan)."""
    start = datetime.strptime(planned_start, "%Y-%m-%d").date()
    end = datetime.strptime(planned_end, "%Y-%m-%d").date()
    if on <= start:
        return 0.0
    if on >= end:
        return 100.0
    total = (end - start).days or 1
    return round(min(100.0, max(0.0, (on - start).days / total * 100.0)), 1)


def today() -> date:
    """Server 'today'. Override with SITEMIND_TODAY=YYYY-MM-DD for demos and tests."""
    override = os.environ.get("SITEMIND_TODAY")
    if override:
        return datetime.strptime(override, "%Y-%m-%d").date()
    return date.today()


def project_overview(project_id: int, on: date | None = None) -> dict:
    """Weighted planned vs actual progress for a project."""
    on = on or today()
    items = query("SELECT * FROM work_items WHERE project_id = ? ORDER BY planned_start, id", (project_id,))
    total_weight = sum(i["weight"] for i in items) or 1.0
    planned = sum(i["weight"] * planned_pct(i["planned_start"], i["planned_end"], on) for i in items) / total_weight
    actual = sum(i["weight"] * i["actual_pct"] for i in items) / total_weight
    return {
        "items": items,
        "planned_pct": round(planned, 1),
        "actual_pct": round(actual, 1),
        "variance": round(actual - planned, 1),
    }
