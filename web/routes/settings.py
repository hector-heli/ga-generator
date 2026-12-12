from flask import flash, redirect, render_template, request, url_for

from config import public_config, save_config

from web.helpers import check_csrf


def register(app):
    @app.route("/configuracion", methods=["GET", "POST"])
    def settings():
        if request.method == "POST":
            check_csrf(app)
            update = {
                "enabled": bool(request.form.get("llm_enabled")),
                "base_url": (request.form.get("base_url") or "").strip(),
                "model": (request.form.get("model") or "").strip(),
            }
            api_key = (request.form.get("api_key") or "").strip()
            if api_key and api_key != "***":
                update["api_key"] = api_key
            save_config({"llm": update})
            flash("Configuración de IA guardada.", "ok")
            return redirect(url_for("settings"), code=303)
        return render_template(
            "configuracion.html",
            app_config=public_config(),
            active="configuracion",
        )

    @app.post("/configuracion/probar")
    def settings_test():
        check_csrf(app)
        from services import llm

        if not llm.available():
            flash("La IA está deshabilitada o no tiene API key configurada.", "err")
            return redirect(url_for("settings"), code=303)
        try:
            reply = llm.chat(
                [{"role": "user", "content": "Responde únicamente con la palabra OK."}],
                temperature=0,
                timeout=20,
            )
        except Exception as exc:
            flash(f"No se pudo conectar con la IA: {exc}", "err")
            return redirect(url_for("settings"), code=303)
        flash(f"Conexión correcta. Respuesta: {str(reply)[:120]}", "ok")
        return redirect(url_for("settings"), code=303)
