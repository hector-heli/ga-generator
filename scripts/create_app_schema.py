"""Create/upgrade target schema in Postgres/Neon.

This is additive and idempotent. It keeps existing tables used by the app
(`guides`, catalog tables) and adds org/auth/group tables from the agreed model.

Naming conventions:
- coordinaciones = areas
- grupos (not fichas)
- equipo_ejecutor (not grupo_miembros)
"""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from services import db as dbmod
from services import store, catalog_store

DDL = r"""
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS regionales (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  nombre      text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS centros_formacion (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  regional_id uuid REFERENCES regionales(id),
  codigo      text,
  nombre      text NOT NULL,
  activo      boolean NOT NULL DEFAULT true
);

-- Coordinacion = Area
CREATE TABLE IF NOT EXISTS coordinaciones (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  centro_id   uuid REFERENCES centros_formacion(id),
  codigo      text UNIQUE,
  nombre      text NOT NULL,
  activa      boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS usuarios (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email              text NOT NULL UNIQUE,
  nombre_completo    text NOT NULL,
  password_hash      text NOT NULL,
  activo             boolean NOT NULL DEFAULT true,
  ultimo_acceso_at   timestamptz,
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS roles (
  codigo text PRIMARY KEY,  -- admin, coordinador, lider_grupo, instructor
  nombre text NOT NULL
);

CREATE TABLE IF NOT EXISTS membresias (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  usuario_id      uuid NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  coordinacion_id uuid REFERENCES coordinaciones(id) ON DELETE CASCADE,
  rol             text NOT NULL REFERENCES roles(codigo),
  activa          boolean NOT NULL DEFAULT true,
  created_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (usuario_id, coordinacion_id, rol)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_membresia_admin_global
  ON membresias(usuario_id, rol) WHERE coordinacion_id IS NULL;

CREATE TABLE IF NOT EXISTS password_reset_tokens (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  usuario_id uuid NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  token_hash text NOT NULL UNIQUE,
  expira_at  timestamptz NOT NULL,
  usado_at   timestamptz
);

-- Grupos de formacion (antes "fichas")
-- programa_id is TEXT to match existing programas.id.
CREATE TABLE IF NOT EXISTS grupos (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  coordinacion_id uuid NOT NULL REFERENCES coordinaciones(id),
  programa_id     text REFERENCES programas(id),
  codigo_grupo    text UNIQUE,
  nombre          text NOT NULL DEFAULT '',
  jornada         text NOT NULL DEFAULT '',
  modalidad       text NOT NULL DEFAULT '',
  estado          text NOT NULL DEFAULT 'activo'
                  CHECK (estado IN ('planeado','activo','suspendido','cerrado','cancelado')),
  fecha_inicio    date,
  fecha_fin       date,
  created_by      uuid REFERENCES usuarios(id),
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS equipo_ejecutor (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  grupo_id   uuid NOT NULL REFERENCES grupos(id) ON DELETE CASCADE,
  usuario_id uuid NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  rol        text NOT NULL REFERENCES roles(codigo)
             CHECK (rol IN ('lider_grupo','instructor')),
  activo     boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (grupo_id, usuario_id, rol)
);
CREATE INDEX IF NOT EXISTS idx_equipo_ejecutor_grupo   ON equipo_ejecutor(grupo_id);
CREATE INDEX IF NOT EXISTS idx_equipo_ejecutor_usuario ON equipo_ejecutor(usuario_id);

CREATE TABLE IF NOT EXISTS auditoria_eventos (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  usuario_id      uuid REFERENCES usuarios(id),
  coordinacion_id uuid REFERENCES coordinaciones(id),
  entidad_tipo    text NOT NULL,
  entidad_id      text,
  accion          text NOT NULL,
  detalle         jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_auditoria_entidad ON auditoria_eventos(entidad_tipo, entidad_id);
CREATE INDEX IF NOT EXISTS idx_auditoria_fecha   ON auditoria_eventos(created_at DESC);

-- Extend existing guides table (keeps current app compatibility)
ALTER TABLE guides ADD COLUMN IF NOT EXISTS owner_user_id uuid REFERENCES usuarios(id);
ALTER TABLE guides ADD COLUMN IF NOT EXISTS coordinacion_id uuid REFERENCES coordinaciones(id);
ALTER TABLE guides ADD COLUMN IF NOT EXISTS grupo_id uuid REFERENCES grupos(id);
ALTER TABLE guides ADD COLUMN IF NOT EXISTS estado text NOT NULL DEFAULT 'borrador';
ALTER TABLE guides ADD COLUMN IF NOT EXISTS titulo text NOT NULL DEFAULT '';
ALTER TABLE guides ADD COLUMN IF NOT EXISTS version_num integer NOT NULL DEFAULT 1;
ALTER TABLE guides ADD COLUMN IF NOT EXISTS created_by uuid REFERENCES usuarios(id);
ALTER TABLE guides ADD COLUMN IF NOT EXISTS updated_by uuid REFERENCES usuarios(id);

CREATE INDEX IF NOT EXISTS idx_guides_owner        ON guides(owner_user_id);
CREATE INDEX IF NOT EXISTS idx_guides_coordinacion ON guides(coordinacion_id);
CREATE INDEX IF NOT EXISTS idx_guides_grupo        ON guides(grupo_id);

-- Optional normalized relation for guide results (app still uses data_json)
-- guide/result IDs are TEXT in the existing schema.
CREATE TABLE IF NOT EXISTS guia_resultados (
  guia_id      text NOT NULL REFERENCES guides(id) ON DELETE CASCADE,
  resultado_id text NOT NULL REFERENCES resultados(id) ON DELETE CASCADE,
  PRIMARY KEY (guia_id, resultado_id)
);
"""

SEED_ROLES = [
    ("admin", "Administrador"),
    ("coordinador", "Coordinador de área"),
    ("lider_grupo", "Líder de grupo"),
    ("instructor", "Instructor"),
]


def main():
    # Ensure base app tables exist first (catalog has FKs used by grupos)
    store.init_db()
    catalog_store.init_db()

    with dbmod.postgres_db() as conn:
        conn.executescript(DDL)
        for codigo, nombre in SEED_ROLES:
            conn.execute(
                """
                INSERT INTO roles (codigo, nombre) VALUES (%s, %s)
                ON CONFLICT (codigo) DO UPDATE SET nombre = EXCLUDED.nombre
                """,
                (codigo, nombre),
            )
    print("schema ok")


if __name__ == "__main__":
    main()
