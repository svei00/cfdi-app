"""F6: Clientes y la pantalla nueva de descarga, con clics y sin red."""
import os
import sys
import uuid as uuidlib
from datetime import date

import pytest
from PySide6.QtCore import QEventLoop, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

import efirma_sintetica as fs
from sat_falso import SatFalso, cfdi, hacer_zip
from cfdi_app import paths, settings
from cfdi_app.clientes import credenciales as cred
from cfdi_app.clientes import datos
from cfdi_app.sat_descarga import cliente, periodos, servicio
from cfdi_app.sat_descarga import solicitudes as sol
from cfdi_app.ui import descarga_page
from cfdi_app.ui.main_window import (
    PAGE_CLIENTE, PAGE_CLIENTES, PAGE_DESCARGA, MainWindow,
)
from cfdi_app.ui.selector_periodo import SelectorPeriodo

_app = QApplication.instance() or QApplication(sys.argv)
UUID = str(uuidlib.UUID(int=0xB2))
ANIO = servicio.ahora_centro().year - 1       # un enero que ya cerro
OTRO = "BBB010101BBB"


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
        paquetes={"P": hacer_zip({"a.xml": cfdi(UUID, f"{ANIO}-01-05T10:00:00", OTRO, fs.RFC)})},
        verificaciones=[(2, 5000, 0, []), (3, 5000, 1, ["P"])])
    real = cliente.ClienteSat
    monkeypatch.setattr(descarga_page, "ClienteSat",
                        lambda firma: real(firma, transporte=falso, dormir=lambda _s: None))
    return falso


@pytest.fixture
def ventana(sat):
    w = MainWindow()
    w.show()            # las paginas se refrescan al mostrarse
    yield w
    w.close()


def llenar_alta(ventana, carpeta, rfc=fs.RFC, contrasena=fs.CONTRASENA,
                autorizar=True, nombre="fiel"):
    ventana.show_cliente_form("")
    form = ventana.cliente_form
    cer, key = fs.crear(carpeta, rfc=rfc, nombre=nombre)
    form._poner_cer(cer)
    form.key_edit.setText(key)
    form.password_edit.setText(contrasena)
    form.consentimiento_chk.setChecked(autorizar)
    return form


def pedir_enero(pagina):
    pagina.emitidas_chk.setChecked(False)
    pagina.selector.poner_anio(ANIO)
    pagina.selector.alternar_mes(1)
    pagina.pedir_btn.click()


def libre(pagina):
    return lambda: not pagina.ocupada


def test_sin_clientes_invita_a_dar_de_alta(ventana):
    ventana.show_descarga_page()
    p = ventana.descarga_page
    assert p.nueva_stack.currentIndex() == 0
    p.primer_cliente_btn.click()
    assert ventana._stack.currentIndex() == PAGE_CLIENTE
    assert ventana.inicio_page.aviso.isHidden()


def test_del_alta_al_xml_en_la_boveda(ventana, tmp_path):
    form = llenar_alta(ventana, tmp_path)
    assert fs.RFC in form.quien_label.text() and "vigente" in form.vigencia_label.text()
    form.probar_btn.click()
    assert "✓" in form.password_label.text()
    form.descargar_btn.click()

    p = ventana.descarga_page
    assert ventana._stack.currentIndex() == PAGE_DESCARGA
    assert p.rfc_elegido() == fs.RFC and p.abiertas() == (fs.RFC,)
    assert not p.abierta_label.isHidden() and p.password_edit.isHidden()
    assert form.password_edit.text() == ""
    assert not p.pedir_btn.isEnabled()          # falta elegir fechas

    pedir_enero(p)
    assert p.vistas.currentIndex() == 1 and "1" in p.solicitudes_tab.text()
    esperar(libre(p))
    assert p.modelo.item(0, 2).text().endswith("En espera")
    assert "0 de 1 solicitudes terminadas" in p.avance_label.text()
    assert p.cuenta_label.text().startswith("Próxima revisión en")

    p._revision_automatica()          # lo que dispara el reloj cada 2 minutos
    esperar(libre(p))
    assert p.modelo.item(0, 2).text().endswith("En la bóveda")
    assert "Terminado: 1 XML nuevos" in p.avance_label.text()
    assert os.path.isfile(os.path.join(
        settings.get_vault_root(), fs.RFC, "Recibidas", str(ANIO), "01", f"{UUID}.xml"))
    p.mostrar(0)
    p.selector.poner_anio(ANIO)
    p._al_cambiar_eleccion()
    assert "✓" in p.selector.mes_btns[0].text()
    assert "✓" not in p.selector.mes_btns[1].text()


def test_la_contrasena_de_la_efirma_no_queda_en_disco(ventana, tmp_path):
    llenar_alta(ventana, tmp_path).guardar_btn.click()
    assert ventana._stack.currentIndex() == PAGE_CLIENTES
    for raiz, _d, archivos in os.walk(paths.BASE_APP_DIR):
        for nombre in archivos:
            with open(os.path.join(raiz, nombre), "rb") as f:
                assert fs.CONTRASENA.encode() not in f.read()
    assert datos.bitacora().tiene_consentimiento(fs.RFC)


@pytest.mark.parametrize("cambios, texto", [
    ({"contrasena": "mala"}, "no abre"), ({"autorizar": False}, "autorización")])
def test_alta_que_no_pasa_no_guarda_nada(ventana, tmp_path, cambios, texto):
    form = llenar_alta(ventana, tmp_path, **cambios)
    form.guardar_btn.click()
    assert texto in form.error_label.text()
    assert datos.catalogo().listar() == []


def test_clientes_muestra_vigencia_ciec_y_carpetas_sin_alta(ventana, tmp_path):
    os.makedirs(os.path.join(settings.get_vault_root(), OTRO, "Recibidas"))
    form = llenar_alta(ventana, tmp_path)
    form.ciec_edit.setText("secreta1")
    form.guardar_btn.click()
    pagina = ventana.clientes_page
    filas = {pagina.modelo.item(i, 0).text(): [pagina.modelo.item(i, c).text()
             for c in range(5)] for i in range(pagina.modelo.rowCount())}
    assert filas[fs.RFC][2].startswith("✓") and filas[fs.RFC][3] == "✓"
    assert filas[OTRO][2] == "Sin e.firma" and "bóveda" in filas[OTRO][4]

    pagina.seleccionar(OTRO)          # sin e.firma: descargar lleva a darsela
    pagina.descargar_btn.click()
    assert ventana._stack.currentIndex() == PAGE_CLIENTE

    ventana.show_cliente_form(fs.RFC)
    assert not form.ciec_estado.isHidden() and form.ciec_edit.isHidden()
    form.ciec_borrar_btn.click()
    form.guardar_btn.click()
    assert not datos.credenciales().tiene(fs.RFC, cred.CIEC)


def test_al_editar_no_acepta_el_certificado_de_otro(ventana, tmp_path):
    llenar_alta(ventana, tmp_path).guardar_btn.click()
    ventana.show_cliente_form(fs.RFC)
    form = ventana.cliente_form
    cer, _key = fs.crear(tmp_path, rfc=OTRO, nombre="ajena")
    form._poner_cer(cer)
    assert OTRO in form.vigencia_label.text()
    form.guardar_btn.click()
    assert [c["rfc"] for c in datos.catalogo().listar()] == [fs.RFC]


def test_quitar_cliente_pregunta_y_no_toca_archivos(ventana, tmp_path, monkeypatch):
    llenar_alta(ventana, tmp_path).guardar_btn.click()
    ventana.show_cliente_form(fs.RFC)
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.No)
    ventana.cliente_form.quitar_btn.click()
    assert datos.catalogo().obtener(fs.RFC)
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.Yes)
    ventana.cliente_form.quitar_btn.click()
    assert datos.catalogo().listar() == [] and os.path.isfile(tmp_path / "fiel.cer")
    assert ventana.descarga_page.nueva_stack.currentIndex() == 0


def test_contrasena_mala_al_pedir_no_anota_nada(ventana, sat, tmp_path):
    llenar_alta(ventana, tmp_path).guardar_btn.click()
    ventana.show_descarga_page()
    p = ventana.descarga_page
    p.password_edit.setText("mala")
    pedir_enero(p)
    assert "no abre" in p.detalle_label.text() and p.password_edit.text() == ""
    assert p.bitacora.listar() == [] and p.abiertas() == () and sat.llamadas == []

    p.password_edit.setText(fs.CONTRASENA)
    p.pedir_btn.click()
    assert p.abiertas() == (fs.RFC,)
    esperar(libre(p))
    assert sat.cuerpos("SolicitaDescargaRecibidos")


def test_lo_pendiente_queda_en_pausa_y_se_retoma(ventana, sat, tmp_path):
    llenar_alta(ventana, tmp_path).guardar_btn.click()
    p = ventana.descarga_page
    p.bitacora.agregar("folio-viejo", fs.RFC, "Recibidas", f"{ANIO}-01")
    ventana.show_inicio_page()
    assert not ventana.inicio_page.aviso.isHidden()
    assert fs.RFC in ventana.inicio_page.aviso_detalle.text()
    ventana.inicio_page.open_requests.emit()
    assert ventana._stack.currentIndex() == PAGE_DESCARGA and p.vistas.currentIndex() == 1
    assert not p.pausa_marco.isHidden() and p.modelo.item(0, 2).text().endswith("En pausa")

    p.pausa_edit.setText(fs.CONTRASENA)
    p.pausa_btn.click()
    esperar(libre(p))
    assert p.pausa_marco.isHidden()
    assert "folio-viejo" in sat.cuerpos("VerificaSolicitudDescarga")[0]


def test_quitar_al_cliente_ya_no_insiste_con_lo_pendiente(ventana, tmp_path, monkeypatch):
    llenar_alta(ventana, tmp_path).guardar_btn.click()
    p = ventana.descarga_page
    p.bitacora.agregar("folio-viejo", fs.RFC, "Recibidas", f"{ANIO}-01")
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.Yes)
    ventana.show_cliente_form(fs.RFC)
    ventana.cliente_form.quitar_btn.click()
    ventana.show_inicio_page()
    ventana.show_solicitudes()
    assert ventana.inicio_page.aviso.isHidden() and p.pausa_marco.isHidden()


def test_dos_efirmas_abiertas_se_atienden_las_dos(ventana, sat, tmp_path):
    sat.verificaciones = [(1, 5000, 0, [])]
    llenar_alta(ventana, tmp_path).descargar_btn.click()
    p = ventana.descarga_page
    pedir_enero(p)
    llenar_alta(ventana, tmp_path, rfc=OTRO, nombre="fiel2").descargar_btn.click()
    assert p.rfc_elegido() == OTRO
    pedir_enero(p)
    esperar(lambda: not p.ocupada and len(sat.cuerpos("SolicitaDescargaRecibidos")) == 2)
    assert set(p.abiertas()) == {fs.RFC, OTRO}
    assert {s["estado"] for s in p.bitacora.listar()} == {sol.EN_PROCESO}
    p.cerrar_efirma(OTRO)
    assert p.abiertas() == (fs.RFC,) and not p.pausa_marco.isHidden()


def test_mudanza_de_boveda_bloquea_pedir(ventana, tmp_path):
    llenar_alta(ventana, tmp_path).descargar_btn.click()
    p = ventana.descarga_page
    p.selector.alternar_mes(1)
    assert p.pedir_btn.isEnabled()
    ventana._vault_move_busy = True
    ventana._apply_state(ventana._state)
    assert not p.pedir_btn.isEnabled() and not p.revisar_btn.isEnabled()


def test_cerrar_la_app_a_media_descarga_no_truena(ventana, tmp_path):
    llenar_alta(ventana, tmp_path).descargar_btn.click()
    p = ventana.descarga_page
    pedir_enero(p)
    ventana.close()
    assert p._thread is None or not p._thread.isRunning()
    assert {s["estado"] for s in p.bitacora.listar()} <= {
        sol.POR_PEDIR, sol.ENVIANDO, sol.EN_PROCESO}


def test_el_menu_puede_regresar_a_la_pantalla_anterior(ventana, monkeypatch):
    monkeypatch.setattr(QMessageBox, "information", lambda *_a: None)
    ventana.old_download_action.trigger()
    assert settings.get_descarga_anterior()


class PortalFalso(QWidget):
    terminado = Signal(int)
    cerrado = Signal()

    def __init__(self, rfc, tipos, pedidos, padre):
        super().__init__(padre)
        self.rfc, self.completo, self.resumen = rfc, False, ""
        self.datos = (rfc, tipos, pedidos)


def test_sin_efirma_se_da_de_alta_y_va_por_el_portal(ventana, sat, monkeypatch):
    abiertos = []
    monkeypatch.setattr(descarga_page, "crear_portal",
                        lambda *a: abiertos.append(PortalFalso(*a)) or abiertos[-1])
    ventana.show_cliente_form("")
    form = ventana.cliente_form
    form.rfc_edit.setText(OTRO.lower())
    form.ciec_edit.setText("clave-del-sat")
    form.guardar_btn.click()
    assert "autorización" in form.error_label.text()
    form.consentimiento_chk.setChecked(True)
    form.descargar_btn.click()

    p = ventana.descarga_page
    assert ventana._stack.currentIndex() == PAGE_DESCARGA and p.rfc_elegido() == OTRO
    assert "portal" in p.cliente_combo.currentText()
    assert p.pedir_btn.text() == "Abrir el portal del SAT" and p.password_edit.isHidden()
    pedir_enero(p)
    assert abiertos[0].datos == (OTRO, ["Recibidas"], [f"{ANIO}-01"])
    assert p.portal_activo and not ventana.move_vault_action.isEnabled()
    assert p.vistas.currentWidget() is abiertos[0] and not p.portal_tab.isHidden()
    assert p.bitacora.listar() == [] and sat.llamadas == []
    abiertos[0].terminado.emit(0)
    assert not p.portal_activo and ventana.move_vault_action.isEnabled()
    abiertos[0].cerrado.emit()
    assert p.portal_tab.isHidden() and p.vistas.currentIndex() == descarga_page.NUEVA


def test_al_terminar_bien_el_portal_se_cierra_y_avisa(ventana, monkeypatch):
    abiertos = []
    monkeypatch.setattr(descarga_page, "crear_portal",
                        lambda *a: abiertos.append(PortalFalso(*a)) or abiertos[-1])
    ventana.show_cliente_form("")
    form = ventana.cliente_form
    form.rfc_edit.setText(OTRO)
    form.ciec_edit.setText("clave-del-sat")
    form.consentimiento_chk.setChecked(True)
    form.descargar_btn.click()
    p = ventana.descarga_page
    pedir_enero(p)
    abiertos[0].completo, abiertos[0].resumen = True, "Listo: 3 en el SAT."
    abiertos[0].terminado.emit(0)
    assert p.portal_tab.isHidden() and p.vistas.currentIndex() == descarga_page.NUEVA
    assert not p.fin_marco.isHidden() and "Listo: 3" in p.fin_label.text()


def test_sin_efirma_pide_contrasena_y_no_pisa_a_quien_la_tiene(ventana, tmp_path):
    llenar_alta(ventana, tmp_path).guardar_btn.click()
    ventana.show_cliente_form("")
    form = ventana.cliente_form
    form.rfc_edit.setText(OTRO)
    form.guardar_btn.click()
    assert "contraseña del SAT" in form.error_label.text()
    form.rfc_edit.setText(fs.RFC)
    form.ciec_edit.setText("x")
    form.consentimiento_chk.setChecked(True)
    form.guardar_btn.click()
    assert "ya está dado de alta" in form.error_label.text()
    assert datos.catalogo().obtener(fs.RFC)["cer"]


@pytest.mark.parametrize("pedidos, plan", [
    (["2026-11"], [(2026, 11, ())]),
    (["2026-12-03/2026-12-05"], [(2026, 12, (3, 4, 5))]),
    (["2026-12-01/2026-12-22"], [(2026, 12, ())]),       # lo que va del mes
    (["2027-01"], []),
])
def test_plan_de_consultas_del_portal(pedidos, plan):
    assert periodos.por_mes(pedidos, date(2026, 12, 22)) == plan


def test_el_anio_en_curso_llega_hasta_hoy():
    plan = periodos.por_mes(["2026"], date(2026, 3, 10))
    assert plan == [(2026, 1, ()), (2026, 2, ()), (2026, 3, ())]


def test_selector_arma_meses_anio_dias_y_todo(monkeypatch):
    monkeypatch.setattr(servicio, "ahora_centro",
                        lambda: servicio.datetime(2026, 12, 22, 12, 0))
    s = SelectorPeriodo(hoy=date(2026, 12, 22))
    assert s.periodos() == []
    s.poner_anio(2025)
    s.alternar_anio_completo()
    assert s.periodos() == ["2025"]
    s.alternar_mes(3)
    assert len(s.periodos()) == 11 and "2025-03" not in s.periodos()
    s.alternar_anio_completo()
    s.alternar_anio_completo()          # desmarca el año
    s.alternar_mes(12)
    assert s.periodos() == ["2025-12"] and not s.panel_dias.isHidden()
    s.elegir_dia(15)
    assert s.periodos() == ["2025-12-15/2025-12-15"]
    s.elegir_dia(3)                     # el segundo clic cierra el rango
    assert s.periodos() == ["2025-12-03/2025-12-15"]
    s.mes_completo()
    assert s.periodos() == ["2025-12"]
    s.poner_todo(True)
    assert s.periodos() == [str(a) for a in range(2026, 2019, -1)]
    s.deleteLater()
