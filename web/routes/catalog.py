import json
from services.db import IntegrityError
import uuid

from flask import abort, flash, redirect, render_template, request, send_file, url_for

from config import TEMP_DIR
from services import catalog_store, catalog_tree

from web.helpers import (
    catalog_programa_form,
    check_csrf,
    load_preview,
    preview_path,
    read_pdf_field,
    save_preview,
)


def register(app):
    @app.route("/programas")
    def catalog_list():
        query = request.args.get("q", "").strip()
        programas = catalog_store.list_programas(query)
        return render_template("programas/lista.html", programas=programas, query=query)

    @app.route("/programas/importar", methods=["GET", "POST"])
    def catalog_import():
        if request.method == "POST":
            check_csrf(app)
            step = request.form.get("step", "preview")
            if step == "save":
                parsed = load_preview(request.form.get("preview_token", ""), "catalog")
                if not parsed:
                    flash("La vista previa expiró o es inválida. Vuelva a analizar el PDF.", "error")
                    return redirect(url_for("catalog_import"))
                ver = request.form.get("version")
                if ver:
                    parsed.setdefault("programa", {})["version"] = ver.strip()
                if request.form.get("replace"):
                    existing = catalog_store.find_programa(parsed.get("programa", {}).get("codigo", ""), parsed.get("programa", {}).get("version", ""))
                    if existing:
                        catalog_store.replace_programa(existing["id"], parsed)
                        flash("Programa reemplazado en el catálogo.", "success")
                        return redirect(url_for("catalog_detail", programa_id=existing["id"]))
                try:
                    pid = catalog_store.create_programa(parsed)
                except IntegrityError:
                    flash("Ya existe un programa con ese código y versión. Marque reemplazar o cambie la versión.", "error")
                    token = save_preview(parsed, "catalog")
                    return render_template("programas/importar.html", preview=parsed, preview_token=token, existing=catalog_store.find_programa(parsed.get("programa", {}).get("codigo", ""), parsed.get("programa", {}).get("version", "")))
                flash("Programa importado en el catálogo.", "success")
                return redirect(url_for("catalog_detail", programa_id=pid))
            file = request.files.get("file")
            if not file or not file.filename:
                flash("Seleccione un archivo PDF.", "error")
                return redirect(url_for("catalog_import"))
            if not file.filename.lower().endswith(".pdf"):
                flash("Solo se admite importación desde PDF en esta versión.", "error")
                return redirect(url_for("catalog_import"))
            tmp_path = TEMP_DIR / f"{uuid.uuid4().hex}.pdf"
            file.save(tmp_path)
            try:
                import sys
                catalog_importer = getattr(sys.modules.get('app'), 'catalog_importer', None)
                if catalog_importer is None:
                    from services import catalog_importer as catalog_importer
                parsed = catalog_importer.parse_design_pdf(tmp_path)
            except Exception as exc:
                flash(f"No se pudo analizar el PDF: {exc}", "error")
                return redirect(url_for("catalog_import"))
            finally:
                try:
                    tmp_path.unlink()
                except Exception:
                    pass
            existing = catalog_store.find_programa(parsed.get("programa", {}).get("codigo", ""), parsed.get("programa", {}).get("version", ""))
            token = save_preview(parsed, "catalog")
            return render_template("programas/importar.html", preview=parsed, preview_token=token, existing=existing)
        return render_template("programas/importar.html")

    @app.route("/programas/nuevo", methods=["GET", "POST"])
    def catalog_new():
        if request.method == "POST":
            check_csrf(app)
            data = catalog_programa_form(request.form)
            try:
                pid = catalog_store.create_programa({"programa": data, "competencias": [], "ambientes": [], "materiales": []})
            except IntegrityError:
                flash("Ya existe un programa con ese código y versión.", "error")
                return render_template("programas/editor.html", programa=data)
            flash("Programa creado.", "success")
            return redirect(url_for("catalog_detail", programa_id=pid))
        return render_template("programas/editor.html", programa=None)

    @app.route("/programas/<programa_id>")
    def catalog_detail(programa_id):
        if not catalog_store.valid_id(programa_id):
            abort(404)
        programa = catalog_store.get_programa_detalle(programa_id)
        if not programa:
            abort(404)
        proyectos = catalog_store.list_proyectos(programa_id=programa_id)
        return render_template("programas/detalle.html", programa=programa, proyectos=proyectos)

    @app.get("/programas/<programa_id>/andamiaje")
    def catalog_andamiaje(programa_id):
        if not catalog_store.valid_id(programa_id):
            abort(404)
        programa = catalog_store.get_programa_detalle(programa_id)
        if not programa:
            abort(404)
        tree = catalog_tree.build_tree(programa)
        return render_template("programas/andamiaje.html", programa=programa, tree=tree)

    @app.post("/programas/<programa_id>/andamiaje.zip")
    def catalog_andamiaje_zip(programa_id):
        check_csrf(app)
        if not catalog_store.valid_id(programa_id):
            abort(404)
        programa = catalog_store.get_programa_detalle(programa_id)
        if not programa:
            abort(404)
        try:
            pdf_diseno = read_pdf_field(request.files, "pdf_diseno", "diseño curricular")
            pdf_proyecto = read_pdf_field(request.files, "pdf_proyecto", "proyecto formativo")
            meta = {
                "equipo_curricular": request.form.get("equipo_curricular", "").strip(),
                "regional_centro": request.form.get("regional_centro", "").strip(),
                "fecha_elaboracion": request.form.get("fecha_elaboracion", "").strip(),
            }
            archive = catalog_tree.build_zip(programa, pdf_diseno, pdf_proyecto, meta)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("catalog_andamiaje", programa_id=programa_id))
        except Exception as exc:
            flash(f"No se pudo generar el andamiaje: {exc}", "error")
            return redirect(url_for("catalog_andamiaje", programa_id=programa_id))

        return send_file(
            archive,
            mimetype="application/zip",
            as_attachment=True,
            download_name=catalog_tree.zip_filename(programa),
        )

    @app.route("/programas/<programa_id>/editar", methods=["GET", "POST"])
    def catalog_edit(programa_id):
        if not catalog_store.valid_id(programa_id):
            abort(404)
        programa = catalog_store.get_programa(programa_id)
        if not programa:
            abort(404)
        if request.method == "POST":
            check_csrf(app)
            catalog_store.save_programa_basico(programa_id, catalog_programa_form(request.form))
            flash("Programa actualizado.", "success")
            return redirect(url_for("catalog_detail", programa_id=programa_id))
        return render_template("programas/editor.html", programa=programa)

    @app.route("/programas/<programa_id>/eliminar", methods=["POST"])
    def catalog_delete(programa_id):
        check_csrf(app)
        if catalog_store.valid_id(programa_id):
            catalog_store.delete_programa(programa_id)
        flash("Programa eliminado.", "success")
        return redirect(url_for("catalog_list"))

    @app.route("/programas/<programa_id>/competencias", methods=["POST"])
    def catalog_add_competencia(programa_id):
        check_csrf(app)
        catalog_store.add_competencia(programa_id, request.form)
        flash("Competencia agregada.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/editar", methods=["POST"])
    def catalog_update_competencia(programa_id, competencia_id):
        check_csrf(app)
        catalog_store.update_competencia(competencia_id, request.form)
        flash("Competencia actualizada.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/eliminar", methods=["POST"])
    def catalog_delete_competencia(programa_id, competencia_id):
        check_csrf(app)
        if catalog_store.valid_id(programa_id) and catalog_store.valid_id(competencia_id):
            catalog_store.delete_competencia(competencia_id)
            flash("Competencia eliminada.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/resultados", methods=["POST"])
    def catalog_add_resultado(programa_id, competencia_id):
        check_csrf(app)
        catalog_store.add_resultado(competencia_id, request.form)
        flash("Resultado agregado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/resultados/<resultado_id>/editar", methods=["POST"])
    def catalog_update_resultado(programa_id, competencia_id, resultado_id):
        check_csrf(app)
        catalog_store.update_resultado(resultado_id, request.form)
        flash("Resultado actualizado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/resultados/<resultado_id>/eliminar", methods=["POST"])
    def catalog_delete_resultado(programa_id, competencia_id, resultado_id):
        check_csrf(app)
        catalog_store.delete_resultado(resultado_id)
        flash("Resultado eliminado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/conocimientos", methods=["POST"])
    def catalog_add_conocimiento(programa_id, competencia_id):
        check_csrf(app)
        catalog_store.add_conocimiento(competencia_id, request.form)
        flash("Conocimiento agregado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/conocimientos/<conocimiento_id>/editar", methods=["POST"])
    def catalog_update_conocimiento(programa_id, competencia_id, conocimiento_id):
        check_csrf(app)
        catalog_store.update_conocimiento(conocimiento_id, request.form)
        flash("Conocimiento actualizado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/conocimientos/<conocimiento_id>/eliminar", methods=["POST"])
    def catalog_delete_conocimiento(programa_id, competencia_id, conocimiento_id):
        check_csrf(app)
        catalog_store.delete_conocimiento(conocimiento_id)
        flash("Conocimiento eliminado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/criterios", methods=["POST"])
    def catalog_add_criterio(programa_id, competencia_id):
        check_csrf(app)
        catalog_store.add_criterio(competencia_id, request.form)
        flash("Criterio agregado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/criterios/<criterio_id>/editar", methods=["POST"])
    def catalog_update_criterio(programa_id, competencia_id, criterio_id):
        check_csrf(app)
        catalog_store.update_criterio(criterio_id, request.form)
        flash("Criterio actualizado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/competencias/<competencia_id>/criterios/<criterio_id>/eliminar", methods=["POST"])
    def catalog_delete_criterio(programa_id, competencia_id, criterio_id):
        check_csrf(app)
        catalog_store.delete_criterio(criterio_id)
        flash("Criterio eliminado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/ambientes", methods=["POST"])
    def catalog_add_ambiente(programa_id):
        check_csrf(app)
        catalog_store.add_ambiente(programa_id, request.form)
        flash("Ambiente agregado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/ambientes/<ambiente_id>/editar", methods=["POST"])
    def catalog_update_ambiente(programa_id, ambiente_id):
        check_csrf(app)
        catalog_store.update_ambiente(ambiente_id, request.form)
        flash("Ambiente actualizado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/ambientes/<ambiente_id>/eliminar", methods=["POST"])
    def catalog_delete_ambiente(programa_id, ambiente_id):
        check_csrf(app)
        catalog_store.delete_ambiente(ambiente_id)
        flash("Ambiente eliminado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/materiales", methods=["POST"])
    def catalog_add_material(programa_id):
        check_csrf(app)
        catalog_store.add_material(programa_id, request.form)
        flash("Material agregado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/materiales/<material_id>/editar", methods=["POST"])
    def catalog_update_material(programa_id, material_id):
        check_csrf(app)
        catalog_store.update_material(material_id, request.form)
        flash("Material actualizado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))

    @app.route("/programas/<programa_id>/materiales/<material_id>/eliminar", methods=["POST"])
    def catalog_delete_material(programa_id, material_id):
        check_csrf(app)
        catalog_store.delete_material(material_id)
        flash("Material eliminado.", "success")
        return redirect(url_for("catalog_detail", programa_id=programa_id))
