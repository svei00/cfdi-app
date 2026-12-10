"""F2.11 Fase 5 (D63): reexpediciones visibles y fuera de las sumas, y el
bloque de conciliacion que excluye Cancelado / Reexpedicion / Sin importe."""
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
from cfdi_app.reports import pt_emitidas as pte  # noqa: E402
from cfdi_app.reports import pt_recibidas as pt  # noqa: E402

from test_f211_fase4_iva8_rep_ret import (  # noqa: E402
    SUJETO, _fac, _noviembre_recibidas, _REEXP)


class TestReexpedicionRecibidas(unittest.TestCase):
    def setUp(self):
        self.lote = _noviembre_recibidas()
        self.pagos = [d for d in self.lote if d["CFDI_Type"] == "Pago"]
        self.det = {d["uuid"]: d for d in pt.construir_detalle(
            self.lote, SUJETO, self.pagos) if d["uuid"]}

    def test_las_tres_de_452_quedan_visibles_y_excluidas(self):
        for u, orig in (("286223E7", "BEF107EB"), ("61B17105", "FBCD1A17"),
                        ("CCA9B3C0", "5FEA3FF1")):
            d = self.det[u]
            self.assertEqual(d["estatus"], "Reexpedición de pago anterior")
            self.assertEqual(d["nivel"], pt.NIVEL_AMBAR)
            self.assertEqual(d["tipo_relacion"], "04")
            self.assertEqual(d["uuid_original"], orig)
            self.assertTrue(d["es_reexpedicion"])

    def test_las_de_cero_siguen_siendo_sin_importe(self):
        self.assertEqual(self.det["36F93CC8"]["estatus"], "Sin importe")
        self.assertTrue(self.det["36F93CC8"]["es_reexpedicion"])

    def test_excluidas_de_todas_las_sumas(self):
        f = pt.construir_resumen_mensual(self.lote, SUJETO, self.pagos)[0]
        self.assertAlmostEqual(f["pue_bancarizado"], 9660.0 + 772.80 + 6440.0 + 515.20, 2)
        self.assertAlmostEqual(f["iva_neto"], 1288.00, 2)
        self.assertAlmostEqual(f["iva_acreditable_estimado"], 1734.87, 2)
        sin = [d for d in self.lote
               if str(d.get("UUID", "")) not in ("286223E7", "61B17105", "CCA9B3C0")]
        self.assertEqual(
            pt.construir_resumen_mensual(sin, SUJETO, self.pagos)[0], f)

    def test_original_en_el_lote_el_sustituto_cuenta_normal(self):
        original = _fac("ORIG0001", "CCC030303CCC", 1000.0, iva16=160.0,
                        estado="Cancelado")
        sust = _fac("SUST0001", "CCC030303CCC", 1000.0, iva16=160.0,
                    **_REEXP("ORIG0001"))
        det = {d["uuid"]: d for d in pt.construir_detalle(
            [original, sust], SUJETO, [])}
        self.assertEqual(det["SUST0001"]["estatus"], pt.ESTATUS_DEDUCIBLE)
        self.assertEqual(det["SUST0001"]["uuid_original"], "ORIG0001")
        self.assertEqual(det["ORIG0001"]["estatus"], "Cancelado, excluido")
        f = pt.construir_resumen_mensual([original, sust], SUJETO, [])[0]
        self.assertAlmostEqual(f["iva_neto"], 160.0, 2)

    def test_otro_tipo_de_relacion_no_es_reexpedicion(self):
        f = _fac("X1", "CCC030303CCC", 100.0, iva16=16.0,
                 **{"Tipo Relacion": "01", "UUID Relacion": "NOESTA"})
        d = pt.construir_detalle([f], SUJETO, [])[0]
        self.assertEqual(d["estatus"], pt.ESTATUS_DEDUCIBLE)
        self.assertFalse(d["es_reexpedicion"])


class TestReexpedicionEmitidas(unittest.TestCase):
    def _emi(self, uuid, **extra):
        d = {
            "CFDI_Type": "Invoice", "Tipo": "Factura", "UUID": uuid,
            "RFC Emisor": SUJETO, "RFC Receptor": "AVC1012201U1",
            "Nombre Receptor": "C", "Metodo de Pago": "PUE - x",
            "Fecha Emision": "05/11/2026", "SubTotal": 1000.0, "Descuento": 0.0,
            "IVA 16%": 160.0, "Total": 1160.0, "Tipo De Cambio": 1.0,
            "Estado SAT": "Vigente",
        }
        d.update(extra)
        return d

    def test_reexpedicion_fuera_del_lote_no_suma(self):
        lote = [self._emi("A"), self._emi("R", **_REEXP("VIEJA"))]
        det = {d["uuid"]: d for d in pte.construir_detalle(lote, SUJETO)}
        self.assertEqual(det["R"]["estatus"], "Reexpedición de pago anterior")
        self.assertEqual(det["R"]["uuid_original"], "VIEJA")
        res = pte.construir_resumen_mensual(lote, SUJETO)
        self.assertAlmostEqual(res[0]["total_cobrado"], 1160.0, 2)
        self.assertAlmostEqual(res[0]["iva_trasladado_cobrado"], 160.0, 2)

    def test_original_en_el_lote_cuenta_normal(self):
        lote = [self._emi("VIEJA", **{"Estado SAT": "Cancelado"}),
                self._emi("R", **_REEXP("VIEJA"))]
        res = pte.construir_resumen_mensual(lote, SUJETO)
        self.assertAlmostEqual(res[0]["total_cobrado"], 1160.0, 2)


class TestConciliacionExcluye(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lote = _noviembre_recibidas()
        facts = [d for d in lote if d["CFDI_Type"] != "Pago"]
        pagos = [d for d in lote if d["CFDI_Type"] == "Pago"]
        facts.append(_fac("CANC0001", "CCC030303CCC", 500.0, iva16=80.0,
                          estado="Cancelado"))
        ruta = os.path.join(tempfile.mkdtemp(), "pt.xlsx")
        export_to_excel(facts, [], pagos, ruta, incluir_pt=True,
                        rfc_sujeto=SUJETO, tipo_lote="Recibidas")
        cls.ws = openpyxl.load_workbook(ruta)[pt_exporter.HOJA_DETALLE]

    def _formulas(self):
        return [c.value for fila in self.ws.iter_rows() for c in fila
                if isinstance(c.value, str) and c.value.startswith("=SUMIFS")]

    def test_tres_formulas_vivas_con_criterios_de_exclusion(self):
        formulas = self._formulas()
        self.assertEqual(len(formulas), 3)
        n = sum(1 for r in self.ws.iter_rows(min_row=3) if r[1].value)
        ult = 2 + n
        for f in formulas:
            self.assertIn(f'N3:N{ult},"<>Cancelado, excluido"', f)
            self.assertIn(f'N3:N{ult},"<>Reexpedición de pago anterior"', f)
            self.assertIn(f'N3:N{ult},"<>Sin importe"', f)
            self.assertIn(f"O3:O{ult}", f)
        # El rango NO incluye las filas de sumas.
        self.assertLess(ult, self.ws.max_row)

    def test_importes_mostrados_no_cambian(self):
        # La fila cancelada sigue mostrando su Total MXN; solo la formula la excluye.
        enc = [c.value for c in self.ws[2]]
        i_tot, i_est = enc.index("Total MXN"), enc.index("Estatus")
        canc = [r for r in self.ws.iter_rows(min_row=3)
                if r[i_est].value == "Cancelado, excluido"]
        self.assertEqual(len(canc), 1)
        self.assertAlmostEqual(canc[0][i_tot].value, 580.0, 2)


if __name__ == "__main__":
    unittest.main()
