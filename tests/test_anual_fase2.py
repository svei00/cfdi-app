"""Fase 2: parametros por ejercicio y por fecha de vigencia.

Los comprobantes son inventados (ver anual_sintetico).
"""
import datetime as dt

import openpyxl
import pytest

import anual_sintetico as sint
from cfdi_app import core
from cfdi_app.exporters import anual_exporter
from cfdi_app.reports import (anual_datos, anual_entradas, anual_parametros,
                              anual_reglas, anual_subsidio)


@pytest.fixture(autouse=True)
def _sin_leyes_mx(tmp_path, monkeypatch):
    monkeypatch.setenv("CFDI_LEYES_MX", str(tmp_path / "no_hay"))


def test_2026_calculado_en_2027_usa_sus_parametros():
    par = anual_parametros.obtener(2026, hoy=dt.date(2027, 4, 1))
    assert par.uma_diaria == pytest.approx(117.31)
    assert par.v("TasaRetInt") == pytest.approx(0.009)
    assert par.subsidio.pct_resto == pytest.approx(0.1502)


def test_cada_ejercicio_tiene_su_tasa_de_retencion():
    assert anual_parametros.obtener(2025).v("TasaRetInt") == pytest.approx(.005)
    assert anual_reglas.cita("TASA_RET_INT_2025") == "LIF 2025 21"


def test_subsidio_de_enero_y_de_febrero_2027_son_distintos():
    assert anual_subsidio.porcentaje(dt.date(2027, 1, 15)) == 0.1782
    assert anual_subsidio.porcentaje(dt.date(2027, 2, 1)) == 0.1713
    # Enero se mide con la UMA de 2026, que sigue vigente.
    assert anual_subsidio.subsidio_mensual(
        dt.date(2027, 1, 15), 117.31) == pytest.approx(635.50)
    assert anual_subsidio.subsidio_mensual(dt.date(2027, 2, 1), None) is None
    assert anual_subsidio.porcentaje(dt.date(2028, 1, 1)) is None


def test_2027_sin_uma_avisa_y_no_la_inventa():
    with pytest.raises(anual_parametros.ParametroNoPublicado) as error:
        anual_parametros.obtener(2027, raiz=None)
    assert "2027" in error.value.args[0]


def test_2027_dice_que_falta_la_uma_no_la_tarifa(monkeypatch):
    tarifa = anual_parametros._snapshot()["ejercicios"][2026]["tarifas"]
    monkeypatch.setitem(anual_parametros._snapshot()["ejercicios"], 2027,
                        {"tarifas": tarifa})
    with pytest.raises(anual_parametros.ParametroNoPublicado) as error:
        anual_parametros.obtener(2027)
    assert "UMA de 2027" in error.value.args[0]


def test_la_presentacion_sigue_la_miscelanea_del_año_siguiente():
    assert anual_reglas.regla_tramite(2026).articulo == "2027"
    assert anual_reglas.regla_tramite(2026).estatus == anual_reglas.VERIFICADO
    assert (anual_reglas.regla_tramite(2027).estatus
            == anual_reglas.SIN_VERIFICAR)


def test_colegiaturas_citan_el_articulo_1_10():
    assert anual_reglas.cita("COL_PRIMARIA").endswith("1.10")


def test_el_libro_muestra_el_subsidio_y_la_miscelanea(tmp_path):
    datos = anual_datos.preparar(sint.lote(), sint.RFC, sint.EJERCICIO,
                                 sint.HOY)
    destino = str(tmp_path / "libro.xlsx")
    core.export_report(
        sint.resultado(sint.lote()), destino, rfc_sujeto=sint.RFC,
        tipo_lote="Recibidas", anual=anual_exporter.PaqueteAnual(
            datos, anual_entradas.Entradas(sint.RFC, sint.EJERCICIO)))
    libro = openpyxl.load_workbook(destino)
    textos = " ".join(
        str(c.value) for hoja in ("Anual Parámetros", "Anual Fundamentos")
        for fila in libro[hoja].iter_rows() for c in fila if c.value)
    assert "Subsidio para el empleo" in textos
    assert f"RMF {sint.EJERCICIO + 1}" in textos
