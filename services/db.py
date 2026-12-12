"""Database connection helpers.

Supports two backends:
- sqlite (default, local dev/tests): uses GUIDES_DB / CATALOG_DB paths.
- postgres (when DATABASE_URL is set): uses a single Neon/Postgres database.

The stores keep their existing public API. This module centralizes backend
selection and connection creation.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import config

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

try:
    import psycopg  # type: ignore
    IntegrityError = (sqlite3.IntegrityError, psycopg.IntegrityError)
except Exception:  # pragma: no cover
    psycopg = None
    IntegrityError = (sqlite3.IntegrityError,)


def backend() -> str:
    return config.db_backend()


def is_postgres() -> bool:
    return backend() == "postgres"


def valid_id(value) -> bool:
    return bool(_ID_RE.fullmatch(str(value or "")))


def _sqlite_connect(path: Path, schema_sql: str, initialized: set[str]):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = str(path)
    if key not in initialized:
        conn = sqlite3.connect(path)
        try:
            conn.executescript(schema_sql)
            conn.commit()
        finally:
            conn.close()
        initialized.add(key)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def sqlite_db(path: Path, schema_sql: str, initialized: set[str]):
    conn = _sqlite_connect(path, schema_sql, initialized)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


class _PGConn:
    """Minimal wrapper to keep sqlite-style query usage working on psycopg."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=None):
        sql = _pg_sql(sql)
        if params is None:
            return self._conn.execute(sql)
        return self._conn.execute(sql, params)

    def executemany(self, sql, params_seq):
        sql = _pg_sql(sql)
        try:
            return self._conn.executemany(sql, params_seq)
        except AttributeError:
            # psycopg3 Connection has no executemany; use a cursor.
            with self._conn.cursor() as cur:
                return cur.executemany(sql, params_seq)

    def executescript(self, sql):
        # Execute statements one by one; schema has no dollar-quoted blocks.
        for stmt in _split_sql_script(sql):
            stmt = stmt.strip()
            if stmt:
                self._conn.execute(stmt)

    def commit(self):
        return self._conn.commit()

    def rollback(self):
        return self._conn.rollback()

    def close(self):
        return self._conn.close()

    @property
    def row_factory(self):
        return None

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _pg_sql(sql: str) -> str:
    sql = sql.replace("?", "%s")
    # INSERT OR IGNORE ... -> INSERT ... ON CONFLICT DO NOTHING
    # handles our usage (actividad_resultados has composite PK)
    if re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO\b", sql, re.IGNORECASE):
        sql = re.sub(r"\s*INSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", sql, count=1, flags=re.IGNORECASE)
        if "ON CONFLICT" not in sql.upper():
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    # rowid is sqlite-only; use id as stable tie-breaker.
    sql = re.sub(r"\border\s+by\s+([^;]*?)\browid\b", lambda m: f"ORDER BY {m.group(1)}id", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\browid\b", "id", sql)
    return sql


def _split_sql_script(sql: str):
    parts = []
    buff = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buff.append(line)
        if stripped.endswith(";"):
            parts.append("\n".join(buff))
            buff = []
    if buff:
        parts.append("\n".join(buff))
    return parts


def _pg_connect():
    try:
        import psycopg as _psycopg
        from psycopg.rows import dict_row
    except Exception as exc:  # pragma: no cover - depends on env
        raise RuntimeError(
            "DATABASE_URL está configurado pero psycopg no está instalado. "
            "Instale psycopg[binary]."
        ) from exc
    url = config.DATABASE_URL
    conn = _psycopg.connect(url, row_factory=dict_row)
    return _PGConn(conn)


@contextmanager
def postgres_db():
    conn = _pg_connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def q(sql: str) -> str:
    """Convert sqlite-style '?' placeholders to psycopg '%s' when needed."""
    if not is_postgres():
        return sql
    return _pg_sql(sql)


def row_value(row, key, default=None):
    if row is None:
        return default
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key]
    except Exception:
        return default
