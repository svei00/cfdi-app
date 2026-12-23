"""Regenera src/cfdi_app/reports/anual_snapshot.py desde leyes-mx.

    python scripts/generar_snapshot_anual.py [--leyes RUTA] [--comprobar]

--comprobar no escribe: avisa si la copia incluida ya no coincide (codigo 1).
leyes-mx solo se lee.
"""
import argparse
import datetime as dt
import os
import pprint
import sys

RAIZ_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ_REPO, "src"))

from cfdi_app.reports import (anual_fuentes, anual_parametros,  # noqa: E402
                              anual_reglas)

EJERCICIOS = (2025, 2026)
DESTINO = os.path.join(RAIZ_REPO, "src", "cfdi_app", "reports",
                       "anual_snapshot.py")


def construir(carpeta):
    ejercicios = {}
    for ejercicio in EJERCICIOS:
        datos, errores = anual_parametros.leer_ejercicio(carpeta, ejercicio)
        for error in errores:
            print(f"  aviso {ejercicio}: {error}")
        if not datos["tarifas"] or not datos["uma"]:
            raise SystemExit(f"Sin tarifa o UMA de {ejercicio}; no se genera.")
        ejercicios[ejercicio] = datos
    reglas, fallas = anual_parametros.leer_reglas(carpeta)
    if fallas:
        raise SystemExit("Anclas que no coinciden:\n  "
                         + "\n  ".join(fallas.values()))
    textos = []
    for relativa in (anual_reglas.ARCHIVO_LISR, anual_reglas.ARCHIVO_RLISR,
                     anual_reglas.ARCHIVO_CFF):
        cabeza = anual_fuentes.encabezado(carpeta, relativa)
        textos.append((relativa, cabeza.get("fecha", ""),
                       cabeza.get("descargado", ""),
                       anual_fuentes.huella(carpeta, relativa)[:12]))
    return {"ejercicios": ejercicios, "reglas": reglas, "textos": textos}


def main(argv=None):
    analizador = argparse.ArgumentParser(description=__doc__)
    analizador.add_argument("--leyes", help="carpeta de leyes-mx")
    analizador.add_argument("--comprobar", action="store_true")
    opciones = analizador.parse_args(argv)
    carpeta = anual_fuentes.localizar(opciones.leyes)
    if not carpeta:
        raise SystemExit("No se encontro leyes-mx.")
    datos = construir(carpeta)

    if opciones.comprobar:
        from cfdi_app.reports import anual_snapshot
        actual = {k: anual_snapshot.DATOS[k]
                  for k in ("ejercicios", "reglas", "textos")}
        if actual == datos:
            print("La copia incluida coincide con leyes-mx.")
            return 0
        print("La copia incluida NO coincide con leyes-mx; regenerar.")
        return 1

    datos["generado"] = dt.date.today().strftime("%d/%m/%Y")
    cuerpo = pprint.pformat(datos, width=79, sort_dicts=False)
    with open(DESTINO, "w", encoding="utf-8", newline="\n") as archivo:
        archivo.write(
            "# --- cfdi_app/reports/anual_snapshot.py ---\n"
            "# GENERADO por scripts/generar_snapshot_anual.py desde leyes-mx.\n"
            "# No editar a mano.\n"
            f"DATOS = {cuerpo}\n")
    print(f"Escrito {DESTINO}")
    print("Cifras de captura manual (sin texto en leyes-mx):")
    for manual in anual_reglas.MANUALES:
        print(f"  {manual.clave}: {manual.valor} ({manual.cita})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
