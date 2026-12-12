import json
import time
import uuid
from pathlib import Path

from flask import jsonify, request, send_from_directory

from web.helpers import draft_dir, output_dir, payload_guide
from services import catalog_store, store
from services.defaults import normalize_guide, safe_slug
from services.docx_builder import build_docx
from services.importers import import_file
from services.pdf_converter import convert_to_pdf
from services.suggestions import suggest_section
from services.validation import validate_guide




def register(app):
    @app.get("/api/health")
    def health():
        return jsonify({"ok": True})

    @app.get("/api/config")
    def config():
        from config import public_config

        return jsonify(public_config())

    @app.post("/api/config")
    def api_save_config():
        from config import public_config, save_config

        data = request.get_json(silent=True) or {}
        llm = data.get("llm")
        if not isinstance(llm, dict):
            return jsonify({"error": "Configuración LLM inválida."}), 400
        allowed = {"enabled", "base_url", "model", "api_key"}
        update = {key: llm[key] for key in allowed if key in llm}
        if update.get("api_key") in ("***", ""):
            update.pop("api_key", None)
        if "enabled" in update:
            update["enabled"] = bool(update["enabled"])
        save_config({"llm": update})
        return jsonify(public_config())

    @app.post("/api/config/test")
    def api_test_config():
        from services import llm

        if not llm.available():
            return jsonify({"ok": False, "error": "La IA está deshabilitada o sin API key."}), 400
        try:
            reply = llm.chat(
                [{"role": "user", "content": "Responde únicamente con la palabra OK."}],
                temperature=0,
                timeout=20,
            )
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502
        return jsonify({"ok": True, "reply": str(reply)[:200]})

    @app.post("/api/normalize")
    def api_normalize():
        return jsonify(payload_guide())

    @app.post("/api/validate")
    def api_validate():
        guide = payload_guide()
        return jsonify(validate_guide(guide))

    @app.post("/api/suggest")
    def api_suggest():
        data = request.get_json(silent=True) or {}
        guide = payload_guide()
        section = data.get("section", "")
        try:
            out = suggest_section(
                guide,
                section,
                data.get("moment_id"),
                data.get("index", 0),
                use_llm=bool(data.get("use_llm")),
            )
            return jsonify(out)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/import")
    def api_import():
        if "file" not in request.files or not request.files["file"].filename:
            return jsonify({"error": "Suba un archivo DOCX, XLSX o PDF."}), 400
        upload = request.files["file"]
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in (".docx", ".xlsx", ".xlsm", ".pdf"):
            return jsonify({"error": "Formato no soportado."}), 400
        tmp = output_dir() / f"_upload_{uuid.uuid4().hex}{suffix}"
        upload.save(str(tmp))
        try:
            result = import_file(str(tmp))
        except Exception as exc:
            return jsonify({"error": f"No fue posible importar el archivo: {exc}"}), 400
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        return jsonify(result)

    @app.post("/api/generate")
    def api_generate():
        data = request.get_json(silent=True) or {}
        guide = payload_guide()
        fmt = (data.get("format") or "docx").lower()
        rae = guide["identificacion"].get("resultados_aprendizaje", "guia")
        code = safe_slug(rae, "guia")
        stamp = time.strftime("%Y%m%d%H%M%S")
        name = f"GA_{code}_{stamp}_{uuid.uuid4().hex[:6]}"
        docx_path = output_dir() / f"{name}.docx"
        try:
            build_docx(guide, docx_path)
        except Exception as exc:
            return jsonify({"error": f"No fue posible generar el DOCX: {exc}"}), 500
        if fmt == "pdf":
            conv = convert_to_pdf(str(docx_path), str(output_dir()))
            if not conv["ok"]:
                # Fallback: generate DOCX and offer it; PDF export needs LibreOffice.
                return jsonify(
                    {
                        "error": conv["error"],
                        "docx": docx_path.name,
                        "download": f"/download/{docx_path.name}",
                        "download_docx": f"/download/{docx_path.name}",
                    }
                )
            path = Path(conv["pdf"])
            return jsonify(
                {
                    "ok": True,
                    "file": path.name,
                    "download": f"/download/{path.name}",
                    "docx": docx_path.name,
                    "docx_download": f"/download/{docx_path.name}",
                }
            )
        return jsonify(
            {"ok": True, "file": docx_path.name, "download": f"/download/{docx_path.name}"}
        )

    @app.post("/api/draft")
    def api_save_draft():
        guide = payload_guide()
        draft_id = uuid.uuid4().hex
        path = draft_dir() / f"{draft_id}.json"
        path.write_text(json.dumps(guide, ensure_ascii=False, indent=2), encoding="utf-8")
        return jsonify({"id": draft_id})

    @app.get("/api/draft/<draft_id>")
    def api_load_draft(draft_id):
        if "/" in draft_id or "\\" in draft_id or ".." in draft_id:
            return jsonify({"error": "Borrador inválido."}), 400
        path = draft_dir() / f"{draft_id}.json"
        if not path.exists():
            return jsonify({"error": "Borrador no encontrado."}), 404
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return jsonify({"error": "El borrador está corrupto o no se pudo leer."}), 400
        return jsonify(normalize_guide(stored))

    # Catalog prefill API
    @app.route("/api/catalog/programas")
    def api_catalog_programas():
        programas = []
        for p in catalog_store.list_programas():
            detail = catalog_store.get_programa_api(p["id"])
            if detail:
                programas.append(detail)
        return jsonify({"programas": programas})

    @app.route("/api/catalog/programas/<programa_id>/competencias")
    def api_catalog_competencias(programa_id):
        detail = catalog_store.get_programa_api(programa_id)
        if not detail:
            return jsonify({"error": "Programa no encontrado."}), 404
        return jsonify({"competencias": detail.get("competencias", [])})

    @app.route("/api/catalog/competencias/<competencia_id>/resultados")
    def api_catalog_resultados(competencia_id):
        comp = catalog_store.get_competencia(competencia_id)
        if not comp:
            return jsonify({"error": "Competencia no encontrada."}), 404
        detail = catalog_store.get_programa_api(comp["programa_id"])
        comps = (detail or {}).get("competencias", [])
        target = next((c for c in comps if c["id"] == competencia_id), None)
        return jsonify({"resultados": (target or {}).get("resultados", [])})

    @app.route("/api/catalog/programas/<programa_id>/proyectos")
    def api_catalog_proyectos(programa_id):
        return jsonify({"proyectos": catalog_store.list_proyectos(programa_id=programa_id)})

    @app.route("/api/catalog/proyectos/<proyecto_id>")
    def api_catalog_proyecto(proyecto_id):
        proyecto = catalog_store.get_proyecto_api(proyecto_id)
        if not proyecto:
            return jsonify({"error": "Proyecto no encontrado."}), 404
        return jsonify({"proyecto": proyecto})

    @app.route("/api/catalog/actividades/<actividad_id>/resultados")
    def api_catalog_actividad_resultados(actividad_id):
        return jsonify({"resultados": catalog_store.get_actividad_resultados(actividad_id)})

    @app.route("/api/catalog/programas/<programa_id>/resultados")
    def api_catalog_programa_resultados(programa_id):
        return jsonify({"resultados": catalog_store.get_programa_resultados(programa_id)})
