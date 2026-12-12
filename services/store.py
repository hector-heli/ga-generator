"""Persistencia de gu?as.

Soporta dos backends:
- SQLite local (por defecto, dev/tests)
- Postgres/Neon cuando DATABASE_URL est? configurado

Cada gu?a se guarda como documento JSON normalizado (compatible con
``docx_builder``).
"""

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import config
from services import db as dbmod

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

SCHEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS guides (
    id TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_guides_updated_at ON guides (updated_at DESC);
"""

SCHEMA_POSTGRES = """
CREATE TABLE IF NOT EXISTS guides (
    id TEXT PRIMARY KEY,
    data_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_guides_updated_at ON guides (updated_at DESC);
"""

_INITIALIZED = set()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def database_path():
    return Path(config.GUIDES_DB)


def _connect_sqlite():
    return dbmod._sqlite_connect(database_path(), SCHEMA_SQLITE, _INITIALIZED)


def _db():
    # returns a context manager
    if dbmod.is_postgres():
        return dbmod.postgres_db()
    return dbmod.sqlite_db(database_path(), SCHEMA_SQLITE, _INITIALIZED)


def valid_id(guide_id):
    return bool(_ID_RE.fullmatch(str(guide_id or "")))


def init_db():
    if dbmod.is_postgres():
        with dbmod.postgres_db() as conn:
            conn.execute(SCHEMA_POSTGRES)
        return
    with _db():
        pass


def _serialize(guide):
    return json.dumps(guide, ensure_ascii=False, separators=(",", ":"))


def _row_value(row, key, default=None):
    if row is None:
        return default
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key]
    except Exception:
        return default


def _data_value(row):
    value = _row_value(row, "data_json")
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def create_guide(guide):
    guide_id = uuid.uuid4().hex
    now = _now()
    payload = _serialize(guide)
    with _db() as connection:
        if dbmod.is_postgres():
            connection.execute(
                "INSERT INTO guides (id, data_json, created_at, updated_at) VALUES (%s, %s::jsonb, %s, %s)",
                (guide_id, payload, now, now),
            )
        else:
            connection.execute(
                "INSERT INTO guides (id, data_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (guide_id, payload, now, now),
            )
    return guide_id


def save_guide(guide_id, guide):
    if not valid_id(guide_id):
        raise ValueError("Identificador de gu?a inv?lido.")
    now = _now()
    payload = _serialize(guide)
    with _db() as connection:
        if dbmod.is_postgres():
            connection.execute(
                """
                INSERT INTO guides (id, data_json, created_at, updated_at)
                VALUES (%s, %s::jsonb, %s, %s)
                ON CONFLICT (id) DO UPDATE
                SET data_json = EXCLUDED.data_json, updated_at = EXCLUDED.updated_at
                """,
                (guide_id, payload, now, now),
            )
        else:
            cursor = connection.execute(
                "UPDATE guides SET data_json = ?, updated_at = ? WHERE id = ?",
                (payload, now, guide_id),
            )
            if cursor.rowcount == 0:
                connection.execute(
                    "INSERT INTO guides (id, data_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (guide_id, payload, now, now),
                )
    return guide_id


def get_guide(guide_id):
    if not valid_id(guide_id):
        return None
    with _db() as connection:
        row = connection.execute(
            dbmod.q("SELECT data_json FROM guides WHERE id = ?"), (guide_id,)
        ).fetchone()
    if row is None:
        return None
    try:
        return _data_value(row)
    except (json.JSONDecodeError, TypeError):
        return None


def delete_guide(guide_id):
    if not valid_id(guide_id):
        return False
    with _db() as connection:
        cursor = connection.execute(dbmod.q("DELETE FROM guides WHERE id = ?"), (guide_id,))
    return cursor.rowcount > 0


def list_guides():
    with _db() as connection:
        rows = connection.execute(
            "SELECT id, data_json, created_at, updated_at FROM guides ORDER BY updated_at DESC"
        ).fetchall()
    guides = []
    for row in rows:
        try:
            data = _data_value(row)
        except (json.JSONDecodeError, TypeError):
            continue
        guides.append(
            {
                "id": _row_value(row, "id"),
                "guide": data,
                "created_at": _row_value(row, "created_at"),
                "updated_at": _row_value(row, "updated_at"),
            }
        )
    return guides
