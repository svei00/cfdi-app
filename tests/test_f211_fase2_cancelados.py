"""F2.11 Fase 2 (D59): CFDI cancelados fuera de los totales del PT, REP
cancelado no cuenta como pago y banner de estatus SAT en la fila 1."""
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import openpyxl  # noqa: E402

from cfdi_app.exporters import pt_exporter  # noqa: E402
from cfdi_app.exporters.excel_exporter import export_to_excel  # noqa: E402
from cfdi_app.reports import pt_recibidas as pt  # noqa: E402

SUJETO = "EEA251205CR8"
PROV = "BBB020202BBB"


def _factura(uuid, total, iva, estado="Vigente", metodo="PUE - x",
             forma="03 - x", fecha="10/11/2026"):
    return {
        "CFDI_Type": "Invoice", "Tipo": "Factura", "UUID": uuid,
        "RFC Emisor": PROV, "Nombre Emisor": "Proveedor",
        "RFC Receptor": SUJETO, "Metodo de Pago": metodo, "FormaDePago": forma,
        "Fecha Emision": fecha, "SubTotal": total - iva, "IVA 16%": iva,
        "Total": total, "Tipo De Cambio": 1.0, "Estado SAT": estado,
        "ConceptosDetalle": [{"ClaveProdServ": "01010101"}],
    }


def _rep(uuid_factura, pagado, iva, estado="Vigente"):
    return {
        "CFDI_Type": "Pago", "UUID": "REP-" + uuid_factura,
        "RFC Emisor CFDI": PROV, "RFC Receptor CFDI": SUJETO,
        "IdDocumento Relacionado": uuid_factura, "ImpPagado": pagado,
        "IVA 16 Importe": iva, "FechaPago": "18/11/2026 12:00:00",
        "FormaDePagoP": "03 - x", "Estado SAT": estado,
    }


def _suma_resumen(resumen):
    return {k: sum(f[k] for f in resumen) for k in resumen[0] if k != "mes"}


class TestCanceladosFueraDeTotales(unittest.TestCase):
    def test_pue_cancelada_visible_en_detalle_y_cero_en_resumen(self):
        lote = [_factura("313A3B1A", 136827.80, 18873.14, estado="Cancelado")]
        detalle = pt.construir_detalle(lote, SUJETO, [])
        self.assertEqual(len(detalle), 1)
        self.assertEqual(detalle[0]["estatus"], "Cancelado, excluido")
        self.assertEqual(detalle[0]["nivel"], pt.NIVEL_ROJO)
        resumen = pt.construir_resumen_mensual(lote, SUJETO, [])
        for valor in _suma_resumen(resumen).values() if resumen else []:
            self.assertEqual(valor, 0.0)

    def test_cancelada_no_altera_los_totales_del_resto(self):
        buena = _factura("OK1", 1160.0, 160.0)
        sola = pt.construir_resumen_mensual([buena], SUJETO, [])
        con = pt.construir_resumen_mensual(
            [buena, _factura("X1", 5800.0, 800.0, estado="Cancelado")], SUJETO, [])
        self.assertEqual(_suma_resumen(sola), _suma_resumen(con))

    def test_nc_cancelada_no_netea(self):
        nc = _factura("NC1", 116.0, 16.0, estado="Cancelado")
        nc["Tipo"] = "NotaCredito"
        nc["Tipo Relacion"] = "01"
        nc["UUID Relacion"] = "OK1"
        buena = _factura("OK1", 1160.0, 160.0)
        resumen = pt.construir_resumen_mensual([buena, nc], SUJETO, [])
        self.assertEqual(resumen[0]["nc_recibidas"], 0.0)
        self.assertAlmostEqual(resumen[0]["total_neto"], 1160.0, 2)

    def test_rep_cancelado_no_cuenta_como_pago(self):
        ppd = _factura("PPD1", 1160.0, 160.0, metodo="PPD - x", forma="99 - x")
        indice = pt.indexar_pagos_por_uuid(
            [_rep("PPD1", 500.0, 68.97, estado="Cancelado")])
        self.assertEqual(indice, {})
        resumen = pt.construir_resumen_mensual(
            [ppd], SUJETO, [_rep("PPD1", 500.0, 68.97, estado="Cancelado")])
        tot = _suma_resumen(resumen)
        self.assertEqual(tot["ppd_pagado"], 0.0)
        self.assertAlmostEqual(tot["ppd_provisionado"], 1160.0, 2)
        det = pt.construir_detalle(
            [ppd], SUJETO, [_rep("PPD1", 500.0, 68.97, estado="Cancelado")])
        self.assertEqual(det[0]["estatus"], pt.ESTATUS_PROVISIONADO)

    def test_estatus_sin_verificar_cuenta_vacio_y_error(self):
        regs = [{"Estado SAT": ""}, {}, {"Estado SAT": "Error"},
                {"Estado SAT": "Vigente"}, {"Estado SAT": "Cancelado"}]
        self.assertEqual(pt.estatus_sin_verificar(regs), 3)


class TestBannerYFilas(unittest.TestCase):
    def _libro(self, estado):
        regs = [_factura("U1", 1160.0, 160.0, estado=estado),
                _factura("U2", 2320.0, 320.0, estado=estado)]
        ruta = os.path.join(tempfile.mkdtemp(), "pt.xlsx")
        export_to_excel(regs, [], [], ruta, incluir_pt=True)
        return openpyxl.load_workbook(ruta)

    def test_banner_ambar_con_estatus_vacio_en_ambas_hojas(self):
        wb = self._libro("")
        for nombre in (pt_exporter.HOJA_RESUMEN, pt_exporter.HOJA_DETALLE):
            ws = wb[nombre]
            self.assertIn("Estatus SAT sin verificar (2 CFDI)", ws["A1"].value)
            self.assertEqual(ws["A1"].fill.fgColor.rgb, "00FFEB9C")
            self.assertEqual(ws.freeze_panes, "A3")
        self.assertEqual(wb[pt_exporter.HOJA_RESUMEN]["A2"].value, "Mes")
        self.assertEqual(wb[pt_exporter.HOJA_DETALLE]["A2"].value, "Mes")

    def test_sin_banner_de_aviso_con_todo_verificado(self):
        wb = self._libro("Vigente")
        for nombre in (pt_exporter.HOJA_RESUMEN, pt_exporter.HOJA_DETALLE):
            ws = wb[nombre]
            self.assertEqual(ws["A1"].value, "Estatus SAT verificado")
            self.assertNotIn("sin verificar", ws["A1"].value)

    def test_rangos_de_formulas_parten_de_la_fila_3(self):
        wb = self._libro("Vigente")
        res = wb[pt_exporter.HOJA_RESUMEN]
        self.assertEqual(res.cell(res.max_row, 1).value, "TOTAL")
        self.assertTrue(res.cell(res.max_row, 2).value.startswith("=SUM(B3:B"))
        det = wb[pt_exporter.HOJA_DETALLE]
        formulas = [c.value for fila in det.iter_rows() for c in fila
                    if isinstance(c.value, str) and c.value.startswith("=")]
        self.assertTrue(formulas)
        for f in formulas:
            self.assertNotIn("2:", f.replace("12:", "").replace("22:", ""))
        rangos = [str(r.sqref) for dv in det.data_validations.dataValidation
                  for r in [dv]]
        self.assertTrue(any(r.endswith("O3:O4") for r in rangos), rangos)


if __name__ == "__main__":
    unittest.main()
