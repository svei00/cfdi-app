"""Notificacion de Windows desde Qt (sin dependencias nuevas)."""
import os

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QSystemTrayIcon

from cfdi_app import paths

DURACION_MS = 15000


def mostrar(titulo, texto, padre=None):
    """El icono de bandeja que muestra el aviso (hay que conservarlo mientras se
    ve), o None si Windows no puede mostrarlo."""
    if not QSystemTrayIcon.isSystemTrayAvailable() or not QSystemTrayIcon.supportsMessages():
        return None
    icono = QIcon(os.path.join(paths.ASSETS_DIR, "logo_excel_solutions.png"))
    bandeja = QSystemTrayIcon(icono, padre)
    bandeja.setToolTip("CFDI-app")
    bandeja.show()
    bandeja.showMessage(titulo, texto, icono, DURACION_MS)
    return bandeja
