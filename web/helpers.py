import json
import os
import re
import secrets
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from flask import abort, flash, redirect, request, session, url_for

import config
from services import catalog_store, store
from services.defaults import normalize_guide
from services.progress import STATUS_LABELS, build_navigation, guide_summary
from services.validation import validate_guide


def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def check_csrf(app):
    if not app.config.get("CSRF_ENABLED", True):
        return
    expected = session.get("_csrf_token", "")
    received = request.form.get("csrf_token", "")
    if not expected or not secrets.compare_digest(str(expected), str(received)):
        abort(400, description="Token CSRF inválido o vencido. Recargue la página.")


def load_guide(guide_id):
    if not store.valid_id(guide_id):
        abort(404)
    guide = store.get_guide(guide_id)
    if guide is None:
        abort(404)
    return normalize_guide(guide)


def page_context(guide_id, guide, active, **extra):
    validation = validate_guide(guide)
    nav = build_navigation(guide_id, guide, validation, active)
    context = {
        "guide": guide,
        "guide_id": guide_id,
        "validation": validation,
        "nav": nav,
        "summary": guide_summary(guide),
        "active": active,
    }
    context.update(extra)
    return context


def persist(guide_id, guide, message="Cambios guardados.", category="ok"):
    store.save_guide(guide_id, normalize_guide(guide))
    flash(message, category)


def notify_suggest():
    """Avisar cuando se pidió IA pero no hay proveedor disponible."""
    if not request.form.get("action", "").startswith("suggest"):
        return
    if str(request.form.get("usar_ia", "")).lower() not in ("on", "1", "true", "si", "sí"):
        return
    from services import llm

    if not llm.available():
        flash(
            "La IA está deshabilitada o sin clave configurada; se usaron las plantillas locales.",
            "warn",
        )


def save_and_back(guide_id, guide, endpoint, message, **params):
    notify_suggest()
    persist(guide_id, guide, message)
    return redirect(url_for(endpoint, guide_id=guide_id, **params), code=303)


def redirect_section(guide_id, section, moment_id=None):
    if moment_id:
        return redirect(
            url_for("guide_moment", guide_id=guide_id, moment_id=moment_id), code=303
        )
    return redirect(url_for(f"guide_{section}", guide_id=guide_id), code=303)


def action_message(action):
    root = action.split(":", 1)[0]
    return {
        "add": "Elemento agregado. Complete la información y guarde.",
        "up": "Orden actualizado.",
        "down": "Orden actualizado.",
        "delete": "Elemento eliminado.",
        "suggest": "Contenido autocompletado. Revise y ajuste el texto.",
        "add_autor": "Autor agregado.",
        "delete_autor": "Autor eliminado.",
        "add_cambio": "Registro de cambio agregado.",
        "delete_cambio": "Registro de cambio eliminado.",
    }.get(root, "Cambios guardados.")


def fecha_filter(value):
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return text


def horas_filter(value):
    try:
        return f"{float(value or 0):g}"
    except (TypeError, ValueError):
        return "0"


def lineas_filter(value):
    if not value:
        return ""
    if isinstance(value, str):
        return value
    return "\n".join(str(item) for item in value)

def fpi_navigation(active_module="planeacion", active_item=""):
    return [
        {
            "label": "Planeación",
            "key": "planeacion",
            "url": url_for("index"),
            "active": active_module == "planeacion",
            "children": [],
        },
        {
            "label": "Ejecución",
            "key": "ejecucion",
            "active": active_module == "ejecucion",
            "children": [
                {"label": "Reunión de inicio de trimestre", "key": "reunion-inicio-trimestre", "url": url_for("fpi_placeholder", module="ejecucion", item="reunion-inicio-trimestre")},
                {"label": "Reuniones de equipo ejecutor", "key": "reuniones-equipo-ejecutor", "url": url_for("fpi_placeholder", module="ejecucion", item="reuniones-equipo-ejecutor")},
                {"label": "Equipo y maquinaria", "key": "equipo-maquinaria", "url": url_for("fpi_placeholder", module="ejecucion", item="equipo-maquinaria")},
                {"label": "Horarios", "key": "horarios", "url": url_for("fpi_placeholder", module="ejecucion", item="horarios")},
                {"label": "Materiales de Formación y EPP", "key": "materiales-epp", "url": url_for("fpi_placeholder", module="ejecucion", item="materiales-epp")},
                {"label": "Debido Proceso y Novedades", "key": "debido-proceso-novedades", "url": url_for("fpi_placeholder", module="ejecucion", item="debido-proceso-novedades")},
                {"label": "Portafolio del instructor", "key": "portafolio-instructor", "url": url_for("fpi_placeholder", module="ejecucion", item="portafolio-instructor")},
            ],
        },
        {
            "label": "Evaluación",
            "key": "evaluacion",
            "active": active_module == "evaluacion",
            "children": [
                {"label": "Juicios de Evaluación", "key": "juicios-evaluacion", "url": url_for("fpi_placeholder", module="evaluacion", item="juicios-evaluacion")},
            ],
        },
    ]


def fpi_module_nav(active_module="planeacion", active_item=""):
    items = fpi_navigation(active_module, active_item)
    for module in items:
        for child in module.get("children", []):
            child["active"] = module["active"] and child["key"] == active_item
    return items



def payload_guide():
    data = request.get_json(silent=True) or {}
    if "guide" in data:
        return normalize_guide(data["guide"])
    return normalize_guide(data)

def output_dir():
    # Compatibility: tests monkeypatch `app.OUTPUT_DIR`.
    import sys
    mod = sys.modules.get('app')
    if mod is not None and hasattr(mod, 'OUTPUT_DIR'):
        return Path(mod.OUTPUT_DIR)
    from flask import current_app
    return Path(current_app.config.get('OUTPUT_DIR', config.OUTPUT_DIR))


def draft_dir():
    import sys
    mod = sys.modules.get('app')
    if mod is not None and hasattr(mod, 'DRAFT_DIR'):
        return Path(mod.DRAFT_DIR)
    from flask import current_app
    return Path(current_app.config.get('DRAFT_DIR', config.DRAFT_DIR))



def catalog_programa_form(form):
    data = {k: form.get(k, "").strip() for k in [
        "denominacion", "codigo", "version", "vigencia", "tipo", "titulo_obtenido", "justificacion", "fuente"]}
    for key in ("horas_lectiva", "horas_productiva", "horas_total"):
        try:
            data[key] = float(form.get(key) or 0)
        except Exception:
            data[key] = 0.0
    return data


def project_form(form):
    data = {k: form.get(k, "").strip() for k in [
        "programa_id", "codigo_sofia", "nombre", "centro_formacion", "regional", "empresas",
        "palabras_clave", "planteamiento", "justificacion", "objetivo_general", "objetivos_especificos",
        "alcance", "innovacion", "valoracion", "fuente"]}
    for key in ("tiempo_meses", "total_resultados"):
        try:
            data[key] = float(form.get(key) or 0)
        except Exception:
            data[key] = 0.0
    return data


def preview_path(token, prefix):
    if not catalog_store.valid_id(token):
        return None
    return config.TEMP_DIR / f"{prefix}_{token}.json"


def save_preview(parsed, prefix):
    token = uuid.uuid4().hex
    path = preview_path(token, prefix)
    path.write_text(json.dumps(parsed, ensure_ascii=False), encoding="utf-8")
    return token


def load_preview(token, prefix):
    path = preview_path(token, prefix)
    if not path or not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    try:
        path.unlink()
    except Exception:
        pass
    return data


def match_result(results, codigo="", nombre=""):
    code = (codigo or "").strip().upper()
    if code:
        for r in results:
            if (r.get("codigo") or "").strip().upper() == code:
                return r["id"]
    needle = re.sub(r"\s+", " ", (nombre or "").lower()).strip()
    if len(needle) < 12:
        return None
    for r in results:
        hay = re.sub(r"\s+", " ", (r.get("denominacion") or "").lower()).strip()
        if hay.startswith(needle[:80]) or needle.startswith(hay[:80]):
            return r["id"]
    return None


def read_pdf_field(files, field_name, label):
    file = files.get(field_name)
    if not file or not file.filename:
        raise ValueError(f"Adjunte el PDF de {label}.")
    if not file.filename.lower().endswith(".pdf"):
        raise ValueError(f"El archivo de {label} debe tener extensión .pdf.")
    data = file.read()
    if not data:
        raise ValueError(f"El PDF de {label} está vacío.")
    if b"%PDF-" not in data[:1024]:
        raise ValueError(f"El archivo de {label} no parece ser un PDF válido.")
    return file.filename, data
