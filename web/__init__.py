from pathlib import Path
import os
import secrets

from flask import Flask

from config import DRAFT_DIR, OUTPUT_DIR
from services import catalog_store
from services.progress import STATUS_LABELS

from web.helpers import csrf_token, fecha_filter, horas_filter, lineas_filter
from web.routes.api import register as register_api
from web.routes.catalog import register as register_catalog
from web.routes.guides import register as register_guides
from web.routes.projects import register as register_projects
from web.routes.settings import register as register_settings


def create_app():
    base_dir = Path(__file__).resolve().parent.parent
    app = Flask(
        __name__,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
    )
    app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
    app.config.update(
        SECRET_KEY=os.environ.get("GA_SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        CSRF_ENABLED=True,
    )

    # allow tests or env to override storage locations
    app.config.setdefault("OUTPUT_DIR", str(OUTPUT_DIR))
    app.config.setdefault("DRAFT_DIR", str(DRAFT_DIR))
    Path(app.config["OUTPUT_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["DRAFT_DIR"]).mkdir(parents=True, exist_ok=True)
    catalog_store.init_db()

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["STATUS_LABELS"] = STATUS_LABELS
    app.jinja_env.filters["fecha"] = fecha_filter
    app.jinja_env.filters["horas"] = horas_filter
    app.jinja_env.filters["lineas"] = lineas_filter

    register_guides(app)
    register_settings(app)
    register_catalog(app)
    register_projects(app)
    register_api(app)

    return app
