"""Declaracion anual: el libro, la cosecha de capturas, el servicio y el panel.

`test_excel_calcula_lo_mismo_que_el_motor` necesita Excel y pywin32; se omite
donde no esten.
"""
import gc
import os
import re

import openpyxl
import pytest

import anual_sintetico as sint
from cfdi_app import core
from cfdi_app.exporters import anual_exporter
from cfdi_app.reports import (anual_datos, anual_entradas, anual_motor,
                              anual_servicio)


@pytest.fixture(autouse=True)
def _sin_leyes_mx(tmp_path, monkeypatch):
    monkeypatch.setenv("CFDI_LEYES_MX", str(tmp_path / "no_hay"))


def capturas():
    entradas = anual_entradas.Entradas(sint.RFC, sint.EJERCICIO)
    entradas.escalares = {"an_Meta": 20000, "an_Plan": 5000, "an_PagProv": 100,
                          "an_AjRet": -50}
    entradas.tablas = {
        "intereses": [{"institucion": "Banco", "saldo": 100000, "dias": 365,
                       "nominal": 30000, "isr": 900}],
        "perdidas": [{"anio": 2024, "remanente": 1000, "factor": 1.05,
                      "confirmada": "Sí"}],
        "dividendos": [{"sociedad": "Acciones", "dividendo": 7000}],
        "otras": [{"descripcion": "Constancia", "rubro": "HIP",
                   "importe": 12000}],
    }
    entradas.manuales = [{"pago": "Bono", "fecha": "2026-12-28", "clave": "038",
                          "gravado": 8000, "isr": 2400}]
    return entradas


def paquete(entradas=None, registros=None, hoy=sint.HOY):
    datos = anual_datos.preparar(
        sint.lote() if registros is None else registros, sint.RFC,
        sint.EJERCICIO, hoy)
    entradas = entradas or anual_entradas.Entradas(sint.RFC, sint.EJERCICIO)
    return anual_exporter.PaqueteAnual(datos, entradas)


def escribir(tmp_path, anual, nombre="libro.xlsx"):
    destino = str(tmp_path / nombre)
    core.export_report(sint.resultado(), destino, rfc_sujeto=sint.RFC,
                       tipo_lote="Recibidas", anual=anual)
    return destino


def formulas(libro):
    for ws in libro.worksheets:
        if not ws.title.startswith("Anual"):
            continue
        for fila in ws.iter_rows():
            for c in fila:
                if isinstance(c.value, str) and c.value.startswith("="):
                    yield ws.title, c.coordinate, c.value


# --- Estructura --------------------------------------------------------------
def test_sin_la_casilla_el_reporte_sale_como_siempre(tmp_path):
    sin = openpyxl.load_workbook(escribir(tmp_path, None, "sin.xlsx"))
    con = openpyxl.load_workbook(escribir(tmp_path, paquete(), "con.xlsx"))
    assert not [h for h in sin.sheetnames if h.startswith("Anual")]
    assert con.sheetnames == sin.sheetnames + list(anual_exporter.HOJAS)
    for hoja in sin.sheetnames:            # las hojas de siempre no se tocan
        assert ([[c.value for c in f] for f in sin[hoja].iter_rows()]
                == [[c.value for c in f] for f in con[hoja].iter_rows()])


def test_todo_nombre_usado_en_formulas_existe(tmp_path):
    libro = openpyxl.load_workbook(escribir(tmp_path, paquete(capturas())))
    definidos = set(libro.defined_names)
    usados = {}
    for hoja, ref, formula in formulas(libro):
        sin_texto = re.sub(r'"[^"]*"', '""', formula)
        for nombre in re.findall(r"\ban(?:in)?_\w+", sin_texto):
            usados.setdefault(nombre, f"{hoja}!{ref}")
    faltan = {n: d for n, d in usados.items() if n not in definidos}
    assert not faltan
    assert not [f for f in formulas(libro) if "#REF" in f[2]]


def test_sin_deducciones_ni_pagos_pendientes_tambien_se_escribe(tmp_path):
    registros = sint.quincenas(sint.HOY.replace(day=31))
    anual = paquete(registros=registros, hoy=sint.HOY.replace(year=2027, month=3))
    destino = str(tmp_path / "cerrado.xlsx")
    core.export_report(sint.resultado(registros), destino, rfc_sujeto=sint.RFC,
                       tipo_lote="Recibidas", anual=anual)
    assert "Anual" in openpyxl.load_workbook(destino).sheetnames


# --- Capturas que sobreviven -------------------------------------------------
def test_la_cosecha_recupera_lo_capturado(tmp_path):
    originales = capturas()
    destino = escribir(tmp_path, paquete(originales))
    hallado = anual_entradas.cosechar(destino, sint.RFC, sint.EJERCICIO)
    assert hallado["escalares"]["an_Meta"] == 20000
    assert hallado["escalares"]["an_PagProv"] == 100
    for tabla, filas in originales.tablas.items():
        assert hallado["tablas"][tabla] == filas
    assert hallado["manuales"] == originales.manuales


def test_lo_tecleado_en_excel_pasa_al_siguiente_reporte(tmp_path):
    destino = escribir(tmp_path, paquete())
    libro = openpyxl.load_workbook(destino)
    libro["Anual PPR"]["B10"] = 15000
    ded = libro["Anual Deducciones"]
    columnas = {c.value: c.column for c in ded[10]}
    ded.cell(row=11, column=columnas["¿Deducible?"], value="No")
    clave = ded.cell(row=11, column=columnas["Clave"]).value
    libro.save(destino)

    entradas = anual_entradas.reunir(sint.RFC, sint.EJERCICIO, destino)
    assert entradas.escalares["an_Meta"] == 15000
    assert entradas.deducciones[clave] == {"deducible": "No"}

    # Borrar la captura en el libro tambien la borra.
    libro = openpyxl.load_workbook(destino)
    libro["Anual PPR"]["B10"] = None
    libro.save(destino)
    anual_entradas.guardar(entradas)
    assert "an_Meta" not in anual_entradas.reunir(
        sint.RFC, sint.EJERCICIO, destino).escalares


def test_no_cosecha_el_libro_de_otro_contribuyente(tmp_path):
    destino = escribir(tmp_path, paquete(capturas()))
    assert anual_entradas.cosechar(destino, "OTRO800101AAA", 2026) is None
    assert anual_entradas.cosechar(destino, sint.RFC, 2025) is None


# --- Servicio ----------------------------------------------------------------
def boveda(tmp_path, rfc=sint.RFC, anio="2026"):
    carpeta = tmp_path / "boveda" / rfc / "Recibidas" / anio / "01"
    carpeta.mkdir(parents=True)
    (carpeta / "uno.xml").write_text("<x/>", encoding="utf-8")
    return str(tmp_path / "boveda")


def test_servicio_genera_y_recuerda_las_capturas(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "process_paths",
                        lambda carpetas, **_: sint.resultado()
                        if any("2026" in c for c in carpetas)
                        else core.ProcessResult())
    raiz = boveda(tmp_path)
    destino = str(tmp_path / "anual.xlsx")
    r = anual_servicio.generar(sint.RFC, 2026, destino, vault_root=raiz,
                               hoy=sint.HOY)
    assert r.ok, r.mensaje
    assert r.resumen
    assert anual_entradas.cargar(sint.RFC, 2026).ultimo_libro == destino


def test_servicio_explica_cuando_no_hay_datos(tmp_path):
    r = anual_servicio.generar(sint.RFC, 2024, str(tmp_path / "x.xlsx"),
                               vault_root=boveda(tmp_path), hoy=sint.HOY)
    assert not r.ok and "2024" in r.mensaje
    assert not os.path.exists(tmp_path / "x.xlsx")


# --- Panel -------------------------------------------------------------------
def test_panel_lista_clientes_y_marca_por_defecto_apagado(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from cfdi_app import settings
    from cfdi_app.ui.reporte_ejercicio_panel import ReporteEjercicioPanel

    app = QApplication.instance() or QApplication([])
    raiz = boveda(tmp_path)
    boveda_moral = tmp_path / "boveda" / "ABC900101AAA" / "Recibidas" / "2026" / "01"
    boveda_moral.mkdir(parents=True)
    (boveda_moral / "uno.xml").write_text("<x/>", encoding="utf-8")
    monkeypatch.setattr(settings, "get_vault_root", lambda: raiz)
    panel = ReporteEjercicioPanel()
    panel.recargar()
    assert panel.cliente_combo.count() == 2
    assert not panel.anual_check.isChecked()
    panel.cliente_combo.setCurrentIndex(panel.cliente_combo.findData("ABC900101AAA"))
    assert not panel.anual_check.isEnabled()
    panel.cliente_combo.setCurrentIndex(panel.cliente_combo.findData(sint.RFC))
    assert panel.anual_check.isEnabled()
    assert panel.ejercicio_combo.currentData() == 2026
    assert panel.ruta_sugerida().endswith(f"{sint.RFC}_Recibidas_2026.xlsx")
    panel.anual_check.setChecked(True)
    assert panel.ruta_sugerida().endswith(f"{sint.RFC}_Anual_2026.xlsx")
    panel.deleteLater()
    app.processEvents()


# --- Excel de verdad ---------------------------------------------------------
_NOMBRES = (
    "an_Sueldos", "an_Exento", "an_SueldoAcum", "an_RealTot", "an_PerdTot",
    "an_IntAcum", "an_DivAcum", "an_Acum", "an_IngTotal", "an_DedPPR",
    "an_DedPers", "an_GastoFact", "an_PorRevisar", "an_TopePPR", "an_Base",
    "an_ISR", "an_RetSue", "an_Acred", "an_Neto", "an_EspPPR", "an_Esp185",
    "an_Nec", "an_RecPPR", "an_Rec185", "an_Falta", "an_FavorMaxPPR",
)


def _excel():
    cliente = pytest.importorskip("win32com.client")
    try:
        return cliente.DispatchEx("Excel.Application")
    except Exception as error:  # sin Excel instalado
        pytest.skip(f"Excel no disponible: {error}")


@pytest.mark.parametrize("con_capturas", [False, True])
def test_excel_calcula_lo_mismo_que_el_motor(tmp_path, con_capturas):
    entradas = capturas() if con_capturas else None
    anual = paquete(entradas)
    destino = escribir(tmp_path, anual)
    esperado = anual_motor.calcular(anual.datos, anual.entradas)
    excel = _excel()
    try:
        excel.Visible = False
        excel.DisplayAlerts = False
        libro = excel.Workbooks.Open(destino, 0, True)
        excel.CalculateFull()
        errores = []
        for hoja in libro.Worksheets:
            if not hoja.Name.startswith("Anual"):
                continue
            try:
                rango = hoja.UsedRange.SpecialCells(-4123, 16)
                errores += [f"{hoja.Name}!{c.Address} {c.Formula[:90]}"
                            for c in rango]
            except Exception:  # SpecialCells falla cuando no hay errores
                pass
        assert not errores
        obtenido = {n: libro.Names(n).RefersToRange.Value for n in _NOMBRES}
        libro.Close(False)
    finally:
        libro = hoja = rango = None      # soltar COM antes de cerrar Excel
        gc.collect()
        excel.Quit()
    distintos = {n: (obtenido[n], esperado[n]) for n in _NOMBRES
                 if abs(obtenido[n] - esperado[n]) > 0.011}
    assert not distintos


def test_lo_capturado_y_guardado_por_excel_se_recupera(tmp_path):
    """El camino real: teclear en Excel, guardar y volver a generar."""
    destino = escribir(tmp_path, paquete())
    excel = _excel()
    try:
        excel.Visible = False
        excel.DisplayAlerts = False
        libro = excel.Workbooks.Open(destino)
        libro.Names("anin_Meta").RefersToRange.Value = 12500
        fila = libro.Names("anin_Intereses").RefersToRange.Rows(2)
        fila.Cells(1, 1).Value = "Banco"
        fila.Cells(1, 4).Value = 2500
        manual = libro.Names("anin_Manuales").RefersToRange.Rows(2)
        manual.Cells(1, 1).Value = "Bono"
        manual.Cells(1, 2).Formula = "=DATE(2026,12,30)"
        manual.Cells(1, 4).Value = 1000
        excel.CalculateFull()
        # Con fecha posterior al ultimo recibo no se marca como doble.
        dobles = [c for c in libro.Worksheets("Anual Cálculo").UsedRange.Columns(2).Cells
                  if str(c.Value).startswith("Pagos que agregaste")]
        estado = dobles[0].Offset(1, 5).Value
        libro.Save()
        libro.Close(False)
    finally:
        libro = fila = manual = dobles = None
        gc.collect()
        excel.Quit()
    assert estado == "OK"
    entradas = anual_entradas.reunir(sint.RFC, sint.EJERCICIO, destino)
    assert entradas.escalares["an_Meta"] == 12500
    assert entradas.tablas["intereses"] == [{"institucion": "Banco",
                                             "nominal": 2500}]
    assert entradas.manuales == [{"pago": "Bono", "fecha": "2026-12-30",
                                  "gravado": 1000}]
