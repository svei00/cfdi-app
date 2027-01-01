"""Una nota de credito que ampara varias facturas queda "Revisar".

Los comprobantes son inventados (ver anual_sintetico).
"""
from xml.etree import ElementTree

import pytest

import anual_sintetico as sint
from cfdi_app import constants
from cfdi_app.exporters import pt_exporter_notas
from cfdi_app.parsers import xml_parser_40
from cfdi_app.reports import anual_datos, anual_entradas, anual_motor, anual_pendientes


@pytest.fixture(autouse=True)
def _sin_leyes_mx(tmp_path, monkeypatch):
    monkeypatch.setenv("CFDI_LEYES_MX", str(tmp_path / "no_hay"))


def _consulta(n):
    return sint.factura(n, 2000.0, "D01", "Consulta médica")


def _nota(n, total, facturas):
    nota = sint.factura(n, total, "G02", "Devolución de consulta",
                        tipo="NotaCredito", relacionado=facturas[0],
                        tipo_relacion="01")
    nota["UUIDs Relacionados"] = facturas
    return nota


def _preparar(extra):
    return anual_datos.preparar(sint.quincenas() + extra, sint.RFC,
                                sint.EJERCICIO, sint.HOY)


def _vacias():
    return anual_entradas.Entradas(sint.RFC, sint.EJERCICIO)


def test_nota_de_dos_facturas_no_se_resta_sola_y_muestra_su_efecto():
    datos = _preparar([_consulta(310), _consulta(312),
                       _nota(313, 3000.0, [sint.uuid(310), sint.uuid(312)])])
    fila = next(f for f in datos.deducciones if f.uuid == sint.uuid(313))
    assert (fila.propuesta, fila.pagado, fila.rubro) == ("Revisar", -3000, "MED")
    assert "Ampara 2 facturas" in fila.motivo
    assert anual_motor.calcular(datos, _vacias()).rubros["MED"][1] == pytest.approx(4000)
    si = {fila.clave: {"deducible": "Sí"}}
    assert anual_motor.efecto_en_saldo(datos, _vacias(), deducciones=si) > 0
    assert anual_pendientes.avisos(datos, _vacias())


def test_nota_de_varias_ajenas_a_las_deducciones_no_pide_revisar():
    ajenas = [sint.factura(n, 900.0, "G03", "Papelería", clave="14111500")
              for n in (320, 321)]
    datos = _preparar(ajenas + [_nota(322, 100.0, [sint.uuid(320), sint.uuid(321)])])
    assert not [f for f in datos.deducciones if f.uuid == sint.uuid(322)]
    assert sint.uuid(322) in {d[0] for d in datos.destinos if d[3]}


def test_el_resumen_del_papel_de_trabajo_la_marca_sin_dejar_de_restarla():
    registros = [_consulta(310), _consulta(312),
                 _nota(313, 3000.0, [sint.uuid(310), sint.uuid(312)])]
    notas = pt_exporter_notas.filas(registros, sint.RFC)
    assert notas[0][5] == "Sí, ampara 2 facturas: revisar"
    assert "amparan varias facturas" in pt_exporter_notas.aviso_resumen(notas)


def test_el_lector_guarda_todos_los_relacionados_y_el_excel_no_los_lleva():
    raiz = ElementTree.fromstring(
        '<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4">'
        '<cfdi:CfdiRelacionados TipoRelacion="01">'
        '<cfdi:CfdiRelacionado UUID="aaa"/><cfdi:CfdiRelacionado UUID="BBB"/>'
        '<cfdi:CfdiRelacionado UUID="AAA"/></cfdi:CfdiRelacionados>'
        '</cfdi:Comprobante>')
    data = {}
    xml_parser_40._extract_tipo_relacion(
        raiz, data, xml_parser_40.NAMESPACES_CFDI_40)
    assert data["UUIDs Relacionados"] == ["AAA", "BBB"]
    assert "UUIDs Relacionados" in constants.INTERNAL_ONLY_FIELDS
    assert "UUIDs Relacionados" not in constants.INVOICE_COLUMN_ORDER
