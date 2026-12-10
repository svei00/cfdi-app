"""F2.11 Fase 3 (D60/D61): sujeto desde la boveda y PT-Emitidas."""
import os
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import openpyxl  # noqa: E402

from cfdi_app import core  # noqa: E402
from cfdi_app.exporters import pt_exporter  # noqa: E402
from cfdi_app.reports import pt_emitidas as pte  # noqa: E402

SUJETO = "EEA251205CR8"
CLIENTE = "AVC1012201U1"


def _inv(uuid, metodo, estado):
    return {
        "CFDI_Type": "Invoice", "Tipo": "Factura", "UUID": uuid,
        "RFC Emisor": SUJETO, "Nombre Emisor": "EEA",
        "RFC Receptor": CLIENTE, "Nombre Receptor": "Cliente",
        "Metodo de Pago": metodo, "FormaDePago": "99 - x",
        "Fecha Emision": "05/11/2026", "SubTotal": 117955.00, "Descuento": 0,
        "IVA 16%": 18872.80, "Total": 136827.80, "Tipo De Cambio": 1.0,
        "Estado SAT": estado,
    }


def _rep(estado="Vigente"):
    return {
        "CFDI_Type": "Pago", "UUID": "F12FF2F4",
        "RFC Emisor CFDI": SUJETO, "RFC Receptor CFDI": CLIENTE,
        "IdDocumento Relacionado": "54325C35", "ImpPagado": 100000.00,
        "IVA 16 Base": 86206.90, "IVA 16 Importe": 13793.10,
        "ImpSaldoInsoluto": 36827.80, "FechaPago": "18/11/2026 10:00:00",
        "FormaDePagoP": "03 - x", "Estado SAT": estado,
    }


def _nomina():
    return {"CFDI_Type": "Nomina", "UUID": "N1", "RFC Emisor": SUJETO,
            "RFC Receptor": "XXXX010101AAA", "Fecha Emision": "30/11/2026",
            "Total": 5000.0, "Estado SAT": "Vigente"}


def _noviembre(estado_313="Cancelado"):
    return [_inv("313A3B1A", "PUE - x", estado_313),
            _inv("54325C35", "PPD - x", "Vigente"), _rep(), _nomina()]


class TestPtEmitidasNoviembre(unittest.TestCase):
    def test_resumen_noviembre(self):
        res = pte.construir_resumen_mensual(_noviembre(), SUJETO)
        self.assertEqual([f["mes"] for f in res], ["2026-11"])
        f = res[0]
        self.assertAlmostEqual(f["ingreso_sin_iva"], 86206.90, 2)
        self.assertAlmostEqual(f["iva_trasladado_cobrado"], 13793.10, 2)
        self.assertAlmostEqual(f["total_cobrado"], 100000.00, 2)
        self.assertAlmostEqual(f["saldo_insoluto"], 36827.80, 2)
        self.assertEqual(f["pue_cobrado"], 0.0)

    def test_detalle_marca_cancelada_y_cobro_parcial(self):
        det = {d["uuid"]: d for d in pte.construir_detalle(_noviembre(), SUJETO)}
        self.assertEqual(det["313A3B1A"]["estatus"], "Cancelado, excluido")
        self.assertEqual(det["54325C35"]["estatus"], "Cobro parcial")
        self.assertAlmostEqual(det["54325C35"]["saldo_mxn"], 36827.80, 2)
        self.assertEqual(len(det), 2)  # la nomina no entra

    def test_sin_verificar_la_pue_cuenta_como_ingreso(self):
        res = pte.construir_resumen_mensual(_noviembre(""), SUJETO)
        self.assertAlmostEqual(res[0]["pue_cobrado"], 136827.80, 2)

    def test_rep_de_factura_fuera_del_lote(self):
        lote = [_rep()]
        det = pte.construir_detalle(lote, SUJETO)
        self.assertEqual(det[0]["estatus"], "REP de factura fuera del lote")
        res = pte.construir_resumen_mensual(lote, SUJETO)
        self.assertAlmostEqual(res[0]["total_cobrado"], 100000.00, 2)

    def test_rep_cancelado_no_cobra(self):
        lote = [_inv("54325C35", "PPD - x", "Vigente"), _rep("Cancelado")]
        res = pte.construir_resumen_mensual(lote, SUJETO)
        self.assertEqual(res[0]["total_cobrado"], 0.0)
        self.assertAlmostEqual(res[0]["saldo_insoluto"], 136827.80, 2)

    def test_nc_emitida_resta(self):
        nc = _inv("NC1", "PUE - x", "Vigente")
        nc.update({"Tipo": "NotaCredito", "Tipo Relacion": "01",
                   "UUID Relacion": "54325C35", "SubTotal": 100.0,
                   "IVA 16%": 16.0, "Total": 116.0})
        pue = _inv("P1", "PUE - x", "Vigente")
        res = pte.construir_resumen_mensual([pue, nc], SUJETO)
        self.assertAlmostEqual(res[0]["total_cobrado"], 136827.80 - 116.0, 2)
        self.assertAlmostEqual(res[0]["nc_emitidas"], 116.0, 2)


class TestHojasEmitidas(unittest.TestCase):
    def _libro(self, tipo, rfc=SUJETO, lote=None):
        lote = lote or _noviembre()
        facts = [d for d in lote if d["CFDI_Type"] != "Pago"]
        pagos = [d for d in lote if d["CFDI_Type"] == "Pago"]
        ruta = os.path.join(tempfile.mkdtemp(), "pt.xlsx")
        from cfdi_app.exporters.excel_exporter import export_to_excel
        export_to_excel(facts, [], pagos, ruta, incluir_pt=True,
                        rfc_sujeto=rfc, tipo_lote=tipo)
        return openpyxl.load_workbook(ruta)

    def test_libro_emitidas_solo_tiene_pt_emitidas(self):
        wb = self._libro("Emitidas")
        self.assertIn(pt_exporter.HOJA_EMITIDAS_RESUMEN, wb.sheetnames)
        self.assertIn(pt_exporter.HOJA_EMITIDAS_DETALLE, wb.sheetnames)
        self.assertNotIn(pt_exporter.HOJA_RESUMEN, wb.sheetnames)
        self.assertNotIn(pt_exporter.HOJA_DETALLE, wb.sheetnames)

    def test_libro_recibidas_no_tiene_pt_emitidas(self):
        wb = self._libro("Recibidas", rfc=CLIENTE)
        self.assertNotIn(pt_exporter.HOJA_EMITIDAS_RESUMEN, wb.sheetnames)
        self.assertIn(pt_exporter.HOJA_RESUMEN, wb.sheetnames)

    def test_resumen_hoja_valores_total_vivo_y_banner(self):
        ws = self._libro("Emitidas")[pt_exporter.HOJA_EMITIDAS_RESUMEN]
        self.assertEqual(ws.freeze_panes, "A3")
        self.assertEqual(ws["A1"].value, "Estatus SAT verificado")
        enc = [c.value for c in ws[2]]
        fila = dict(zip(enc, [c.value for c in ws[3]]))
        self.assertAlmostEqual(fila["Ingreso cobrado sin IVA"], 86206.90, 2)
        self.assertAlmostEqual(fila["Saldo insoluto por cobrar"], 36827.80, 2)
        total = [c.value for c in ws[4]]
        self.assertEqual(total[0], "TOTAL")
        self.assertTrue(all(f == f"=SUM({chr(65 + i)}3:{chr(65 + i)}3)"
                            for i, f in enumerate(total) if i > 0))

    def test_banner_con_estatus_vacio(self):
        wb = self._libro("Emitidas", lote=_noviembre(""))
        for hoja in (pt_exporter.HOJA_EMITIDAS_RESUMEN,
                     pt_exporter.HOJA_EMITIDAS_DETALLE):
            self.assertIn("Estatus SAT sin verificar (1 CFDI)", wb[hoja]["A1"].value)

    def test_detalle_conciliacion_y_validacion_acotadas(self):
        ws = self._libro("Emitidas")[pt_exporter.HOJA_EMITIDAS_DETALLE]
        self.assertEqual(ws["A2"].value, "Mes")
        rangos = [str(dv.sqref) for dv in ws.data_validations.dataValidation]
        self.assertEqual(rangos, ["L3:L4"])
        formulas = [c.value for fila in ws.iter_rows() for c in fila
                    if isinstance(c.value, str) and c.value.startswith("=SUMIF")]
        self.assertTrue(formulas)
        self.assertTrue(all("L3:L4" in f for f in formulas))
        self.assertIn("H3:H4", formulas[0])

    def test_mixed_no_escribe_pt(self):
        wb = self._libro("Mixed")
        self.assertNotIn(pt_exporter.HOJA_EMITIDAS_RESUMEN, wb.sheetnames)
        self.assertNotIn(pt_exporter.HOJA_RESUMEN, wb.sheetnames)


class TestResolverSujeto(unittest.TestCase):
    def setUp(self):
        self.root = os.path.join(tempfile.mkdtemp(), "BovedaCFDI")
        self.emi = os.path.join(self.root, SUJETO, "Emitidas", "2026", "11")
        self.rec = os.path.join(self.root, SUJETO, "Recibidas", "2026", "11")
        for d in (self.emi, self.rec):
            os.makedirs(d)

    def _res(self, folders, datos=()):
        r = core.ProcessResult()
        r.source_folders = list(folders)
        r.all_parsed_data = list(datos)
        return r

    def test_desde_la_ruta_de_la_boveda(self):
        self.assertEqual(
            core.resolver_sujeto_pt(self._res([self.emi]), self.root),
            (SUJETO, "Emitidas"))
        self.assertEqual(
            core.resolver_sujeto_pt(self._res([self.rec]), self.root),
            (SUJETO, "Recibidas"))

    def test_boveda_con_ambas_direcciones_no_da_pt(self):
        self.assertEqual(
            core.resolver_sujeto_pt(self._res([self.emi, self.rec]), self.root),
            (None, None))

    def test_parametros_explicitos_mandan(self):
        self.assertEqual(
            core.resolver_sujeto_pt(self._res([self.emi]), self.root,
                                    rfc="AAA010101AAA", tipo="Recibidas"),
            ("AAA010101AAA", "Recibidas"))

    def test_xml_suelto_coincide_con_el_nombre_del_archivo(self):
        suelto = tempfile.mkdtemp()
        datos = _noviembre()[:2]
        r = self._res([suelto], datos)
        rfc, tipo = core.resolver_sujeto_pt(r, self.root)
        nombre = core.build_default_filename(datos)
        self.assertTrue(nombre.startswith(f"{rfc}_{tipo}_"), nombre)
        self.assertEqual((rfc, tipo), (SUJETO, "Emitidas"))

    def test_suelto_mixed_no_da_pt(self):
        suelto = tempfile.mkdtemp()
        a = _inv("U1", "PUE - x", "Vigente")
        b = dict(_inv("U2", "PUE - x", "Vigente"))
        b["RFC Emisor"], b["RFC Receptor"] = "ZZZ010101ZZZ", "YYY010101YYY"
        self.assertEqual(
            core.resolver_sujeto_pt(self._res([suelto], [a, b]), self.root),
            (None, None))

    def test_process_path_llena_source_folders(self):
        r = core.process_path(self.emi)
        self.assertEqual(r.source_folders, [self.emi])
        r = core.process_paths([self.emi, self.rec, os.path.join(self.root, "no")])
        self.assertEqual(r.source_folders, [self.emi, self.rec])

    def test_export_report_usa_la_boveda(self):
        r = self._res([self.emi])
        r.invoice_data = [d for d in _noviembre() if d["CFDI_Type"] == "Invoice"]
        r.pagos_data = [_rep()]
        r.all_parsed_data = r.invoice_data + r.pagos_data
        ruta = os.path.join(tempfile.mkdtemp(), "x.xlsx")
        with mock.patch.object(core.settings, "get_papel_trabajo_enabled",
                               return_value=True), \
                mock.patch.object(core.settings, "get_vault_root",
                                  return_value=self.root):
            core.export_report(r, ruta)
        wb = openpyxl.load_workbook(ruta)
        self.assertIn(pt_exporter.HOJA_EMITIDAS_RESUMEN, wb.sheetnames)
        self.assertNotIn(pt_exporter.HOJA_RESUMEN, wb.sheetnames)


if __name__ == "__main__":
    unittest.main()
