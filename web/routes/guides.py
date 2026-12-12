import time
import uuid
from pathlib import Path

from flask import flash, jsonify, redirect, render_template, request, send_from_directory, url_for

from config import public_config
from services import store
from services.defaults import MOMENT_ORDER, MOMENTS, empty_guide, normalize_guide, safe_slug
from services.docx_builder import build_docx
from services.guide_forms import parse_identification, parse_section
from services.importers import import_file
from services.pdf_converter import convert_to_pdf
from services.progress import build_navigation, guide_summary
from services.validation import validate_guide

from web.helpers import (
    action_message,
    check_csrf,
    load_guide,
    output_dir,
    page_context,
    persist,
    save_and_back,
)


def register(app):
    @app.get("/")
    def index():
        guides = []
        for row in store.list_guides():
            guide = normalize_guide(row["guide"])
            validation = validate_guide(guide)
            guides.append(
                {
                    "id": row["id"],
                    "summary": guide_summary(guide),
                    "validation": validation,
                    "nav": build_navigation(row["id"], guide, validation, ""),
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
            )
        return render_template(
            "dashboard.html",
            guides=guides,
            app_config=public_config(),
            fpi_active_module="planeacion",
            fpi_active_item="",
        )

    @app.post("/guias/nueva")
    def guide_new():
        check_csrf(app)
        guide = normalize_guide(empty_guide())
        parse_identification(request.form, guide)
        guide_id = store.create_guide(normalize_guide(guide))
        flash("Guía creada. Complete la identificación y avance por las secciones.", "ok")
        return redirect(url_for("guide_identificacion", guide_id=guide_id), code=303)

    @app.post("/guias/importar")
    def guide_import():
        check_csrf(app)
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            flash("Seleccione un archivo DOCX, XLSX o PDF para importar.", "err")
            return redirect(url_for("index"), code=303)
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in (".docx", ".xlsx", ".xlsm", ".pdf"):
            flash("Formato no soportado. Use DOCX, XLSX o PDF.", "err")
            return redirect(url_for("index"), code=303)

        tmp = output_dir() / f"_upload_{uuid.uuid4().hex}{suffix}"
        upload.save(str(tmp))
        try:
            result = import_file(str(tmp))
        except Exception as exc:
            flash(f"No fue posible importar el archivo: {exc}", "err")
            return redirect(url_for("index"), code=303)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

        guide = normalize_guide(result.get("guide"))
        guide_id = store.create_guide(guide)
        flash("Documento importado. Revise y ajuste la información antes de generar.", "ok")
        for warning in (result.get("warnings") or [])[:4]:
            flash(warning, "warn")
        return redirect(url_for("guide_identificacion", guide_id=guide_id), code=303)

    @app.post("/guias/<guide_id>/eliminar")
    def guide_delete(guide_id):
        check_csrf(app)
        if store.delete_guide(guide_id):
            flash("Guía eliminada.", "ok")
        else:
            flash("La guía no existe o ya fue eliminada.", "warn")
        return redirect(url_for("index"), code=303)

    @app.get("/guias/<guide_id>")
    def guide_root(guide_id):
        load_guide(guide_id)
        return redirect(url_for("guide_identificacion", guide_id=guide_id), code=303)

    @app.route("/guias/<guide_id>/identificacion", methods=["GET", "POST"])
    def guide_identificacion(guide_id):
        guide = load_guide(guide_id)
        if request.method == "POST":
            check_csrf(app)
            parse_section(request.form, guide, "identificacion")
            return save_and_back(
                guide_id,
                guide,
                "guide_identificacion",
                "Identificación guardada.",
            )
        return render_template(
            "identificacion.html",
            **page_context(guide_id, guide, "identificacion"),
        )

    @app.route("/guias/<guide_id>/presentacion", methods=["GET", "POST"])
    def guide_presentacion(guide_id):
        guide = load_guide(guide_id)
        if request.method == "POST":
            check_csrf(app)
            action = request.form.get("action", "save")
            parse_section(request.form, guide, "presentacion")
            return save_and_back(
                guide_id,
                guide,
                "guide_presentacion",
                action_message(action),
            )
        return render_template(
            "presentacion.html",
            **page_context(guide_id, guide, "presentacion"),
        )

    @app.get("/guias/<guide_id>/momentos")
    def guide_momentos(guide_id):
        guide = load_guide(guide_id)
        return render_template(
            "momentos.html",
            **page_context(guide_id, guide, "momentos"),
        )

    @app.route("/guias/<guide_id>/momentos/<moment_id>", methods=["GET", "POST"])
    def guide_moment(guide_id, moment_id):
        if moment_id not in MOMENT_ORDER:
            from flask import abort

            abort(404)
        guide = load_guide(guide_id)
        if request.method == "POST":
            check_csrf(app)
            action = request.form.get("action", "save")
            parse_section(request.form, guide, "momentos", moment_id)
            return save_and_back(
                guide_id,
                guide,
                "guide_moment",
                action_message(action),
                moment_id=moment_id,
            )
        return render_template(
            "momento.html",
            **page_context(
                guide_id,
                guide,
                f"momentos/{moment_id}",
                moment_id=moment_id,
                moment=guide["momentos"][moment_id],
                moment_meta=MOMENTS[moment_id],
            ),
        )

    @app.route("/guias/<guide_id>/glosario", methods=["GET", "POST"])
    def guide_glosario(guide_id):
        guide = load_guide(guide_id)
        if request.method == "POST":
            check_csrf(app)
            action = request.form.get("action", "save")
            parse_section(request.form, guide, "glosario")
            return save_and_back(
                guide_id, guide, "guide_glosario", action_message(action)
            )
        return render_template(
            "glosario.html",
            **page_context(guide_id, guide, "glosario"),
        )

    @app.route("/guias/<guide_id>/referentes", methods=["GET", "POST"])
    def guide_referentes(guide_id):
        guide = load_guide(guide_id)
        if request.method == "POST":
            check_csrf(app)
            action = request.form.get("action", "save")
            parse_section(request.form, guide, "referentes")
            return save_and_back(
                guide_id, guide, "guide_referentes", action_message(action)
            )
        return render_template(
            "referentes.html",
            **page_context(guide_id, guide, "referentes"),
        )

    @app.route("/guias/<guide_id>/control", methods=["GET", "POST"])
    def guide_control(guide_id):
        guide = load_guide(guide_id)
        if request.method == "POST":
            check_csrf(app)
            action = request.form.get("action", "save")
            parse_section(request.form, guide, "control")
            return save_and_back(guide_id, guide, "guide_control", action_message(action))
        return render_template(
            "control.html",
            **page_context(guide_id, guide, "control"),
        )

    @app.get("/guias/<guide_id>/resumen")
    def guide_resumen(guide_id):
        guide = load_guide(guide_id)
        context = page_context(guide_id, guide, "resumen")
        context.update(
            {
                "archivo": request.args.get("archivo", ""),
                "docx": request.args.get("docx", ""),
                "es_pdf": request.args.get("pdf", "") == "1",
            }
        )
        return render_template("resumen.html", **context)

    @app.post("/guias/<guide_id>/generar")
    def guide_generate(guide_id):
        check_csrf(app)
        guide = load_guide(guide_id)
        fmt = (request.form.get("format") or "docx").lower()
        rae = guide["identificacion"].get("resultados_aprendizaje", "guia")
        code = safe_slug(rae, "guia")
        stamp = time.strftime("%Y%m%d%H%M%S")
        name = f"GA_{code}_{stamp}_{uuid.uuid4().hex[:6]}"
        docx_path = output_dir() / f"{name}.docx"
        try:
            build_docx(guide, docx_path)
        except Exception as exc:
            flash(f"No fue posible generar el DOCX: {exc}", "err")
            return redirect(url_for("guide_resumen", guide_id=guide_id), code=303)

        if fmt == "pdf":
            conversion = convert_to_pdf(str(docx_path), str(output_dir()))
            if not conversion["ok"]:
                flash(
                    f"No se pudo exportar a PDF ({conversion['error']}). Se generó el DOCX.",
                    "warn",
                )
                return redirect(
                    url_for(
                        "guide_resumen",
                        guide_id=guide_id,
                        archivo=docx_path.name,
                        docx=docx_path.name,
                    ),
                    code=303,
                )
            pdf_path = Path(conversion["pdf"])
            flash("Documento PDF generado.", "ok")
            return redirect(
                url_for(
                    "guide_resumen",
                    guide_id=guide_id,
                    archivo=pdf_path.name,
                    docx=docx_path.name,
                    pdf=1,
                ),
                code=303,
            )

        flash("Documento Word generado.", "ok")
        return redirect(
            url_for(
                "guide_resumen",
                guide_id=guide_id,
                archivo=docx_path.name,
                docx=docx_path.name,
            ),
            code=303,
        )

    @app.get("/download/<path:filename>")
    def download(filename):
        if "/" in filename or "\\" in filename or ".." in filename:
            return jsonify({"error": "Archivo inválido."}), 400
        out = output_dir(); path = out / filename
        if not path.exists():
            return jsonify({"error": "Archivo no encontrado."}), 404
        return send_from_directory(str(out), filename, as_attachment=True)
