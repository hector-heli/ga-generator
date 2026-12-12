"""Punto de entrada de la aplicaci?n GA Generator.

Este archivo conserva compatibilidad con:
- `python app.py`
- `import app as app_module` en tests (expone `app`, `OUTPUT_DIR`, `DRAFT_DIR`)
"""

from config import DRAFT_DIR, OUTPUT_DIR
from web import create_app

# Backward-compat names used by tests.
from services import catalog_importer, project_importer  # noqa: F401

app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
