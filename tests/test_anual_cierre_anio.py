"""Cerrado el ejercicio ya no se estima: un recibo faltante al final se avisa.

Los comprobantes son inventados (ver anual_sintetico).
"""
import datetime as dt

import pytest

import anual_sintetico as sint
from cfdi_app.reports import anual_datos

ENERO = dt.date(2027, 1, 20)


@pytest.fixture(autouse=True)
def _sin_leyes_mx(tmp_path, monkeypatch):
    monkeypatch.setenv("CFDI_LEYES_MX", str(tmp_path / "no_hay"))


def _preparar(registros, hoy):
    datos = anual_datos.preparar(registros, sint.RFC, 2026, hoy)
    return datos, [a for a in datos.avisos if "después del" in a]


def test_en_enero_sin_la_ultima_quincena_se_avisa_y_no_se_estima():
    datos, avisos = _preparar(sint.quincenas(), ENERO)
    assert datos.modo == "cerrado"
    assert datos.eventos == []
    assert len(avisos) == 1


def test_con_el_anio_completo_no_se_avisa():
    completos = sint.quincenas(dt.date(2026, 12, 31))
    assert _preparar(completos, ENERO)[1] == []


def test_mientras_se_proyecta_se_estima_y_no_se_avisa():
    datos, avisos = _preparar(sint.quincenas(), sint.HOY)
    assert datos.eventos and avisos == []
