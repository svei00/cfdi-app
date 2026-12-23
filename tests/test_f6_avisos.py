"""Avisos de vencimiento de la e.firma (D80-D85): datos inventados, sin correo,
sin tarea de Windows y sin notificaciones de verdad (ver conftest.py)."""
import os
import smtplib
import subprocess
import sys
from datetime import date, timedelta

import pytest
from PySide6.QtCore import QTime
from PySide6.QtWidgets import QApplication

import efirma_sintetica as fs
from cfdi_app import paths, settings
from cfdi_app.avisos import calendario, reglas, servicio, tarea
from cfdi_app.avisos.almacen import Almacen
from cfdi_app.clientes import credenciales as cred
from cfdi_app.clientes import datos
from cfdi_app.ui.avisos_dialog import AvisosDialog
from cfdi_app.ui.main_window import MainWindow

_app = QApplication.instance() or QApplication(sys.argv)
solo_windows = pytest.mark.skipif(not cred.disponible(), reason="DPAPI es de Windows")
OTRO = "BBB010101BBB"
MESES, DIAS = [5, 3, 2, 1], [15]
CLAVE = "abcd efgh ijkl mnop"       # inventada


def alta(carpeta, rfc=fs.RFC, dias=365, nombre="fiel"):
    """Da de alta una e.firma que vence en `dias`; devuelve su fecha."""
    cer, key = fs.crear(carpeta, rfc=rfc, dias=dias, nombre=nombre)
    datos.catalogo().guardar(rfc, "EMPRESA DE PRUEBA", cer, key, "")
    return next(v.vence for v in servicio.vigencias() if v.rfc == rfc)


def configurar(**cambios):
    settings.set_avisos({**settings.get_avisos(),
                         "destinatario": "yo@ejemplo.test", **cambios})
    if cred.disponible():
        servicio.guardar_contrasena_smtp(CLAVE)


@pytest.fixture
def buzon(monkeypatch):
    """SMTP de mentira: junta los mensajes. `buzon.falla` = direcciones que fallan."""
    class Buzon(list):
        falla = set()
    caja = Buzon()

    class Servidor:
        def __init__(self, *_a, **_k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def starttls(self, context=None):
            pass

        def login(self, _cuenta, _clave):
            pass

        def send_message(self, mensaje):
            if mensaje["To"] in caja.falla:
                raise smtplib.SMTPException("sin servicio")
            caja.append(mensaje)

    monkeypatch.setattr(smtplib, "SMTP", Servidor)
    return caja


# --- Cuando toca ---------------------------------------------------------------
def test_restar_meses_no_se_pasa_del_fin_de_mes():
    assert reglas.sumar_meses(date(2027, 3, 31), -1) == date(2027, 2, 28)
    assert reglas.sumar_meses(date(2027, 1, 15), -2) == date(2026, 11, 15)


@pytest.mark.parametrize("hoy, etapa", [
    (date(2027, 1, 14), None), (date(2027, 1, 15), "5m"), (date(2027, 3, 15), "3m"),
    (date(2027, 5, 20), "1m"), (date(2027, 5, 31), "15d"), (date(2027, 6, 15), "15d"),
    (date(2027, 6, 16), "vencida0"), (date(2027, 7, 15), "vencida0"),
    (date(2027, 7, 16), "vencida1"), (date(2027, 9, 1), "vencida2")])
def test_etapa_vigente(hoy, etapa):
    assert reglas.etapa_actual(date(2027, 6, 15), hoy, MESES, DIAS) == etapa


def test_los_ajustes_mal_escritos_vuelven_al_de_fabrica():
    settings.save({**settings.load(), "avisos": {
        "meses": [2, -1, "x", 2, 6], "dias": "15", "puerto": "587"}})
    cfg = settings.get_avisos()
    assert cfg["meses"] == [6, 2] and cfg["dias"] == [15] and cfg["puerto"] == 587
    assert cfg["notificacion"] is False and cfg["destinatario"] == ""


# --- Envios ---------------------------------------------------------------------
@solo_windows
def test_cada_aviso_sale_una_vez_y_tras_semanas_solo_el_mas_urgente(tmp_path, buzon):
    vence = alta(tmp_path, dias=400)
    configurar()
    assert servicio.revisar(reglas.sumar_meses(vence, -6)) == (0, [])
    primero = reglas.sumar_meses(vence, -5)
    servicio.revisar(primero)
    servicio.revisar(primero)
    servicio.revisar(primero + timedelta(days=20))
    assert len(buzon) == 1 and fs.RFC in buzon[0].get_content()
    # La PC estuvo apagada y se saltaron los de 3 y 2 meses: sale uno solo.
    servicio.revisar(reglas.sumar_meses(vence, -1) + timedelta(days=2))
    assert len(buzon) == 2


@solo_windows
def test_varios_clientes_van_en_un_correo_y_lo_que_falla_se_reintenta(tmp_path, buzon):
    vence = alta(tmp_path, dias=60)
    alta(tmp_path, rfc=OTRO, dias=60, nombre="otra")
    configurar()
    buzon.falla = {"yo@ejemplo.test"}
    enviados, errores = servicio.revisar()
    assert enviados == 0 and "sin servicio" in errores[0]
    assert Almacen().ultimo_error()
    buzon.falla = set()
    assert servicio.revisar() == (1, [])
    assert Almacen().ultimo_error() == ""
    texto = buzon[0].get_content()
    assert fs.RFC in texto and OTRO in texto and f"{vence:%d/%m/%Y}" in texto


@solo_windows
def test_al_cliente_solo_si_se_activo_y_sin_datos_de_otros(tmp_path, buzon):
    alta(tmp_path, dias=60)
    alta(tmp_path, rfc=OTRO, dias=60, nombre="otra")
    Almacen().guardar_contacto(fs.RFC, "cliente@ejemplo.test", True)
    Almacen().guardar_contacto(OTRO, "otro@ejemplo.test", False)
    configurar(firma="Despacho de prueba")
    servicio.revisar()
    servicio.revisar()
    assert [m["To"] for m in buzon] == ["yo@ejemplo.test", "cliente@ejemplo.test"]
    al_cliente = buzon[1].get_content()
    assert OTRO not in al_cliente and "Despacho de prueba" in al_cliente


@solo_windows
def test_vencida_a_mi_cada_mes_y_al_cliente_una_sola_vez(tmp_path, buzon):
    vence = alta(tmp_path, dias=30)
    Almacen().guardar_contacto(fs.RFC, "cliente@ejemplo.test", True)
    configurar()
    for dias in (1, 2, 35, 70):
        servicio.revisar(vence + timedelta(days=dias))
    para = [m["To"] for m in buzon]
    assert para.count("yo@ejemplo.test") == 3
    assert para.count("cliente@ejemplo.test") == 1


@solo_windows
def test_enterado_calla_hasta_el_siguiente_y_renovar_empieza_de_nuevo(tmp_path, buzon):
    vence = alta(tmp_path, dias=400)
    configurar()
    hoy = reglas.sumar_meses(vence, -3)
    servicio.marcar_enterado(fs.RFC, hoy)
    assert servicio.pendientes(hoy) == [] and servicio.revisar(hoy) == (0, [])
    assert servicio.pendientes(reglas.sumar_meses(vence, -2))

    fs.crear(tmp_path, dias=1460)         # renovada: mismos archivos, otra fecha
    assert servicio.pendientes(reglas.sumar_meses(vence, -2)) == []
    assert datos.catalogo().obtener(fs.RFC)["vence"] > vence.isoformat()


def test_la_notificacion_sale_una_vez_y_si_windows_no_puede_se_reintenta(tmp_path):
    alta(tmp_path, dias=40)
    settings.set_avisos({**settings.get_avisos(), "notificacion": True})
    vistos = []
    servicio.revisar(notificar=lambda *_: False)
    servicio.revisar(notificar=lambda t, texto: vistos.append(texto) or True)
    servicio.revisar(notificar=lambda t, texto: vistos.append(texto) or True)
    assert len(vistos) == 1 and fs.RFC in vistos[0]


def test_la_tarea_entra_por_avisos_sin_abrir_la_ventana(monkeypatch):
    from cfdi_app import __main__, log_setup

    monkeypatch.setattr(log_setup, "setup_logging", lambda: None)
    monkeypatch.setattr(sys, "argv", ["cfdi_app", "--avisos"])
    with pytest.raises(SystemExit) as salida:
        __main__.main()
    assert salida.value.code == 0


def test_quitar_un_cliente_borra_su_correo(tmp_path):
    alta(tmp_path)
    Almacen().guardar_contacto(fs.RFC, "cliente@ejemplo.test", True)
    datos.quitar_cliente(fs.RFC)
    assert Almacen().contacto(fs.RFC) == ("", False)


# --- Calendario y tarea ----------------------------------------------------------
def test_calendario_un_evento_por_fecha_futura_con_uid_estable():
    cliente = servicio.Vigencia(fs.RFC, "Ñandú, S.A.; de C.V. " * 6, date(2027, 6, 15))
    texto, cuantos = calendario.generar([cliente], MESES, DIAS, date(2027, 4, 1))
    assert cuantos == 4                 # 2m, 1m, 15d y el dia que vence
    assert texto.count("BEGIN:VEVENT") == 4 and "DTSTART;VALUE=DATE:20270415" in texto
    assert f"UID:efirma-{fs.RFC}-20270615-2m@cfdi-app\r\n" in texto
    assert "\\," in texto and "\\;" in texto
    assert all(len(x.encode("utf-8")) <= 75 for x in texto.split("\r\n"))


def test_la_tarea_se_registra_para_correr_aunque_se_haya_pasado_la_hora(monkeypatch):
    ordenes = []
    monkeypatch.setattr(tarea, "_ejecutar", lambda orden: (
        ordenes.append(orden), subprocess.CompletedProcess(orden, 0, b"", b""))[1])
    monkeypatch.setattr(tarea.sys, "executable", r"C:\Con 'comilla'\app.exe")
    monkeypatch.setattr(tarea.sys, "frozen", True, raising=False)
    tarea.registrar("09:30")
    script = ordenes[0][-1]
    assert "-StartWhenAvailable" in script and "'09:30'" in script
    assert "'--avisos'" in script and "''comilla''" in script


def test_si_windows_rechaza_la_tarea_se_dice(monkeypatch):
    monkeypatch.setattr(tarea, "_ejecutar", lambda orden: subprocess.CompletedProcess(
        orden, 1, b"", b"Acceso denegado"))
    with pytest.raises(tarea.ErrorTarea, match="Acceso denegado"):
        tarea.quitar()


# --- Pantallas ---------------------------------------------------------------------
@pytest.fixture
def ventana(tmp_path):
    alta(tmp_path, dias=40)
    w = MainWindow()
    w.show()
    yield w
    w.close()


def test_inicio_y_clientes_muestran_el_aviso_y_enterado_lo_quita(ventana):
    assert not ventana.inicio_page.aviso_efirma.isHidden()
    assert fs.RFC in ventana.inicio_page.aviso_efirma_detalle.text()
    ventana.show_clientes_page()
    pagina = ventana.clientes_page
    pagina.seleccionar(fs.RFC)
    assert pagina.modelo.item(0, 2).text().startswith("!")
    pagina.enterado_btn.click()
    assert "Enterado" in pagina.modelo.item(0, 2).text()
    assert not pagina.enterado_btn.isEnabled()
    ventana.show_inicio_page()
    assert ventana.inicio_page.aviso_efirma.isHidden()


def test_el_alta_guarda_el_correo_del_cliente_y_exige_que_sea_valido(ventana):
    ventana.show_cliente_form(fs.RFC)
    form = ventana.cliente_form
    form.consentimiento_chk.setChecked(True)
    form.avisar_chk.setChecked(True)
    form.guardar_btn.click()
    assert "correo válido" in form.error_label.text()
    form.correo_edit.setText("cliente@ejemplo.test")
    form.guardar_btn.click()
    assert Almacen().contacto(fs.RFC) == ("cliente@ejemplo.test", True)
    ventana.show_cliente_form(fs.RFC)
    assert form.avisar_chk.isChecked()


@solo_windows
def test_la_pantalla_avisos_guarda_cifrado_y_maneja_la_tarea(monkeypatch):
    llamadas = []
    monkeypatch.setattr(tarea, "registrar", lambda hora: llamadas.append(hora))
    monkeypatch.setattr(tarea, "quitar", lambda: llamadas.append("quitar"))
    d = AvisosDialog()
    assert not d.tarea_chk.isChecked() and not d.notificacion_chk.isChecked()
    assert d.meses_edit.text() == "5, 3, 2, 1" and d.dias_edit.text() == "15"
    d.meses_edit.setText("6, 2")
    d.destinatario_edit.setText("yo@ejemplo.test")
    d.password_edit.setText(CLAVE)
    d.tarea_chk.setChecked(True)
    d.hora_edit.setTime(QTime(8, 30))
    d.guardar_btn.click()
    assert llamadas == ["08:30"] and settings.get_avisos()["meses"] == [6, 2]
    assert servicio.contrasena_smtp() == CLAVE.replace(" ", "")
    for raiz, _d, archivos in os.walk(paths.BASE_APP_DIR):
        for nombre in archivos:
            with open(os.path.join(raiz, nombre), "rb") as f:
                assert CLAVE.replace(" ", "").encode() not in f.read()
    d.tarea_chk.setChecked(False)
    d.guardar_btn.click()
    assert llamadas == ["08:30", "quitar"]


def test_la_pantalla_avisos_rechaza_numeros_mal_escritos():
    d = AvisosDialog()
    d.meses_edit.setText("tres")
    d.guardar_btn.click()
    assert "separados por comas" in d.mensaje_label.text()
    assert "avisos" not in settings.load()
