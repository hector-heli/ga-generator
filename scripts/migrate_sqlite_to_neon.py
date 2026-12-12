"""Migrate local SQLite data (guides + catalog) into Postgres/Neon.

Usage:
  .\\.venv\\Scripts\\python.exe scripts/migrate_sqlite_to_neon.py

Reads source paths from config (GUIDES_DB, CATALOG_DB) and writes to DATABASE_URL.
Idempotent: uses ON CONFLICT upserts / DO NOTHING.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

import config
from services import db as dbmod
from services import store, catalog_store


def _sqlite_rows(path: Path, table: str):
    if not path.exists():
        return []
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table}").fetchall()]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def migrate_guides(pg):
    rows = _sqlite_rows(Path(config.GUIDES_DB), "guides")
    n = 0
    for r in rows:
        data = r.get("data_json")
        if isinstance(data, (dict, list)):
            data = json.dumps(data, ensure_ascii=False)
        pg.execute(
            """
            INSERT INTO guides (id, data_json, created_at, updated_at)
            VALUES (%s, %s::jsonb, %s, %s)
            ON CONFLICT (id) DO UPDATE
            SET data_json = EXCLUDED.data_json,
                created_at = EXCLUDED.created_at,
                updated_at = EXCLUDED.updated_at
            """,
            (r["id"], data, r["created_at"], r["updated_at"]),
        )
        n += 1
    return n


def _upsert_many(pg, table: str, cols: list[str], rows: list[dict], conflict: str, update_cols: list[str] | None = None, chunk_size: int = 500):
    if not rows:
        return 0
    placeholders = ", ".join(["%s"] * len(cols))
    col_sql = ", ".join(cols)
    if update_cols:
        updates = ", ".join([f"{c}=EXCLUDED.{c}" for c in update_cols])
        suffix = f"ON CONFLICT ({conflict}) DO UPDATE SET {updates}"
    else:
        suffix = f"ON CONFLICT ({conflict}) DO NOTHING"
    sql = f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders}) {suffix}"
    total = 0
    for i in range(0, len(rows), chunk_size):
        chunk = rows[i:i + chunk_size]
        params_seq = [tuple(r.get(c) for c in cols) for r in chunk]
        pg.executemany(sql, params_seq)
        total += len(chunk)
    return total


def migrate_catalog(pg):
    src = Path(config.CATALOG_DB)
    counts = {}
    tables = [
        ("programas", ["id","denominacion","codigo","version","vigencia","horas_lectiva","horas_productiva","horas_total","tipo","titulo_obtenido","justificacion","fuente","creado_en","actualizado_en"], "id", ["denominacion","codigo","version","vigencia","horas_lectiva","horas_productiva","horas_total","tipo","titulo_obtenido","justificacion","fuente","creado_en","actualizado_en"]),
        ("competencias", ["id","programa_id","codigo_norma","nombre","duracion","orden"], "id", ["programa_id","codigo_norma","nombre","duracion","orden"]),
        ("resultados", ["id","competencia_id","codigo","denominacion","duracion","orden"], "id", ["competencia_id","codigo","denominacion","duracion","orden"]),
        ("conocimientos", ["id","competencia_id","resultado_id","tipo","texto","orden"], "id", ["competencia_id","resultado_id","tipo","texto","orden"]),
        ("criterios", ["id","competencia_id","resultado_id","texto","orden"], "id", ["competencia_id","resultado_id","texto","orden"]),
        ("ambientes", ["id","programa_id","categoria","nombre","orden"], "id", ["programa_id","categoria","nombre","orden"]),
        ("materiales", ["id","programa_id","categoria","nombre","cantidad","orden"], "id", ["programa_id","categoria","nombre","cantidad","orden"]),
        ("proyectos_formativos", ["id","programa_id","codigo_sofia","nombre","centro_formacion","regional","tiempo_meses","empresas","palabras_clave","total_resultados","planteamiento","justificacion","objetivo_general","objetivos_especificos","alcance","innovacion","valoracion","fuente","creado_en","actualizado_en"], "id", ["programa_id","codigo_sofia","nombre","centro_formacion","regional","tiempo_meses","empresas","palabras_clave","total_resultados","planteamiento","justificacion","objetivo_general","objetivos_especificos","alcance","innovacion","valoracion","fuente","creado_en","actualizado_en"]),
        ("fases_proyecto", ["id","proyecto_id","nombre","productos","orden"], "id", ["proyecto_id","nombre","productos","orden"]),
        ("actividades_proyecto", ["id","fase_id","nombre","descripcion","orden"], "id", ["fase_id","nombre","descripcion","orden"]),
        ("actividad_resultados", ["actividad_id","resultado_id"], "actividad_id, resultado_id", None),
    ]
    for table, cols, conflict, updates in tables:
        rows = _sqlite_rows(src, table)
        counts[table] = _upsert_many(pg, table, cols, rows, conflict, updates)
        print(f"  {table}: {counts[table]}", flush=True)
    return counts


def main():
    if not config.DATABASE_URL:
        raise SystemExit("DATABASE_URL no esta configurado. Cree .env o defina la variable.")

    # ensure target schema exists
    store.init_db()
    catalog_store.init_db()

    with dbmod.postgres_db() as pg:
        g = migrate_guides(pg)
        print("guides:", g, flush=True)
        c = migrate_catalog(pg)

    for k, v in c.items():
        print(f"{k}: {v}", flush=True)


if __name__ == "__main__":
    main()
