"""F2.11 Fase 6 (handoff estatus SAT en CSV + D64 Base ISN). Sin red: el
transporte del SAT es falso o revienta si alguien intenta usarlo."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

from cfdi_app import core, paths, sat_status as ss, settings  # noqa: E402
from cfdi_app.reports import csv_curation as cur  # noqa: E402

CANCELADA = "1738BBA3-CCCF-402D-AC23-DC6F02A3615F"


def _nomina(uuid, fecha_pago, sueldos, estado=""):
    return {"CFDI_Type": "Nomina", "UUID": uuid, "Tipo": "Nómina",
            "Fecha Pago": fecha_pago, "Total Sueldos": sueldos,
            "Total": sueldos, "RFC Emisor": "EEA251205CR8",
            "RFC Receptor": "XXXX010101AAA", "Estado SAT": estado}


def _factura(uuid, estado=""):
    return {"CFDI_Type": "Invoice", "Tipo": "Factura", "UUID": uuid,
            "RFC Emisor": "AAA010101AAA", "RFC Receptor": "BBB020202BBB",
            "Total": 100.0, "Estado SAT": estado, "Fecha Emision": "05/11/2026"}


def _pago(uuid, estado=""):
    return {"CFDI_Type": "Pago", "UUID CFDI": uuid, "Estado SAT": estado,
            "RFC Emisor CFDI": "AAA010101AAA", "RFC Receptor CFDI": "BBB020202BBB",
            "IdDocumento Relacionado": "X", "ImpPagado": 1.0,
            "Fecha Emision": "05/11/2026"}


def _csv(tab, rows, all_columns=False):
    return core.build_csv_export(tab, rows, all_columns, [])


def _red_prohibida(_expr):
    raise AssertionError("no debe tocar la red")


class TestColumnasYEstatus(unittest.TestCase):
    def test_columnas_csv_incluyen_estatus_sat(self):
        casos = {"invoice_data": [_factura("A", "Vigente"), _factura("B", "Cancelado")],
                 "nomina_data": [_nomina("N1", "2026-10-02", 1.0, "Vigente"),
                                 _nomina("N2", "2026-10-09", 1.0, "Cancelado")],
                 "pagos_data": [_pago("P1", "Vigente"), _pago("P2", "Cancelado")]}
        for tab, rows in casos.items():
            _, columnas, _ = _csv(tab, rows)
            self.assertIn("EstatusSAT", columnas, tab)
            self.assertIn("FechaConsultaSAT", columnas, tab)
            self.assertEqual(columnas.index("EstatusSAT") > 0, True)

    def test_iva_8_sale_en_el_csv_de_facturas_al_final(self):
        self.assertEqual(cur.CSV_INVOICE_COLUMNS[-4], "IVA 8%")
        f = _factura("A", "Vigente")
        f["IVA 8%"] = 515.2
        f2 = _factura("B", "Vigente")
        f2["IVA 8%"] = 0.0
        _, columnas, filas = _csv("invoice_data", [f, f2])
        self.assertIn("IVA 8%", columnas)
        self.assertEqual(filas[0]["IVA 8%"], "515.20")

    def test_columnas_nuevas_van_al_final_de_las_listas(self):
        for lista in (cur.CSV_INVOICE_COLUMNS, cur.CSV_NOMINA_COLUMNS,
                      cur.CSV_PAGOS_COLUMNS):
            self.assertEqual(lista[-3:], ["EstatusSAT", "FechaConsultaSAT",
                                          "FechaCancelacion"])

    def test_estatus_cancelado_sale_en_csv_de_nomina(self):
        rows = [_nomina(CANCELADA, "2026-10-02", 2205.28, "Cancelado"),
                _nomina("OTRO", "2026-10-09", 2205.28, "Vigente")]
        _, columnas, filas = _csv("nomina_data", rows)
        por_uuid = {f["UUID"]: f for f in filas}
        self.assertEqual(por_uuid[CANCELADA]["EstatusSAT"], "Cancelado")
        self.assertEqual(por_uuid["OTRO"]["EstatusSAT"], "Vigente")
        self.assertEqual(len(filas), 2)   # el cancelado NO desaparece

    def test_estatus_vacio_o_error_sale_desconocido(self):
        rows = [_factura("A", ""), _factura("B", "Error"), _factura("C", "No Encontrado")]
        _, _, filas = _csv("invoice_data", rows)
        self.assertEqual([f["EstatusSAT"] for f in filas],
                         ["Desconocido", "Desconocido", "No encontrado"])

    def test_estatus_no_sube_al_preambulo(self):
        rows = [_factura("A", "Vigente"), _factura("B", "Vigente")]
        preambulo, columnas, filas = _csv("invoice_data", rows)
        self.assertIn("EstatusSAT", columnas)
        self.assertFalse(any(l.startswith("# EstatusSAT") for l in preambulo))
        self.assertFalse(any(l.startswith("# FechaConsultaSAT") for l in preambulo))
        self.assertEqual([f["EstatusSAT"] for f in filas], ["Vigente", "Vigente"])

    def test_preambulo_cancelados_n(self):
        rows = [_factura("A", "Cancelado"), _factura("B", "Cancelado"),
                _factura("C", "Vigente")]
        preambulo, _, _ = _csv("invoice_data", rows)
        self.assertIn("# Cancelados: 2", preambulo)
        self.assertIn("# Estatus SAT consultado: SI", preambulo)
        sin, _, _ = _csv("invoice_data", [_factura("A", "Vigente"), _factura("B", "")])
        self.assertFalse(any(l.startswith("# Cancelados") for l in sin))

    def test_cancelados_cuenta_uuid_distintos_no_filas(self):
        # Caso real: el mismo UUID cargado desde dos carpetas daba "2".
        rows = [_nomina(CANCELADA, "2026-10-02", 1.0, "Cancelado"),
                _nomina(CANCELADA.lower(), "2026-10-02", 1.0, "Cancelado"),
                _nomina("OTRO", "2026-10-09", 1.0, "Vigente")]
        pre, _, filas = _csv("nomina_data", rows)
        self.assertIn("# Cancelados: 1", pre)
        self.assertEqual(len(filas), 3)   # las filas no se quitan

    def test_consultado_no_cuando_nadie_verifico(self):
        preambulo, _, _ = _csv("invoice_data", [_factura("A"), _factura("B", "Error")])
        self.assertIn("# Estatus SAT consultado: NO", preambulo)

    def test_cancelado_manual_no_cuenta_como_consulta_al_sat(self):
        rows = [_factura("A", "Cancelado"), _factura("B", "")]
        pre, _, _ = _csv("invoice_data", rows)
        self.assertIn("# Estatus SAT consultado: NO", pre)
        rows[0]["Fecha Consulta SAT"] = "2026-11-17 10:30"
        pre, _, _ = _csv("invoice_data", rows)
        self.assertIn("# Estatus SAT consultado: SI", pre)

    def test_modo_todas_las_columnas_incluye_estatus(self):
        for tab, rows in (("invoice_data", [_factura("A", "Vigente")]),
                          ("nomina_data", [_nomina("N", "2026-10-02", 1.0, "Vigente")]),
                          ("pagos_data", [_pago("P", "Vigente")])):
            preambulo, columnas, filas = _csv(tab, rows, all_columns=True)
            self.assertIn("EstatusSAT", columnas, tab)
            self.assertIn("FechaConsultaSAT", columnas, tab)
            self.assertEqual(filas[0]["EstatusSAT"], "Vigente")

    def test_fecha_cancelacion_solo_si_hay_fuente_real(self):
        _, columnas, _ = _csv("invoice_data", [_factura("A", "Cancelado")])
        self.assertNotIn("FechaCancelacion", columnas)
        row = _factura("B", "Cancelado")
        row["Fecha Cancelacion"] = "2026-10-20"
        _, columnas, filas = _csv("invoice_data", [row, _factura("C", "Vigente")])
        self.assertIn("FechaCancelacion", columnas)
        self.assertEqual(filas[0]["FechaCancelacion"], "2026-10-20")

    def test_el_excel_de_nomina_no_gana_columnas(self):
        from cfdi_app.constants import INTERNAL_ONLY_FIELDS
        self.assertIn("Fecha Consulta SAT", INTERNAL_ONLY_FIELDS)
        self.assertIn("Fecha Cancelacion", INTERNAL_ONLY_FIELDS)


class _CacheTemporal(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache = ss.StatusCache(os.path.join(self._tmp.name, "c.sqlite"))

    def tearDown(self):
        self._tmp.cleanup()


class TestListaManual(_CacheTemporal):
    def test_cancelados_manual_marca_cancelado_sin_red(self):
        recs = [_nomina(CANCELADA.lower(), "2026-10-02", 1.0), _nomina("OTRO", "2026-10-09", 1.0)]
        n = ss.apply_cached_status(recs, self.cache, manual={CANCELADA: ""})
        self.assertEqual(n, 1)
        self.assertEqual(recs[0]["Estado SAT"], "Cancelado")
        self.assertEqual(recs[1]["Estado SAT"], "")

    def test_verify_records_no_consulta_los_manuales(self):
        recs = [_nomina(CANCELADA, "2026-10-02", 1.0)]
        resumen = ss.verify_records(recs, self.cache, transport=_red_prohibida,
                                    manual={CANCELADA: ""})
        self.assertEqual(recs[0]["Estado SAT"], "Cancelado")
        self.assertEqual(resumen["cancelado"], 1)
        self.assertEqual(resumen["consultados"], 0)
        # lo manual NO se guarda como si fuera respuesta del SAT
        self.assertIsNone(self.cache.get(CANCELADA))

    def test_el_sat_gana_sobre_la_lista_manual(self):
        self.cache.put(CANCELADA, {"estado": ss.VIGENTE})
        recs = [_nomina(CANCELADA, "2026-10-02", 1.0)]
        ss.apply_cached_status(recs, self.cache, manual={CANCELADA: ""})
        self.assertEqual(recs[0]["Estado SAT"], "Vigente")

    def test_force_consulta_y_si_no_hay_red_cae_a_la_lista(self):
        recs = [_nomina(CANCELADA, "2026-10-02", 1.0)]

        def roto(_e):
            raise OSError("sin red")
        with patch.object(ss.time, "sleep"):
            ss.verify_records(recs, self.cache, transport=roto, force=True,
                              manual={CANCELADA: ""})
        self.assertEqual(recs[0]["Estado SAT"], "Cancelado")

    def test_fecha_cancelacion_viene_de_la_lista_manual(self):
        recs = [_nomina(CANCELADA, "2026-10-02", 1.0)]
        ss.apply_cached_status(recs, self.cache, manual={CANCELADA: "2026-10-20"})
        self.assertEqual(recs[0]["Fecha Cancelacion"], "2026-10-20")

    def test_fecha_consulta_sale_del_cache_y_de_verify(self):
        ahora = datetime(2026, 11, 17, 10, 30, 45)
        self.cache.put("U1", {"estado": ss.CANCELADO}, now=ahora)
        recs = [_factura("U1")]
        ss.apply_cached_status(recs, self.cache, now=ahora + timedelta(minutes=5),
                               manual={})
        self.assertEqual(recs[0]["Fecha Consulta SAT"], "2026-11-17 10:30")
        nuevo = [_factura("U2")]
        ss.verify_records(nuevo, self.cache, manual={},
                          transport=lambda e: _resp(ss.VIGENTE))
        self.assertRegex(nuevo[0]["Fecha Consulta SAT"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")


def _resp(estado):
    return ("<a><Estado>%s</Estado><EsCancelable>x</EsCancelable>"
            "<EstatusCancelacion></EstatusCancelacion></a>" % estado)


class TestSettingsCanceladosManual(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig = (paths.BASE_APP_DIR, paths.REPORTS_DIR, paths.LAST_USED_DIR_FILE)
        paths.BASE_APP_DIR = self._tmp.name
        paths.REPORTS_DIR = os.path.join(self._tmp.name, "Reports")
        paths.LAST_USED_DIR_FILE = os.path.join(paths.REPORTS_DIR, "l.txt")

    def tearDown(self):
        paths.BASE_APP_DIR, paths.REPORTS_DIR, paths.LAST_USED_DIR_FILE = self._orig
        self._tmp.cleanup()

    def test_sembrado_por_defecto(self):
        self.assertEqual(settings.get_cancelados_manual(), {CANCELADA: ""})

    def test_acepta_lista_y_dict_y_normaliza(self):
        data = settings.load()
        data["cancelados_manual"] = ["abc", " def "]
        settings.save(data)
        self.assertEqual(settings.get_cancelados_manual(), {"ABC": "", "DEF": ""})
        data["cancelados_manual"] = {"abc": "2026-10-20"}
        settings.save(data)
        self.assertEqual(settings.get_cancelados_manual(), {"ABC": "2026-10-20"})
        data["cancelados_manual"] = 5
        settings.save(data)
        self.assertEqual(settings.get_cancelados_manual(), {})


class TestBaseIsn(unittest.TestCase):
    def _lineas(self, rows):
        pre, _, _ = _csv("nomina_data", rows)
        return [l for l in pre if "ISN" in l]

    def test_octubre_11026_40_con_cancelado_excluido(self):
        rows = [_nomina(CANCELADA, "2026-10-02", 2205.28, "Cancelado")]
        rows += [_nomina(f"P{i}", f"2026-10-{d}", 2205.28, "Vigente")
                 for i, d in enumerate(("02", "09", "16", "23", "30"))]
        self.assertEqual(self._lineas(rows),
                         ["# Base ISN 2026-10: 11026.40", "# ISN 3% 2026-10: 331"])

    def test_septiembre_19479_97_agrupa_por_fecha_de_pago_y_deduplica(self):
        rows = [_nomina(f"S{i}", f"2026-09-{10 + i:02d}", 2205.28, "Vigente")
                for i in range(8)]
        rows.append(_nomina("404B1FDB", "2026-09-30", 1837.73, "Vigente"))
        rows.append(dict(rows[0]))                      # mismo UUID en otra carpeta
        rows.append(_nomina(CANCELADA, "2026-09-25", 2205.28, "Cancelado"))
        self.assertEqual(self._lineas(rows),
                         ["# Base ISN 2026-09: 19479.97", "# ISN 3% 2026-09: 584"])

    def test_meses_separados_por_fecha_de_pago_no_por_emision(self):
        rows = [_nomina("A", "2026-09-30", 100.0), _nomina("B", "2026-10-02", 200.0)]
        self.assertEqual(self._lineas(rows), [
            "# Base ISN 2026-09: 100.00", "# ISN 3% 2026-09: 3",
            "# Base ISN 2026-10: 200.00", "# ISN 3% 2026-10: 6"])

    def test_sin_lineas_isn_en_facturas_ni_en_pagos(self):
        pre, _, _ = _csv("invoice_data", [_factura("A", "Vigente"), _factura("B", "Vigente")])
        self.assertFalse(any("ISN" in l for l in pre))

    def test_modo_todas_las_columnas_conserva_el_isn(self):
        pre, _, _ = _csv("nomina_data", [_nomina("A", "2026-10-02", 100.0)], True)
        self.assertIn("# Base ISN 2026-10: 100.00", pre)


class TestPreguntaAntesDeExportarCsv(unittest.TestCase):
    """Dialogo modal solo desde el clic del usuario; aqui siempre reemplazado."""

    def setUp(self):
        from test_export_csv import _ExportCsvTestCase

        class _Base(_ExportCsvTestCase):
            def runTest(self):
                pass
        self.base = _Base()
        self.base.setUp()
        self.window = self.base.window
        # Espia sobre el reemplazo que ya puso tests/conftest.py.
        self._ask = patch.object(type(self.window), "_preguntar_estatus_sat_csv",
                                 return_value="desconocido")
        self.mock_ask = self._ask.start()

    def tearDown(self):
        self._ask.stop()
        self.base.tearDown()

    def _exportar(self, ruta):
        with patch("cfdi_app.ui.main_window.QFileDialog.getSaveFileName",
                   return_value=(ruta, "Columnas del visor (*.csv)")) as dlg:
            self.window.on_export_csv_clicked()
        return dlg

    def test_pregunta_cuando_hay_filas_sin_estatus_y_exporta_con_desconocido(self):
        self.mock_ask.return_value = "desconocido"
        ruta = os.path.join(self.base._tmp.name, "a.csv")
        self._exportar(ruta)
        self.assertTrue(self.mock_ask.called)
        self.assertTrue(os.path.exists(ruta))

    def test_cancelar_no_abre_dialogo_de_guardado_ni_exporta(self):
        self.mock_ask.return_value = "cancelar"
        ruta = os.path.join(self.base._tmp.name, "b.csv")
        dlg = self._exportar(ruta)
        dlg.assert_not_called()
        self.assertFalse(os.path.exists(ruta))

    def test_verificar_ahora_lanza_la_verificacion_y_no_exporta(self):
        self.mock_ask.return_value = "verificar"
        ruta = os.path.join(self.base._tmp.name, "c.csv")
        with patch.object(type(self.window), "_iniciar_verificacion_sat") as verif:
            dlg = self._exportar(ruta)
        verif.assert_called_once_with(automatica=False)
        dlg.assert_not_called()
        self.assertFalse(os.path.exists(ruta))

    def test_sin_pregunta_si_todo_tiene_estatus(self):
        for lista in (self.window._last_result.invoice_data,
                      self.window._last_result.nomina_data,
                      self.window._last_result.pagos_data):
            for r in lista:
                r["Estado SAT"] = "Vigente"
        self.window.results_view.set_result(self.window._last_result)
        self.mock_ask.reset_mock()
        ruta = os.path.join(self.base._tmp.name, "d.csv")
        self._exportar(ruta)
        self.mock_ask.assert_not_called()
        self.assertTrue(os.path.exists(ruta))


if __name__ == "__main__":
    unittest.main()
