from flask import abort, render_template

from web.helpers import fpi_module_nav


FPI_ITEMS = {
    "ejecucion": {
        "label": "Ejecución",
        "items": {
            "reunion-inicio-trimestre": "Reunión de inicio de trimestre",
            "reuniones-equipo-ejecutor": "Reuniones de equipo ejecutor",
            "equipo-maquinaria": "Equipo y maquinaria",
            "horarios": "Horarios",
            "materiales-epp": "Materiales de Formación y EPP",
            "debido-proceso-novedades": "Debido Proceso y Novedades",
            "portafolio-instructor": "Portafolio del instructor",
        },
    },
    "evaluacion": {
        "label": "Evaluación",
        "items": {
            "juicios-evaluacion": "Juicios de Evaluación",
        },
    },
}


def register(app):
    @app.get("/fpi/<module>/<item>")
    def fpi_placeholder(module, item):
        mod = FPI_ITEMS.get(module)
        if not mod or item not in mod["items"]:
            abort(404)
        title = mod["items"][item]
        return render_template(
            "fpi_placeholder.html",
            title=title,
            module_key=module,
            module_label=mod["label"],
            item_key=item,
            fpi_nav=fpi_module_nav(module, item),
            fpi_active_module=module,
            fpi_active_item=item,
        )
