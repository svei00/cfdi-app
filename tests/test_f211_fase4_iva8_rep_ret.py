"""F2.11 Fase 4 (D62): IVA 8%, REP de otro mes, retenciones, CFDI sin importe."""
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

SUJETO = "EEA251205CR8"          # persona moral (12)
JOSEFINA = "BEFJ700614K79"       # persona fisica (13)


def _fac(uuid, emisor, subtotal, iva16=0.0, iva8=0.0, forma="03 - x",
         metodo="PUE - x", clave="01010101", ret_iva=0.0, descuento=0.0,
         total=None, fecha="10/11/2026", estado="Vigente", **extra):
    d = {
        "CFDI_Type": "Invoice", "Tipo": "Factura", "UUID": uuid,
        "RFC Emisor": emisor, "Nombre Emisor": "Prov",
        "RFC Receptor": SUJETO, "Metodo de Pago": metodo, "FormaDePago": forma,
        "Fecha Emision": fecha, "SubTotal": subtotal, "Descuento": descuento,
        "IVA 16%": iva16, "IVA 8%": iva8, "Retenido IVA": ret_iva,
        "Retenido ISR": 0.0, "Tipo De Cambio": 1.0, "Estado SAT": estado,
        "Total": (subtotal - descuento + iva16 + iva8 - ret_iva
                  if total is None else total),
        "ConceptosDetalle": [{"ClaveProdServ": clave}],
    }
    d.update(extra)
    return d


def _rep(uuid, doc, emisor, pagado, iva16, forma="03 - x",
         fecha="20/11/2026 10:00:00", **extra):
    d = {
        "CFDI_Type": "Pago", "UUID CFDI": uuid, "RFC Emisor CFDI": emisor,
        "RFC Receptor CFDI": SUJETO, "IdDocumento Relacionado": doc,
        "ImpPagado": pagado, "IVA 16 Importe": iva16, "IVA 8 Importe": 0.0,
        "FormaDePagoP": forma, "FechaPago": fecha, "Estado SAT": "Vigente",
    }
    d.update(extra)
    return d


def _REEXP(original):
    return {"Tipo Relacion": "04", "UUID Relacion": original}


def _noviembre_recibidas():
    return [
        _fac("EB2AE771", JOSEFINA, 9660.0, iva8=772.80, clave="72141702",
             **{"Retenido ISR": 120.75}),
        _fac("6B0A53C5", JOSEFINA, 6440.0, iva8=515.20, clave="72141702"),
        # Banamex: tres reexpediciones (TipoRelacion 04) de pagos de otro lote.
        _fac("286223E7", "BNM840515VB1", 390.0, iva16=62.40, **_REEXP("BEF107EB")),
        _fac("61B17105", "BNM840515VB1", 390.0, iva16=62.40, **_REEXP("FBCD1A17")),
        _fac("CCA9B3C0", "BNM840515VB1", 390.0, iva16=62.40, **_REEXP("5FEA3FF1")),
        # Banamex: tres de 0.00 (tambien reexpediciones) = Sin importe.
        _fac("36F93CC8", "BNM840515VB1", 0.01, descuento=0.01, total=0.0,
             **_REEXP("8E8B3238")),
        _fac("4763A9B1", "BNM840515VB1", 0.01, descuento=0.01, total=0.0,
             **_REEXP("18DE3E9B")),
        _fac("A0AFCF28", "BNM840515VB1", 0.01, descuento=0.01, total=0.0,
             **_REEXP("3AB36A28")),
        _fac("E012EFDD", "CFE370814QI0", 2457.8, iva16=393.22,
             metodo="PPD - x", forma="99 - x", fecha="25/11/2026"),
        _rep("REP-CFE", "E012EFDD", "CFE370814QI0", 2851.0, 393.22),
        # Telmex: paga una factura de OCTUBRE que no esta en el lote.
        _rep("3E811083", "1237912E", "TME840315KT6", 388.99, 53.65,
             forma="01 - Efectivo", fecha="07/11/2026 00:01:00"),
    ]


class TestNoviembreRecibidas(unittest.TestCase):
    def setUp(self):
        self.lote = _noviembre_recibidas()
        self.pagos = [d for d in self.lote if d["CFDI_Type"] == "Pago"]
        self.res = pt.construir_resumen_mensual(self.lote, SUJETO, self.pagos)

    def test_iva_neto_y_acreditable_finales(self):
        # Valores FINALES de noviembre (Fase 5): sin las reexpediciones.
        self.assertEqual(len(self.res), 1)
        f = self.res[0]
        self.assertAlmostEqual(f["iva_neto"], 1288.00, 2)
        self.assertAlmostEqual(f["iva_acreditable_estimado"], 1734.87, 2)

    def test_rep_de_otro_mes_cuenta_en_su_mes(self):
        f = self.res[0]
        self.assertAlmostEqual(f["rep_factura_otro_mes"], 388.99, 2)
        # PPD pagado = REP de CFE (2851.00) + REP de Telmex (388.99)
        self.assertAlmostEqual(f["ppd_pagado"], 2851.00 + 388.99, 2)

    def test_detalle_trae_fila_del_rep_huerfano(self):
        det = pt.construir_detalle(self.lote, SUJETO, self.pagos)
        h = [d for d in det if d["es_rep_huerfano"]]
        self.assertEqual(len(h), 1)
        self.assertEqual(h[0]["metodo"], "REP de factura fuera del lote")
        self.assertEqual(h[0]["forma_efectiva"], "01")
        self.assertEqual(h[0]["estatus"], pt.ESTATUS_DEDUCIBLE)
        self.assertAlmostEqual(h[0]["total_mxn"], 388.99, 2)
        self.assertEqual(h[0]["uuid"], "3E811083")

    def test_sin_importe_no_suma_y_se_muestra(self):
        det = {d["uuid"]: d for d in pt.construir_detalle(
            self.lote, SUJETO, self.pagos)}
        for u in ("36F93CC8", "4763A9B1", "A0AFCF28"):
            self.assertEqual(det[u]["estatus"], "Sin importe")
            self.assertEqual(det[u]["nivel"], pt.NIVEL_AMBAR)
        sin = pt.construir_resumen_mensual(
            [d for d in self.lote if not str(d.get("UUID", "")).startswith(("36F", "476", "A0A"))],
            SUJETO, self.pagos)
        self.assertEqual(sin, self.res)

    def test_iva_8_en_nota_de_credito(self):
        nc = _fac("NC1", "CCC030303CCC", 100.0, iva8=8.0)
        nc.update({"Tipo": "NotaCredito", "Tipo Relacion": "01",
                   "UUID Relacion": "OTRA0001"})
        base = pt.construir_resumen_mensual([_fac("A", "CCC030303CCC", 100.0, iva8=8.0)],
                                            SUJETO, [])
        con = pt.construir_resumen_mensual(
            [_fac("A", "CCC030303CCC", 100.0, iva8=8.0), nc], SUJETO, [])
        self.assertAlmostEqual(base[0]["iva_neto"], 8.0, 2)
        self.assertAlmostEqual(con[0]["iva_neto"], 0.0, 2)


class TestAlertaRetencion(unittest.TestCase):
    def test_alerta_josefina_con_monto_esperado(self):
        det = {d["uuid"]: d for d in pt.construir_detalle(
            _noviembre_recibidas(), SUJETO, [])}
        self.assertEqual(det["EB2AE771"]["alerta_retencion_iva"],
                         "Falta retención de IVA (esperada 515.20)")
        self.assertEqual(det["6B0A53C5"]["alerta_retencion_iva"],
                         "Falta retención de IVA (esperada 343.47)")
        self.assertEqual(det["286223E7"]["alerta_retencion_iva"], "")

    def test_no_dispara_con_72102900(self):
        f = _fac("X", JOSEFINA, 1000.0, iva16=160.0, clave="72102900")
        self.assertEqual(pt.alerta_retencion_iva(f, SUJETO), "")

    def test_no_dispara_si_ya_retuvo(self):
        f = _fac("X", JOSEFINA, 1000.0, iva16=160.0, clave="72141702",
                 ret_iva=106.67)
        self.assertEqual(pt.alerta_retencion_iva(f, SUJETO), "")

    def test_no_dispara_si_sujeto_persona_fisica_o_emisor_moral(self):
        f = _fac("X", JOSEFINA, 1000.0, iva16=160.0, clave="72141702")
        self.assertEqual(pt.alerta_retencion_iva(f, "GOOH841231EPA"), "")
        g = _fac("Y", "CCC030303CCC", 1000.0, iva16=160.0, clave="72141702")
        self.assertEqual(pt.alerta_retencion_iva(g, SUJETO), "")

    def test_tasa_16_esperada_10_6667(self):
        f = _fac("X", JOSEFINA, 1000.0, iva16=160.0, clave="72141702")
        self.assertIn("esperada 106.67", pt.alerta_retencion_iva(f, SUJETO))

    def test_retenciones_en_resumen_pue_y_rep(self):
        pue = _fac("P", JOSEFINA, 1000.0, iva16=160.0, ret_iva=106.67,
                   **{"Retenido ISR": 10.0})
        ppd = _fac("D", "CCC030303CCC", 1000.0, iva16=160.0, metodo="PPD - x",
                   forma="99 - x")
        rep = _rep("R", "D", "CCC030303CCC", 1160.0, 160.0,
                   **{"Ret IVA 10.667 Importe": 5.0, "Ret ISR 10 Importe": 7.0},
                   fecha="03/12/2026 10:00:00")
        res = {f["mes"]: f for f in pt.construir_resumen_mensual([pue, ppd, rep],
                                                                 SUJETO, [rep])}
        self.assertAlmostEqual(res["2026-11"]["retenido_iva"], 106.67, 2)
        self.assertAlmostEqual(res["2026-11"]["retenido_isr"], 10.0, 2)
        self.assertAlmostEqual(res["2026-12"]["retenido_iva"], 5.0, 2)
        self.assertAlmostEqual(res["2026-12"]["retenido_isr"], 7.0, 2)


class TestExcelRecibidas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lote = _noviembre_recibidas()
        facts = [d for d in lote if d["CFDI_Type"] != "Pago"]
        pagos = [d for d in lote if d["CFDI_Type"] == "Pago"]
        ruta = os.path.join(tempfile.mkdtemp(), "pt.xlsx")
        export_to_excel(facts, [], pagos, ruta, incluir_pt=True,
                        rfc_sujeto=SUJETO, tipo_lote="Recibidas")
        cls.wb = openpyxl.load_workbook(ruta)

    def test_columnas_nuevas_al_final_y_formula_no_se_movio(self):
        res = self.wb[pt_exporter.HOJA_RESUMEN]
        enc = [c.value for c in res[2]]
        self.assertEqual(enc[-3:], ["REP de factura de otro mes",
                                    "Retenido IVA", "Retenido ISR"])
        self.assertEqual(enc[16], "IVA acreditable estimado + monedero")
        self.assertEqual(enc[12], "IVA acreditable estimado")
        det = [c.value for c in self.wb[pt_exporter.HOJA_DETALLE][2]]
        self.assertEqual(det[-6:-3], ["Retenido IVA", "Retenido ISR",
                                      "Alerta retención IVA"])
        self.assertEqual(det[-3:], ["Tipo relación", "UUID original",
                                    "Reexpedición"])
        self.assertEqual(det[14], "Conciliado banco")

    def test_resumen_valores(self):
        res = self.wb[pt_exporter.HOJA_RESUMEN]
        enc = [c.value for c in res[2]]
        fila = dict(zip(enc, [c.value for c in res[3]]))
        self.assertAlmostEqual(fila["IVA neto"], 1288.00, 2)
        self.assertAlmostEqual(fila["IVA acreditable estimado"], 1734.87, 2)
        total = [c.value for c in res[4]]
        self.assertEqual(total[0], "TOTAL")
        self.assertEqual(total[-1], "=SUM(T3:T3)")

    def test_detalle_orphan_sin_importe_y_semaforo(self):
        ws = self.wb[pt_exporter.HOJA_DETALLE]
        enc = [c.value for c in ws[2]]
        i_est, i_met = enc.index("Estatus"), enc.index("Método")
        filas = [[c.value for c in r] for r in ws.iter_rows(min_row=3)]
        datos = [f for f in filas if f[1]]
        sin = [r for r in ws.iter_rows(min_row=3)
               if r[i_est].value == "Sin importe"]
        self.assertEqual(len(sin), 3)
        self.assertEqual(sin[0][i_est].fill.fgColor.rgb, "00FFEB9C")
        orfano = [f for f in datos if f[i_met] == "REP de factura fuera del lote"]
        self.assertEqual(len(orfano), 1)
        alertas = [f[-4] for f in datos if f[-4]]
        self.assertEqual(sorted(alertas), ["Falta retención de IVA (esperada 343.47)",
                                           "Falta retención de IVA (esperada 515.20)"])

    def test_sumif_y_validacion_acotados_a_las_filas_de_datos(self):
        ws = self.wb[pt_exporter.HOJA_DETALLE]
        n = sum(1 for r in ws.iter_rows(min_row=3) if r[1].value)
        rangos = [str(dv.sqref) for dv in ws.data_validations.dataValidation]
        self.assertEqual(rangos, [f"O3:O{2 + n}"])
        formulas = [c.value for fila in ws.iter_rows() for c in fila
                    if isinstance(c.value, str) and c.value.startswith("=SUMIF")]
        self.assertTrue(all(f"O3:O{2 + n}" in f for f in formulas))

    def test_fundamentos_trae_fila_de_retencion_con_citas_textuales(self):
        ws = self.wb[pt_exporter.HOJA_FUNDAMENTOS]
        ret = [r for r in ws.iter_rows(values_only=True) if r[0] == "RET"]
        self.assertEqual(len(ret), 1)
        self.assertIn("1o.-A, fr. II, inciso a)", ret[0][2])
        self.assertIn("11.9.3", ret[0][2])
        self.assertIn("PENDIENTE DE VERIFICAR", ret[0][2])


class TestEmitidasSinImporteEIva8(unittest.TestCase):
    def _emi(self, uuid, total, sub, iva16=0.0, iva8=0.0):
        return {
            "CFDI_Type": "Invoice", "Tipo": "Factura", "UUID": uuid,
            "RFC Emisor": SUJETO, "RFC Receptor": "AVC1012201U1",
            "Nombre Receptor": "C", "Metodo de Pago": "PUE - x",
            "Fecha Emision": "05/11/2026", "SubTotal": sub, "Descuento": 0.0,
            "IVA 16%": iva16, "IVA 8%": iva8, "Total": total,
            "Tipo De Cambio": 1.0, "Estado SAT": "Vigente",
        }

    def test_iva_8_suma_y_total_cero_no(self):
        lote = [self._emi("A", 1080.0, 1000.0, iva8=80.0),
                self._emi("Z", 0.0, 0.0)]
        res = pte.construir_resumen_mensual(lote, SUJETO)
        self.assertAlmostEqual(res[0]["iva_trasladado_cobrado"], 80.0, 2)
        self.assertAlmostEqual(res[0]["total_cobrado"], 1080.0, 2)
        det = {d["uuid"]: d for d in pte.construir_detalle(lote, SUJETO)}
        self.assertEqual(det["Z"]["estatus"], "Sin importe")
        self.assertEqual(det["Z"]["nivel"], pt.NIVEL_AMBAR)

    def test_rep_con_iva_8_y_rep_en_cero(self):
        lote = [{
            "CFDI_Type": "Pago", "UUID": "R1", "RFC Emisor CFDI": SUJETO,
            "RFC Receptor CFDI": "AVC1012201U1",
            "IdDocumento Relacionado": "FUERA", "ImpPagado": 1080.0,
            "IVA 8 Base": 1000.0, "IVA 8 Importe": 80.0,
            "FechaPago": "18/11/2026 10:00:00", "Estado SAT": "Vigente"},
            {"CFDI_Type": "Pago", "UUID": "R0", "RFC Emisor CFDI": SUJETO,
             "RFC Receptor CFDI": "AVC1012201U1",
             "IdDocumento Relacionado": "FUERA2", "ImpPagado": 0.0,
             "FechaPago": "18/11/2026 10:00:00", "Estado SAT": "Vigente"}]
        res = pte.construir_resumen_mensual(lote, SUJETO)
        self.assertAlmostEqual(res[0]["iva_trasladado_cobrado"], 80.0, 2)
        self.assertAlmostEqual(res[0]["ingreso_sin_iva"], 1000.0, 2)
        self.assertEqual(len(pte.construir_detalle(lote, SUJETO)), 1)


if __name__ == "__main__":
    unittest.main()
