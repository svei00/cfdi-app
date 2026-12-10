"""F2.11 Fase 7 (D65): verificacion SAT automatica al cargar, orden de botones,
guardado deshabilitado mientras verifica y resultados tardios ignorados.

Sin red: `sat_status.verify_records` se reemplaza por un doble (o se deja el
real con urlopen bloqueado por tests/conftest.py)."""
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QLayout, QPushButton  # noqa: E402

from cfdi_app import core, sat_status, settings  # noqa: E402
from cfdi_app.ui.main_window import MainWindow  # noqa: E402
from cfdi_app.ui.state import AppState  # noqa: E402

FIXTURE_DIR = os.path.join(REPO_ROOT, "XML-Test")
_app = QApplication.instance() or QApplication([])


def _resumen(**kw):
    base = {"vigente": 0, "cancelado": 0, "no_encontrado": 0, "error": 0,
            "consultados": 0, "de_cache": 0, "problemas": []}
    base.update(kw)
    return base


def _esperar(condicion, segundos=10):
    fin = time.time() + segundos
    while time.time() < fin:
        QCoreApplication.processEvents()
        if condicion():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return condicion()


class _Base(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow()
        self.result = core.process_path(FIXTURE_DIR)
        self.window._last_result = self.result
        self.window.results_view.set_result(self.result)
        self.window._apply_state(AppState.DONE)

    def tearDown(self):
        _esperar(lambda: not self.window._status_busy, 5)
        self.window.deleteLater()

    def _botones_guardado(self):
        w = self.window
        return (w.save_btn, w.save_filtered_btn, w.export_csv_action)


class TestOrdenDeBotones(_Base):
    def test_orden_de_la_fila_de_acciones(self):
        page = self.window.admin_page
        textos = None
        for layout in page.findChildren(QLayout) + [page.layout()]:
            botones = [layout.itemAt(j).widget() for j in range(layout.count())
                       if isinstance(layout.itemAt(j).widget(), QPushButton)]
            if page.process_btn in botones:
                textos = [b.text() for b in botones]
        self.assertEqual(textos, [
            "Procesar", "Verificar estatus SAT", "Guardar Excel…",
            "Guardar filtrado…", "Desglose del lote…", "Abrir archivo",
            "Abrir carpeta"])


class TestAjuste(_Base):
    def test_default_true_y_se_guarda_en_settings(self):
        # conftest apaga el GETTER para las pruebas; el default se lee del
        # archivo (temporal) con load().
        self.assertTrue(settings.load()["verificar_sat_al_cargar"])
        settings.set_verificar_sat_al_cargar(False)
        self.assertFalse(settings.load()["verificar_sat_al_cargar"])
        settings.set_verificar_sat_al_cargar(True)
        self.assertTrue(settings.load()["verificar_sat_al_cargar"])

    def test_la_casilla_del_menu_escribe_el_ajuste(self):
        accion = self.window.verificar_sat_al_cargar_action
        self.assertTrue(accion.isCheckable())
        accion.setChecked(False)          # (arranca desmarcada por conftest)
        accion.setChecked(True)
        self.assertTrue(settings.load()["verificar_sat_al_cargar"])
        accion.setChecked(False)
        self.assertFalse(settings.load()["verificar_sat_al_cargar"])


class TestVerificacionAutomatica(_Base):
    def _cargar(self):
        """Simula el final de una carga (slot on_result) con el ajuste ON."""
        with patch.object(settings, "get_verificar_sat_al_cargar",
                          return_value=True):
            self.window.on_result(self.result)

    def test_con_el_ajuste_on_se_lanza_tras_la_carga(self):
        llamadas = []

        def falso(records, cache, force=False, on_progress=None, **kw):
            llamadas.append(list(records))
            records[0]["Estado SAT"] = "Cancelado"
            return _resumen(vigente=len(records) - 1, cancelado=1,
                            problemas=[("UUID-X", "Cancelado")])
        with patch.object(sat_status, "verify_records", falso):
            self._cargar()
            self.assertTrue(self.window._status_busy)
            self.assertTrue(_esperar(lambda: not self.window._status_busy))
        self.assertEqual(len(llamadas), 1)
        log = self.window.log_view.toPlainText()
        self.assertIn("Verificando estatus SAT en segundo plano", log)
        self.assertIn("Cancelados: 1", log)
        self.assertIn("Cancelado: UUID-X", log)

    def test_con_el_ajuste_off_no_se_lanza(self):
        with patch.object(sat_status, "verify_records",
                          side_effect=AssertionError("no debe correr")):
            self.window.on_result(self.result)   # conftest: ajuste OFF
        self.assertFalse(self.window._status_busy)

    def test_el_boton_manual_sigue_funcionando(self):
        with patch.object(sat_status, "verify_records",
                          lambda r, c, **k: _resumen(vigente=len(r))):
            self.window.on_verify_sat_clicked()
            self.assertTrue(_esperar(lambda: not self.window._status_busy))
        log = self.window.log_view.toPlainText()
        self.assertIn("Verificando estatus ante el SAT", log)
        self.assertIn("El estatus es el de HOY", log)

    def test_guardado_deshabilitado_mientras_verifica_y_se_reactiva(self):
        soltar = threading.Event()

        def lento(records, cache, **kw):
            soltar.wait(10)
            return _resumen(vigente=len(records))
        with patch.object(sat_status, "verify_records", lento):
            self._cargar()
            for b in self._botones_guardado():
                self.assertFalse(b.isEnabled())
            # los manejadores tambien se niegan (atajos, llamadas directas)
            with patch("cfdi_app.ui.main_window.QFileDialog.getSaveFileName") as dlg:
                self.window.on_save_clicked()
                self.window.on_export_csv_clicked()
                self.window.on_save_filtered_clicked()
            dlg.assert_not_called()
            soltar.set()
            self.assertTrue(_esperar(lambda: not self.window._status_busy))
        self.assertTrue(self.window.save_btn.isEnabled())
        self.assertTrue(self.window.export_csv_action.isEnabled())

    def test_se_reactiva_si_el_worker_falla(self):
        def roto(records, cache, **kw):
            raise RuntimeError("boom")
        with patch.object(sat_status, "verify_records", roto):
            self._cargar()
            self.assertTrue(_esperar(lambda: not self.window._status_busy))
        self.assertIn("ERROR al verificar el estatus SAT",
                      self.window.log_view.toPlainText())
        self.assertTrue(self.window.save_btn.isEnabled())
        self.assertTrue(self.window.export_csv_action.isEnabled())

    def test_sin_red_una_linea_y_todo_sigue_habilitado(self):
        # verify_records REAL con urlopen bloqueado por conftest -> todo Error.
        with patch.object(sat_status.time, "sleep", lambda s: None):
            self._cargar()
            self.assertTrue(_esperar(lambda: not self.window._status_busy, 30))
        log = self.window.log_view.toPlainText()
        self.assertEqual(log.count("No se pudo consultar el estatus SAT"), 1)
        self.assertTrue(self.window.save_btn.isEnabled())
        self.assertTrue(self.window.export_csv_action.isEnabled())
        estados = {r.get("Estado SAT") for r in self.result.invoice_data}
        self.assertTrue(estados <= {"", "Error"})

    def test_resultado_de_un_lote_anterior_se_ignora(self):
        soltar = threading.Event()
        vistos = []

        def lento(records, cache, **kw):
            vistos.append(list(records))
            if len(vistos) == 1:
                soltar.wait(10)
            return _resumen(vigente=len(records))
        with patch.object(sat_status, "verify_records", lento):
            self._cargar()                                   # lote A en curso
            lote_b = core.ProcessResult()
            lote_b.invoice_data = [dict(r) for r in self.result.invoice_data[:2]]
            lote_b.all_parsed_data = list(lote_b.invoice_data)
            self.window._last_result = lote_b                # llega otro lote
            with patch.object(self.window.results_view, "set_result") as refrescar:
                self.window._iniciar_verificacion_sat(automatica=True)  # queda pendiente
                self.assertTrue(self.window._verificacion_pendiente)
                soltar.set()
                self.assertTrue(_esperar(
                    lambda: len(vistos) == 2 and not self.window._status_busy))
        # el resultado de A no se aplico al visor del lote nuevo...
        self.assertEqual(refrescar.call_count, 1)    # solo la verificacion de B
        # ...y el lote nuevo se verifico despues, con SUS records.
        self.assertEqual(len(vistos[1]), len(lote_b.invoice_data))
        self.assertFalse(self.window._status_busy)
        self.assertFalse(self.window._verificacion_pendiente)

    def test_status_busy_no_se_queda_pegado_tras_cargar_otro_lote(self):
        soltar = threading.Event()
        with patch.object(sat_status, "verify_records",
                          lambda r, c, **k: (soltar.wait(10), _resumen())[1]):
            self._cargar()
            self.window._last_result = None            # _start_processing
            soltar.set()
            self.assertTrue(_esperar(lambda: not self.window._status_busy))
        self.assertFalse(self.window._status_busy)
        self.assertIsNone(self.window._status_batch)


class TestEtiquetaEstadoSat(_Base):
    """La verificacion automatica no puede ser invisible: una etiqueta bajo la
    barra de progreso dice que esta pasando y cual fue el resultado."""

    def _cargar(self):
        with patch.object(settings, "get_verificar_sat_al_cargar",
                          return_value=True):
            self.window.on_result(self.result)

    def test_oculta_antes_de_cualquier_verificacion(self):
        self.assertTrue(self.window.sat_status_label.isHidden())

    def test_visible_mientras_verifica_y_resumen_al_terminar(self):
        soltar = threading.Event()

        def lento(records, cache, **kw):
            soltar.wait(10)
            records[0]["Estado SAT"] = "Cancelado"
            return _resumen(vigente=len(records) - 1, cancelado=1,
                            problemas=[("UUID-X", "Cancelado")])
        with patch.object(sat_status, "verify_records", lento):
            self._cargar()
            etiqueta = self.window.sat_status_label
            self.assertFalse(etiqueta.isHidden())
            self.assertIn("Verificando ante el SAT", etiqueta.text())
            soltar.set()
            self.assertTrue(_esperar(lambda: not self.window._status_busy))
        self.assertFalse(etiqueta.isHidden())
        self.assertIn("Estatus SAT verificado", etiqueta.text())
        self.assertIn("1 cancelados", etiqueta.text())

    def test_muestra_el_avance_de_a_cuantos_van(self):
        self.window._status_batch = self.window._last_result
        self.window.on_status_progress(3, 12)
        self.assertIn("3 de 12", self.window.sat_status_label.text())

    def test_sin_red_dice_que_no_se_pudo_consultar(self):
        with patch.object(sat_status.time, "sleep", lambda s: None):
            self._cargar()
            self.assertTrue(_esperar(lambda: not self.window._status_busy, 30))
        texto = self.window.sat_status_label.text()
        self.assertIn("No se pudo consultar el SAT", texto)

    def test_si_el_worker_falla_la_etiqueta_lo_dice(self):
        def roto(records, cache, **kw):
            raise RuntimeError("boom")
        with patch.object(sat_status, "verify_records", roto):
            self._cargar()
            self.assertTrue(_esperar(lambda: not self.window._status_busy))
        self.assertIn("No se pudo verificar", self.window.sat_status_label.text())

    def test_una_carga_nueva_borra_el_mensaje_del_lote_anterior(self):
        with patch.object(sat_status, "verify_records",
                          lambda r, c, **k: _resumen(vigente=len(r))):
            self._cargar()
            self.assertTrue(_esperar(lambda: not self.window._status_busy))
        self.assertFalse(self.window.sat_status_label.isHidden())
        self.window._apply_state(AppState.PROCESSING)
        self.assertTrue(self.window.sat_status_label.isHidden())

    def test_con_el_ajuste_off_no_aparece(self):
        self.window.on_result(self.result)   # conftest: ajuste OFF
        self.assertTrue(self.window.sat_status_label.isHidden())


if __name__ == "__main__":
    unittest.main()
