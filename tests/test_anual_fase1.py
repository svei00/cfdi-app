"""Fase 1: seguro medico por concepto, notas de credito, clave 999, subsidio.

Los comprobantes son inventados (ver anual_sintetico).
"""
from xml.etree import ElementTree

import openpyxl
import pytest

import anual_sintetico as sint
from cfdi_app import core
from cfdi_app.exporters import anual_exporter
from cfdi_app.parsers import xml_parser_40
from cfdi_app.reports import (anual_datos, anual_entradas, anual_gmm,
                              anual_motor, anual_pendientes)


@pytest.fixture(autouse=True)
def _sin_leyes_mx(tmp_path, monkeypatch):
    monkeypatch.setenv("CFDI_LEYES_MX", str(tmp_path / "no_hay"))


def poliza(n, conceptos, **campos):
    total = round(sum(importe * 1.16 for _d, importe in conceptos), 2)
    cfdi = sint.factura(n, total, "D07", "Seguro de gastos médicos",
                        clave="84131602", emisor="ASEGURADORA DE PRUEBA",
                        **campos)
    cfdi["ConceptosDetalle"] = [
        {"ClaveProdServ": "84131602", "Descripcion": descripcion,
         "Importe": importe, "Descuento": 0,
         "Impuestos": {"Traslados": [
             {"Impuesto": "002", "Importe": round(importe * .16, 2)}]}}
        for descripcion, importe in conceptos]
    cfdi["Conceptos"] = " | ".join(d for d, _i in conceptos)
    return cfdi


TRES = (("Prima de gastos médicos", 1000.0), ("Recargos de prima", 100.0),
        ("Derechos de póliza", 200.0))


def consulta(n, total=2000.0):
    return sint.factura(n, total, "D01", "Consulta médica")


def nota(n, total, relacionado=""):
    return sint.factura(n, total, "D01", "Devolución de consulta",
                        tipo="NotaCredito", relacionado=relacionado,
                        tipo_relacion="01" if relacionado else "")


def con_999(registros, concepto="Bono de prueba", importe=9000.0):
    registros[0]["OtrosPagosDetalle"] = [
        {"TipoOtroPago": "999", "Concepto": concepto, "Importe": str(importe)}]
    return registros


def preparar(registros):
    return anual_datos.preparar(registros, sint.RFC, sint.EJERCICIO, sint.HOY)


def vacias(**campos):
    entradas = anual_entradas.Entradas(sint.RFC, sint.EJERCICIO)
    for nombre, valor in campos.items():
        setattr(entradas, nombre, valor)
    return entradas


def calcular(registros, **capturas):
    return anual_motor.calcular(preparar(registros), vacias(**capturas))


# --- Seguro de gastos medicos ------------------------------------------------
def test_de_la_poliza_solo_entra_la_prima_con_su_iva():
    datos = preparar(sint.quincenas() + [poliza(300, TRES)])
    fila = next(f for f in datos.deducciones if f.uuid == sint.uuid(300))
    assert (fila.propuesta, fila.gmm.deducible, fila.gmm.excluido) == (
        "Sí", 1160.0, 348.0)
    r = anual_motor.calcular(datos, vacias())
    assert r.rubros["GMM"][1] == pytest.approx(1160)


def test_poliza_de_un_solo_concepto_queda_por_revisar():
    datos = preparar(sint.quincenas() + [poliza(301, TRES[:1])])
    fila = next(f for f in datos.deducciones if f.uuid == sint.uuid(301))
    assert fila.propuesta == "Revisar"


def test_poliza_pagada_a_medias_entra_en_proporcion():
    registros = sint.quincenas() + [
        poliza(302, TRES, metodo="PPD"), sint.pago(900, 302, 754.0)]
    assert calcular(registros).rubros["GMM"][1] == pytest.approx(580)


def test_el_iva_se_lee_de_un_xml_de_verdad(tmp_path):
    """Contra el lector real, no contra un diccionario armado a mano."""
    conceptos = "".join(
        f'<cfdi:Concepto ClaveProdServ="84131602" Cantidad="1" '
        f'ClaveUnidad="E48" Descripcion="{texto}" ValorUnitario="{importe}" '
        f'Importe="{importe}" ObjetoImp="02"><cfdi:Impuestos><cfdi:Traslados>'
        f'<cfdi:Traslado Base="{importe}" Impuesto="002" TipoFactor="Tasa" '
        f'TasaOCuota="0.160000" Importe="{importe * .16:.2f}"/>'
        f'</cfdi:Traslados></cfdi:Impuestos></cfdi:Concepto>'
        for texto, importe in TRES)
    xml = tmp_path / "poliza.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" '
        'Version="4.0" SubTotal="1300" Total="1508" Moneda="MXN" '
        'TipoDeComprobante="I" Fecha="2025-03-01T10:00:00">'
        f'<cfdi:Conceptos>{conceptos}</cfdi:Conceptos></cfdi:Comprobante>',
        encoding="utf-8")
    raiz = ElementTree.parse(xml).getroot()
    detalle = xml_parser_40._extract_conceptos_detalle(
        raiz, {"cfdi": "http://www.sat.gob.mx/cfd/4",
               "iedu": "http://www.sat.gob.mx/iedu"})
    desglose = anual_gmm.desglosar({"ConceptosDetalle": detalle},
                                   anual_datos.normalizar)
    assert (desglose.total, desglose.deducible, desglose.excluido) == (
        1508.0, 1160.0, 348.0)


# --- Notas de credito --------------------------------------------------------
def test_nota_ligada_resta_a_su_factura():
    registros = sint.quincenas() + [consulta(310),
                                    nota(311, 500.0, sint.uuid(310))]
    assert calcular(registros).rubros["MED"][1] == pytest.approx(1500)


def test_dos_notas_no_dejan_la_factura_en_negativo():
    registros = sint.quincenas() + [
        consulta(310), consulta(312),
        nota(311, 1500.0, sint.uuid(310)), nota(313, 1500.0, sint.uuid(310))]
    assert calcular(registros).rubros["MED"][1] == pytest.approx(2000)


def test_nota_sin_relacion_se_revisa_y_muestra_su_efecto():
    datos = preparar(sint.quincenas() + [consulta(310), nota(314, 500.0)])
    fila = next(f for f in datos.deducciones if f.uuid == sint.uuid(314))
    assert (fila.propuesta, fila.pagado) == ("Revisar", -500)
    r = anual_motor.calcular(datos, vacias())
    assert r.rubros["MED"][1] == pytest.approx(2000)    # no se resta sola
    efecto = anual_motor.efecto_en_saldo(
        datos, vacias(), deducciones={fila.clave: {"deducible": "Sí"}})
    assert efecto > 0
    assert anual_pendientes.avisos(datos, vacias())


# --- Otros pagos 999 ---------------------------------------------------------
def test_el_999_no_se_acumula_solo():
    datos = preparar(con_999(sint.quincenas()))
    assert [o.propuesta for o in datos.otros999] == ["Revisar"]
    sin = calcular(sint.quincenas())
    assert calcular(con_999(sint.quincenas()))["an_Base"] == sin["an_Base"]


def test_el_999_acumulable_sube_ingreso_y_base():
    datos = preparar(con_999(sint.quincenas()))
    decision = {datos.otros999[0].llave: {"decision": "Acumulable"}}
    antes = anual_motor.calcular(datos, vacias())
    despues = anual_motor.calcular(datos, vacias(otros999=decision))
    assert despues["an_Acum"] == pytest.approx(antes["an_Acum"] + 9000)
    assert despues["an_Base"] > antes["an_Base"]
    assert anual_pendientes.avisos(datos, vacias(otros999=decision)) == []


def test_ajuste_al_neto_de_centavos_se_excluye():
    datos = preparar(con_999(sint.quincenas(), "Ajuste al neto", 0.14))
    assert [o.propuesta for o in datos.otros999] == ["No"]


# --- Subsidio ----------------------------------------------------------------
def test_subsidio_de_los_cfdi_y_captura_que_lo_sustituye():
    registros = sint.quincenas()
    registros[0]["OtrosPagosDetalle"] = [
        {"TipoOtroPago": "002", "Concepto": "Subsidio", "Importe": "0",
         "SubsidioCausado": "7.50"}]
    base = calcular(sint.quincenas())
    assert calcular(registros)["an_Neto"] == pytest.approx(
        base["an_Neto"] - 7.5)
    capturado = calcular(registros, escalares={"an_SubsidioCap": 13})
    assert capturado["an_Neto"] == pytest.approx(base["an_Neto"] - 13)


# --- Control de integridad ---------------------------------------------------
def test_cada_factura_tiene_destino():
    registros = sint.lote() + [nota(314, 500.0), consulta(310)]
    datos = preparar(registros)
    uuids = {str(r["UUID"]).upper() for r in registros
             if r["CFDI_Type"] == "Invoice"}
    assert {d[0] for d in datos.destinos} == uuids
    en_tabla = {f.uuid for f in datos.deducciones}
    assert all(uuid in en_tabla or motivo
               for uuid, _e, _t, motivo in datos.destinos)


# --- El libro: Excel calcula lo mismo que el motor ---------------------------
def _lote_completo():
    registros = con_999(sint.lote()) + [
        poliza(300, TRES), consulta(310), nota(311, 500.0, sint.uuid(310)),
        nota(314, 500.0)]
    return registros


def _libro(tmp_path, registros, entradas):
    datos = preparar(registros)
    destino = str(tmp_path / "libro.xlsx")
    core.export_report(
        sint.resultado(registros), destino, rfc_sujeto=sint.RFC,
        tipo_lote="Recibidas",
        anual=anual_exporter.PaqueteAnual(datos, entradas))
    return datos, destino


def test_las_capturas_nuevas_sobreviven(tmp_path):
    registros = _lote_completo()
    llave = preparar(registros).otros999[0].llave
    entradas = vacias(otros999={llave: {"decision": "Acumulable"}},
                      escalares={"an_SubsidioCap": 13})
    _datos, destino = _libro(tmp_path, registros, entradas)
    hallado = anual_entradas.cosechar(destino, sint.RFC, sint.EJERCICIO)
    assert hallado["otros999"] == entradas.otros999
    assert hallado["escalares"]["an_SubsidioCap"] == 13
    libro = openpyxl.load_workbook(destino)
    textos = [c.value for f in libro["PT-Recibidas Detalle"].iter_rows()
              for c in f]
    assert sint.uuid(314) in textos


@pytest.mark.parametrize("decidido", [False, True])
def test_excel_calcula_lo_mismo_con_los_casos_nuevos(tmp_path, decidido):
    cliente = pytest.importorskip("win32com.client")
    registros = _lote_completo()
    datos_previos = preparar(registros)
    entradas = vacias()
    if decidido:
        entradas.otros999 = {
            datos_previos.otros999[0].llave: {"decision": "Acumulable"}}
        entradas.deducciones = {sint.uuid(314): {"deducible": "Sí"}}
        entradas.escalares = {"an_SubsidioCap": 13}
    datos, destino = _libro(tmp_path, registros, entradas)
    res = anual_motor.calcular(datos, entradas)
    try:
        excel = cliente.DispatchEx("Excel.Application")
    except Exception:
        pytest.skip("No hay Excel en esta máquina")
    excel.Visible, excel.DisplayAlerts = False, False
    try:
        libro = excel.Workbooks.Open(destino)
        excel.CalculateFull()
        valor = lambda n: libro.Names(n).RefersToRange.Value  # noqa: E731
        for nombre in ("an_Acum", "an_DedPers", "an_Base", "an_ISR",
                       "an_Subsidio", "an_Acred", "an_Neto"):
            assert valor(nombre) == pytest.approx(res[nombre], abs=0.02), nombre
        pendientes = valor("an_nPendientes")
        control = next(
            fila for fila in libro.Worksheets("Anual Cálculo").UsedRange.Value
            if str(fila[1]).startswith("CFDI de Invoices sin destino"))
        errores = []
        for hoja in libro.Worksheets:
            if not hoja.Name.startswith("Anual"):
                continue
            for celda in hoja.UsedRange.Cells:
                if celda.Text.startswith("#") and celda.Text.strip("#"):
                    errores.append(f"{hoja.Name}!{celda.Address} {celda.Text}")
        libro.Close(False)
    finally:
        excel.Quit()
    assert errores == []
    assert control[2] == 0      # todo CFDI de Invoices tiene destino
    sin_decidir = anual_pendientes.avisos(datos, entradas)
    assert (len(sin_decidir) == 0) is decidido
    assert pendientes >= len(sin_decidir)
