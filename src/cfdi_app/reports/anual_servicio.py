# --- cfdi_app/reports/anual_servicio.py ---
"""Reporte de un ejercicio completo desde la boveda, con o sin declaracion anual.

No descarga nada: trabaja con los XML que ya estan en la boveda. Lo usan el
panel de Reportes y la linea de comandos:

    python -m cfdi_app.reports.anual_servicio --rfc XXXX000000XXX \
        --ejercicio 2026 --salida reporte.xlsx
"""
import argparse
import datetime as _dt
import logging
import os
from dataclasses import dataclass, field

from cfdi_app import core, sat_status, settings, vault
from cfdi_app.reports import (anual_datos, anual_entradas, anual_motor,
                              anual_parametros, anual_pendientes)

logger = logging.getLogger(__name__)

_TIPO = "Recibidas"


@dataclass
class ResultadoGeneracion:
    ok: bool
    ruta: str = ""
    mensaje: str = ""
    avisos: list = field(default_factory=list)
    resumen: str = ""


def ejercicios_disponibles(rfc, vault_root=None):
    """Años con comprobantes recibidos, del mas reciente al mas antiguo."""
    fuente = vault.FolderVaultSource(vault_root or settings.get_vault_root())
    return sorted((int(a) for a in fuente.years(rfc, _TIPO, solo_con_datos=True)),
                  reverse=True)


def nombre_sugerido(rfc, ejercicio, incluir_anual):
    return f"{rfc}_{'Anual' if incluir_anual else _TIPO}_{ejercicio}.xlsx"


def _leer(carpetas, on_log, on_progress):
    if not carpetas:
        return core.ProcessResult()
    return core.process_paths(carpetas, on_log=on_log, on_progress=on_progress)


def _pagado_en(registro, ejercicio):
    """¿El recibo o REP de enero siguiente se pago dentro del ejercicio?"""
    if registro.get("CFDI_Type") == "Nomina":
        return str(registro.get("Fecha Pago") or "").startswith(str(ejercicio))
    if registro.get("CFDI_Type") == "Pago":
        return str(registro.get("FechaPago") or "")[6:10] == str(ejercicio)
    return False


def _sumar_enero(result, extra, ejercicio):
    for lista in ("all_parsed_data", "nomina_data", "pagos_data"):
        getattr(result, lista).extend(
            r for r in getattr(extra, lista) if _pagado_en(r, ejercicio))
    result.source_folders.extend(extra.source_folders)


def _estatus_sat(result, on_log):
    """Como al cargar en la app. Sin red nunca aborta el reporte."""
    registros = (list(result.invoice_data) + list(result.nomina_data)
                 + list(result.pagos_data))
    try:
        cache = sat_status.StatusCache(os.path.join(
            core.BASE_APP_DIR, sat_status_archivo()))
        if settings.get_verificar_sat_al_cargar():
            if on_log:
                on_log("Verificando el estatus de los CFDI en el SAT...")
            sat_status.verify_records(registros, cache)
        else:
            sat_status.apply_cached_status(registros, cache)
    except Exception:
        logger.exception("No se pudo verificar el estatus SAT")


def sat_status_archivo():
    from cfdi_app.ui.status_worker import CACHE_FILE_NAME
    return CACHE_FILE_NAME


def _resultado_en_palabras(datos, entradas):
    res = anual_motor.calcular(datos, entradas)
    neto = res["an_Neto"]
    if abs(neto) < 1:
        return "Queda en ceros."
    peso = anual_motor.peso_fiscal(abs(neto))
    return (f"{'A pagar' if neto > 0 else 'Saldo a favor'}: ${peso:,.0f} "
            "(antes de capturar lo que no viene en los CFDI).")


def generar(rfc, ejercicio, destino, incluir_anual=True, vault_root=None,
            hoy=None, on_log=None, on_progress=None):
    """Genera el Excel del ejercicio. Devuelve ResultadoGeneracion."""
    rfc = str(rfc or "").upper()
    hoy = hoy or _dt.date.today()
    fuente = vault.FolderVaultSource(vault_root or settings.get_vault_root())
    carpetas = fuente.folders_for(rfc, _TIPO, str(ejercicio))
    if not carpetas:
        return ResultadoGeneracion(
            False, mensaje=f"No hay comprobantes recibidos de {ejercicio} para "
            f"{rfc} en la bóveda.")
    result = _leer(carpetas, on_log, on_progress)
    _sumar_enero(result, _leer(fuente.folders_for(
        rfc, _TIPO, str(ejercicio + 1), "01"), on_log, None), ejercicio)
    if not result.has_data:
        return ResultadoGeneracion(False, mensaje="No se pudo leer ningún CFDI.")
    _estatus_sat(result, on_log)

    paquete, resumen, avisos = None, "", []
    if incluir_anual:
        razon = anual_datos.validar_lote(result.all_parsed_data, rfc, ejercicio)
        if razon:
            return ResultadoGeneracion(False, mensaje=razon)
        previo = _leer(fuente.folders_for(rfc, _TIPO, str(ejercicio - 1), "12"),
                       on_log, None)

    # Lo capturado en el libro anterior se guarda ANTES de sobreescribirlo.
    entradas = anual_entradas.reunir(rfc, ejercicio, destino)
    if incluir_anual or os.path.isfile(anual_entradas.ruta(rfc, ejercicio)):
        anual_entradas.guardar(entradas)

    if incluir_anual:
        from cfdi_app.exporters.anual_exporter import PaqueteAnual
        try:
            datos = anual_datos.preparar(
                result.all_parsed_data, rfc, ejercicio, hoy,
                parsed_anterior=previo.all_parsed_data)
        except anual_parametros.ParametroNoPublicado as error:
            return ResultadoGeneracion(False, mensaje=error.args[0])
        anterior = anual_entradas.cargar(rfc, ejercicio - 1)
        paquete = PaqueteAnual(datos, entradas, {
            "escalares": anterior.escalares, "tablas": anterior.tablas})
        resumen = _resultado_en_palabras(datos, entradas)
        avisos = list(datos.avisos) + anual_pendientes.avisos(datos, entradas)

    try:
        core.export_report(result, destino, rfc_sujeto=rfc, tipo_lote=_TIPO,
                           anual=paquete)
    except PermissionError:
        return ResultadoGeneracion(
            False, mensaje="Cierra el archivo en Excel y vuelve a generar.")
    if incluir_anual:
        entradas.ultimo_libro = os.path.abspath(destino)
        anual_entradas.guardar(entradas)
    return ResultadoGeneracion(True, ruta=destino, mensaje="Reporte generado.",
                               avisos=avisos, resumen=resumen)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rfc", required=True)
    parser.add_argument("--ejercicio", type=int, required=True)
    parser.add_argument("--salida", required=True)
    parser.add_argument("--hoy", type=_dt.date.fromisoformat)
    parser.add_argument("--sin-anual", action="store_true")
    args = parser.parse_args(argv)
    r = generar(args.rfc, args.ejercicio, args.salida,
                incluir_anual=not args.sin_anual, hoy=args.hoy)
    print(r.mensaje)
    if r.resumen:
        print(r.resumen)
    for aviso in r.avisos:
        print(" -", aviso)
    return 0 if r.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
