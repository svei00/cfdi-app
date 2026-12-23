"""Aislamiento comun de TODAS las pruebas (F2.11 Fase 7).

Un fixture autouse que, para cada prueba:
  1. Redirige las rutas de datos de la app (paths.* y sus re-exports en core)
     a una carpeta temporal: ninguna prueba puede leer ni escribir el
     settings.json, la boveda, los reportes ni el cache SAT reales del usuario.
     Las pruebas que ya fijan sus propias rutas en setUp siguen funcionando
     (su setUp corre DESPUES de este fixture y restauran lo que encontraron).
  2. Impide la red: la verificacion automatica del estatus SAT queda apagada
     (settings.get_verificar_sat_al_cargar -> False; las pruebas dedicadas la
     encienden a mano) y urllib.request.urlopen revienta si alguien llega a
     intentar una consulta real.
  3. Reemplaza el dialogo modal "verificar estatus SAT o exportar con
     Desconocido" del CSV por una respuesta fija, para que ninguna prueba de
     UI quede bloqueada esperando un clic.
"""
import os
import smtplib
import subprocess
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_REPO_ROOT, "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)


def _sin_red(*_args, **_kwargs):
    raise RuntimeError("Red bloqueada en las pruebas (conftest.py)")


def _sin_tarea_de_windows(orden):
    """Consultar dice «no existe»; crear o quitar la tarea revienta."""
    if orden[:2] == ["schtasks", "/query"]:
        return subprocess.CompletedProcess(orden, 1, b"", b"")
    raise RuntimeError("Tarea de Windows bloqueada en las pruebas (conftest.py)")


@pytest.fixture(autouse=True)
def _aislar_app(tmp_path, monkeypatch):
    import urllib.request

    from cfdi_app import core, paths, settings

    base = str(tmp_path / "cfdi_app_data")
    valores = {
        "BASE_APP_DIR": base,
        "BOVEDA_XML_DIR": os.path.join(base, "BovedaCFDI"),
        "REPORTS_DIR": os.path.join(base, "Reports"),
        "LOGS_DIR": os.path.join(base, "Logs"),
        "LAST_USED_DIR_FILE": os.path.join(base, "Reports", "last_used_directory.txt"),
    }
    for nombre, valor in valores.items():
        monkeypatch.setattr(paths, nombre, valor)
        if hasattr(core, nombre):                 # re-exports capturados al importar
            monkeypatch.setattr(core, nombre, valor)

    monkeypatch.setattr(settings, "get_verificar_sat_al_cargar", lambda: False)
    monkeypatch.setattr(urllib.request, "urlopen", _sin_red)
    # Avisos: ni correos, ni tareas programadas, ni notificaciones de verdad.
    from cfdi_app.avisos import notificacion, tarea
    monkeypatch.setattr(smtplib, "SMTP", _sin_red)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _sin_red)
    monkeypatch.setattr(tarea, "_ejecutar", _sin_tarea_de_windows)
    monkeypatch.setattr(notificacion, "mostrar", lambda *a, **k: None)

    from cfdi_app.ui.main_window import MainWindow
    monkeypatch.setattr(MainWindow, "_preguntar_estatus_sat_csv",
                        lambda self, sin_estatus: "desconocido")
    yield
