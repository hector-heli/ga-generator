import uuid

from flask import abort, flash, redirect, render_template, request, url_for

from config import TEMP_DIR
from services import catalog_store

from web.helpers import check_csrf, load_preview, match_result, project_form, save_preview


def register(app):
    @app.route("/proyectos")
    def project_list():
        query = request.args.get("q", "").strip()
        programa_id = request.args.get("programa_id", "").strip()
        return render_template(
            "proyectos/lista.html",
            proyectos=catalog_store.list_proyectos(query, programa_id),
            programas=catalog_store.list_programas(),
            query=query,
            programa_id=programa_id,
        )

    @app.route("/proyectos/nuevo", methods=["GET", "POST"])
    def project_new():
        programas = catalog_store.list_programas()
        if request.method == "POST":
            check_csrf(app)
            data = project_form(request.form)
            if not data.get("programa_id") or not catalog_store.get_programa(data["programa_id"]):
                flash("Seleccione un programa de formación válido.", "error")
                return render_template("proyectos/editor.html", proyecto=data, programas=programas)
            pid = catalog_store.create_proyecto(data)
            flash("Proyecto formativo creado.", "success")
            return redirect(url_for("project_detail", proyecto_id=pid))
        return render_template("proyectos/editor.html", proyecto=None, programas=programas)

    @app.route("/proyectos/importar", methods=["GET", "POST"])
    def project_import():
        programas = catalog_store.list_programas()
        if request.method == "POST":
            check_csrf(app)
            step = request.form.get("step", "preview")
            if step == "save":
                parsed = load_preview(request.form.get("preview_token", ""), "project")
                if not parsed:
                    flash("La vista previa expiró o es inválida. Vuelva a analizar el PDF.", "error")
                    return redirect(url_for("project_import"))
                programa_id = request.form.get("programa_id", "").strip()
                if not programa_id:
                    prog = catalog_store.find_programa(parsed.get("proyecto", {}).get("programa_codigo", ""), parsed.get("proyecto", {}).get("programa_version", ""))
                    programa_id = prog["id"] if prog else ""
                if not programa_id or not catalog_store.get_programa(programa_id):
                    flash("Seleccione el programa de formación al que pertenece el proyecto.", "error")
                    token = save_preview(parsed, "project")
                    return render_template("proyectos/importar.html", preview=parsed, preview_token=token, programas=programas)
                data = dict(parsed.get("proyecto") or {})
                data["programa_id"] = programa_id
                data["fuente"] = request.form.get("fuente", "").strip() or "Importado desde PDF"
                pid = catalog_store.create_proyecto(data)
                results = catalog_store.get_programa_resultados(programa_id)
                linked = 0
                for fase in parsed.get("fases") or []:
                    fid = catalog_store.add_fase(pid, {"nombre": fase.get("nombre", ""), "productos": fase.get("productos", "")})
                    for act in fase.get("actividades") or []:
                        aid = catalog_store.add_actividad(fid, {"nombre": act.get("nombre", ""), "descripcion": act.get("descripcion", "")})
                        rid = match_result(results, act.get("rae_codigo") or act.get("codigo"), act.get("nombre"))
                        if rid:
                            catalog_store.set_actividad_resultados(aid, [rid])
                            linked += 1
                flash(f"Proyecto importado con {linked} actividades vinculadas a RAE del catálogo.", "success")
                return redirect(url_for("project_detail", proyecto_id=pid))
            file = request.files.get("file")
            if not file or not file.filename:
                flash("Seleccione un archivo PDF.", "error")
                return redirect(url_for("project_import"))
            if not file.filename.lower().endswith(".pdf"):
                flash("Solo se admite importación desde PDF.", "error")
                return redirect(url_for("project_import"))
            tmp_path = TEMP_DIR / f"{uuid.uuid4().hex}.pdf"
            file.save(tmp_path)
            try:
                import sys
                project_importer = getattr(sys.modules.get('app'), 'project_importer', None)
                if project_importer is None:
                    from services import project_importer as project_importer
                parsed = project_importer.parse_project_pdf(tmp_path)
            except Exception as exc:
                flash(f"No se pudo analizar el PDF: {exc}", "error")
                return redirect(url_for("project_import"))
            finally:
                try:
                    tmp_path.unlink()
                except Exception:
                    pass
            matched = catalog_store.find_programa(parsed.get("proyecto", {}).get("programa_codigo", ""), parsed.get("proyecto", {}).get("programa_version", ""))
            token = save_preview(parsed, "project")
            return render_template("proyectos/importar.html", preview=parsed, preview_token=token, programas=programas, matched=matched)
        return render_template("proyectos/importar.html", programas=programas)

    @app.route("/proyectos/<proyecto_id>")
    def project_detail(proyecto_id):
        proyecto = catalog_store.get_proyecto_detalle(proyecto_id)
        if not proyecto:
            abort(404)
        programa = catalog_store.get_programa(proyecto["programa_id"])
        resultados = catalog_store.get_programa_resultados(proyecto["programa_id"])
        return render_template("proyectos/detalle.html", proyecto=proyecto, programa=programa, resultados=resultados)

    @app.route("/proyectos/<proyecto_id>/editar", methods=["GET", "POST"])
    def project_edit(proyecto_id):
        proyecto = catalog_store.get_proyecto(proyecto_id)
        if not proyecto:
            abort(404)
        programas = catalog_store.list_programas()
        if request.method == "POST":
            check_csrf(app)
            catalog_store.update_proyecto(proyecto_id, project_form(request.form))
            flash("Proyecto actualizado.", "success")
            return redirect(url_for("project_detail", proyecto_id=proyecto_id))
        return render_template("proyectos/editor.html", proyecto=proyecto, programas=programas)

    @app.route("/proyectos/<proyecto_id>/eliminar", methods=["POST"])
    def project_delete(proyecto_id):
        check_csrf(app)
        catalog_store.delete_proyecto(proyecto_id)
        flash("Proyecto eliminado.", "success")
        return redirect(url_for("project_list"))

    @app.route("/proyectos/<proyecto_id>/fases", methods=["POST"])
    def project_add_fase(proyecto_id):
        check_csrf(app)
        catalog_store.add_fase(proyecto_id, request.form)
        flash("Fase agregada.", "success")
        return redirect(url_for("project_detail", proyecto_id=proyecto_id))

    @app.route("/proyectos/<proyecto_id>/fases/<fase_id>/editar", methods=["POST"])
    def project_update_fase(proyecto_id, fase_id):
        check_csrf(app)
        catalog_store.update_fase(fase_id, request.form)
        flash("Fase actualizada.", "success")
        return redirect(url_for("project_detail", proyecto_id=proyecto_id))

    @app.route("/proyectos/<proyecto_id>/fases/<fase_id>/eliminar", methods=["POST"])
    def project_delete_fase(proyecto_id, fase_id):
        check_csrf(app)
        catalog_store.delete_fase(fase_id)
        flash("Fase eliminada.", "success")
        return redirect(url_for("project_detail", proyecto_id=proyecto_id))

    @app.route("/proyectos/<proyecto_id>/fases/<fase_id>/actividades", methods=["POST"])
    def project_add_actividad(proyecto_id, fase_id):
        check_csrf(app)
        catalog_store.add_actividad(fase_id, request.form)
        flash("Actividad agregada.", "success")
        return redirect(url_for("project_detail", proyecto_id=proyecto_id))

    @app.route("/proyectos/<proyecto_id>/actividades/<actividad_id>/editar", methods=["POST"])
    def project_update_actividad(proyecto_id, actividad_id):
        check_csrf(app)
        catalog_store.update_actividad(actividad_id, request.form)
        flash("Actividad actualizada.", "success")
        return redirect(url_for("project_detail", proyecto_id=proyecto_id))

    @app.route("/proyectos/<proyecto_id>/actividades/<actividad_id>/eliminar", methods=["POST"])
    def project_delete_actividad(proyecto_id, actividad_id):
        check_csrf(app)
        catalog_store.delete_actividad(actividad_id)
        flash("Actividad eliminada.", "success")
        return redirect(url_for("project_detail", proyecto_id=proyecto_id))

    @app.route("/proyectos/<proyecto_id>/actividades/<actividad_id>/resultados", methods=["POST"])
    def project_set_resultados(proyecto_id, actividad_id):
        check_csrf(app)
        catalog_store.set_actividad_resultados(actividad_id, request.form.getlist("resultado_id"))
        flash("Resultados de la actividad actualizados.", "success")
        return redirect(url_for("project_detail", proyecto_id=proyecto_id))
