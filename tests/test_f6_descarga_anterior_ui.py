"""F6: pantalla anterior de descarga, de punta a punta, con clics y sin red."""
import os
import sys
import uuid as uuidlib

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

import efirma_sintetica as fs
from sat_falso import SatFalso, cfdi, hacer_zip
from cfdi_app import paths, settings
from cfdi_app.sat_descarga import cliente
from cfdi_app.sat_descarga import solicitudes as sol
from cfdi_app.ui import descarga_anterior as descarga_page
from cfdi_app.ui.main_window import PAGE_DESCARGA, PAGE_MODULO, MainWindow

_app = QApplication.instance() or QApplication(sys.argv)
UUID = str(uuidlib.UUID(int=0xA1))


def esperar(condicion, ms=8000):
    loop, limite = QEventLoop(), QTimer()
    limite.setSingleShot(True)
    limite.timeout.connect(loop.quit)
    limite.start(ms)
    while not condicion() and limite.isActive():
        loop.processEvents(QEventLoop.AllEvents, 20)
    assert condicion(), "no termino a tiempo"


@pytest.fixture
def sat(monkeypatch):
    falso = SatFalso(
        paquetes={"P": hacer_zip({"a.xml": cfdi(UUID, "2026-01-05T10:00:00", "BBB010101BBB", fs.RFC)})},
        verificaciones=[(2, 5000, 0, []), (3, 5000, 1, ["P"])])
    real = cliente.ClienteSat
    monkeypatch.setattr(descarga_page, "ClienteSat",
                        lambda firma: real(firma, transporte=falso, dormir=lambda _s: None))
    return falso


@pytest.fixture
def ventana(sat):
    settings.set_descarga_anterior(True)
    w = MainWindow()
    w.show_descarga_page()
    yield w
    w.close()


def abrir_efirma(pagina, carpeta, contrasena=fs.CONTRASENA, autorizar=True):
    cer, key = fs.crear(carpeta)
    pagina._poner_cer(cer)
    pagina.key_edit.setText(key)
    pagina.consentimiento_chk.setChecked(autorizar)
    pagina.password_edit.setText(contrasena)
    pagina.abrir_btn.click()


def pedir_recibidas(pagina, anio, mes):
    pagina.emitidas_chk.setChecked(False)
    pagina.anio_combo.setCurrentText(str(anio))
    pagina.mes_btns[mes - 1].setChecked(True)
    pagina.solicitar_btn.click()


def test_de_la_efirma_al_xml_en_la_boveda(ventana, tmp_path):
    p = ventana.descarga_page
    assert ventana._stack.currentIndex() == PAGE_DESCARGA
    assert not p.solicitar_btn.isEnabled()
    abrir_efirma(p, tmp_path)
    assert p.password_edit.text() == "" and "✓" in p.efirma_label.text()

    pedir_recibidas(p, 2026, 1)
    assert p.ocupada and not ventana.move_vault_action.isEnabled()
    esperar(lambda: not p.ocupada)
    assert ventana.move_vault_action.isEnabled()
    assert p.modelo.item(0, 4).text() == "En espera del SAT"

    p._revision_automatica()          # lo que dispara el reloj cada 2 minutos
    esperar(lambda: not p.ocupada)
    assert p.modelo.item(0, 4).text() == "Archivada"
    assert os.path.isfile(os.path.join(
        settings.get_vault_root(), fs.RFC, "Recibidas", "2026", "01", f"{UUID}.xml"))
    assert ventana.vault_sidebar._model.rowCount() == 0
    ventana.show_module_page()        # al entrar, el arbol ya trae lo nuevo
    assert ventana.vault_sidebar._model.item(0).text() == fs.RFC


def test_en_la_boveda_no_se_recarga_solo_para_no_perder_lo_marcado(ventana, monkeypatch):
    ventana.show_module_page()
    recargas = []
    monkeypatch.setattr(ventana.vault_sidebar, "reload", lambda: recargas.append(1))
    ventana.on_boveda_actualizada(3)
    assert ventana._stack.currentIndex() == PAGE_MODULO and not recargas
    assert "Recargar" in ventana.log_view.toPlainText()


@pytest.mark.parametrize("cambios, texto", [
    ({"contrasena": "mala"}, "no abre"), ({"autorizar": False}, "autorización")])
def test_efirma_que_no_abre_no_habilita_nada(ventana, sat, tmp_path, cambios, texto):
    p = ventana.descarga_page
    abrir_efirma(p, tmp_path, **cambios)
    assert texto in p.efirma_label.text() and p.password_edit.text() == ""
    assert p._cliente is None and not p.revisar_btn.isEnabled() and sat.llamadas == []


def test_recuerda_rutas_y_consentimiento_pero_no_la_contrasena(ventana, tmp_path):
    abrir_efirma(ventana.descarga_page, tmp_path)
    for raiz, _d, archivos in os.walk(paths.BASE_APP_DIR):
        for nombre in archivos:
            with open(os.path.join(raiz, nombre), "rb") as f:
                assert fs.CONTRASENA.encode() not in f.read()
    settings.set_last_rfc(fs.RFC)
    otra = descarga_page.DescargaPage()
    assert otra.cer_edit.text().endswith("fiel.cer") and otra.consentimiento_chk.isChecked()
    assert otra._cliente is None and otra.password_edit.text() == ""


def test_al_reabrir_la_efirma_retoma_lo_pendiente(ventana, sat, tmp_path):
    p = ventana.descarga_page
    p.bitacora.agregar("folio-viejo", fs.RFC, "Recibidas", "2026-01")
    p._refrescar()
    assert fs.RFC in p.estado_label.text()      # pide abrir esa e.firma
    abrir_efirma(p, tmp_path)
    esperar(lambda: not p.ocupada)
    assert "folio-viejo" in sat.cuerpos("VerificaSolicitudDescarga")[0]


def test_mudanza_de_boveda_bloquea_la_descarga(ventana, tmp_path):
    p = ventana.descarga_page
    abrir_efirma(p, tmp_path)
    ventana._vault_move_busy = True
    ventana._apply_state(ventana._state)
    assert not p.revisar_btn.isEnabled()
    ventana._vault_move_busy = False
    ventana._apply_state(ventana._state)
    assert p.revisar_btn.isEnabled()


def test_fallo_inesperado_libera_la_pagina(ventana, tmp_path, monkeypatch):
    p = ventana.descarga_page
    abrir_efirma(p, tmp_path)

    def truena(_self):
        raise RuntimeError("algo raro")
    monkeypatch.setattr("cfdi_app.sat_descarga.servicio.ServicioDescarga.revisar", truena)
    p.revisar_btn.click()
    esperar(lambda: not p.ocupada)
    assert "algo raro" in p.log_view.toPlainText()


def test_cerrar_la_app_a_media_descarga_no_truena(ventana, sat, tmp_path):
    p = ventana.descarga_page
    abrir_efirma(p, tmp_path)
    pedir_recibidas(p, 2026, 1)
    ventana.close()
    assert p._thread is None or not p._thread.isRunning()
    assert {s["estado"] for s in p.bitacora.listar()} <= {
        sol.POR_PEDIR, sol.ENVIANDO, sol.EN_PROCESO}


def test_la_linea_de_avance_cuenta_lo_pedido_y_como_termina(ventana, tmp_path):
    p = ventana.descarga_page
    abrir_efirma(p, tmp_path)
    assert p.avance_bar.isHidden() and p.avance_label.isHidden()

    pasos = []
    pedir_recibidas(p, 2026, 1)
    p._worker.avance.connect(lambda t, h, n: pasos.append(t))
    esperar(lambda: not p.ocupada)
    assert any("Recibidas 2026-01" in t for t in pasos)
    assert not p.avance_bar.isHidden()
    assert "0 de 1 solicitudes terminadas" in p.avance_label.text()
    assert "próxima revisión en" in p.avance_label.text()
    assert (p.avance_bar.value(), p.avance_bar.maximum()) == (0, 1)

    p._revision_automatica()
    esperar(lambda: not p.ocupada)
    assert "Terminado: 1 XML nuevos" in p.avance_label.text()
    assert (p.avance_bar.value(), p.avance_bar.maximum()) == (1, 1)

    p.abrir_btn.click()               # "Cerrar" la e.firma
    assert p.avance_bar.isHidden() and p.avance_label.isHidden()


def test_el_paso_en_curso_pinta_la_barra(ventana):
    p = ventana.descarga_page
    p._on_avance("Guardando XML: 25 de 80", 25, 80)
    assert (p.avance_bar.value(), p.avance_bar.maximum()) == (25, 80)
    p._on_avance("Bajando del SAT…", 0, 0)
    assert (p.avance_bar.minimum(), p.avance_bar.maximum()) == (0, 0)
