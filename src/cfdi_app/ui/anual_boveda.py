"""La casilla «declaracion anual» junto a «Guardar Excel…» en Mi Boveda.

Con la casilla marcada, el reporte sale con las hojas de la anual. Se arma con
todo el ejercicio de la boveda (no solo los meses cargados), en otro hilo y sin
dialogos desde el hilo: el resultado se escribe junto a la casilla.
"""
import os

from PySide6.QtCore import QObject, QThread, Signal, Slot

from cfdi_app import settings
from cfdi_app.ui.reporte_ejercicio_panel import _Generador


def sujeto_de(carpetas, boveda):
    """(rfc, [años]) si lo cargado es de una sola persona fisica de la boveda y
    trae Recibidas; ("", []) si no aplica."""
    rfcs, anios = set(), set()
    for carpeta in carpetas or ():
        try:
            partes = os.path.relpath(carpeta, boveda).split(os.sep)
        except ValueError:              # otra unidad de disco
            return "", []
        if partes[0] in ("..", "."):
            return "", []
        rfcs.add(partes[0].upper())
        if len(partes) > 2 and partes[1] == "Recibidas":
            anios.add(int(partes[2]) if partes[2].isdigit() else 0)
    anios.discard(0)
    if len(rfcs) != 1 or not anios or len(next(iter(rfcs))) != 13:
        return "", []
    return rfcs.pop(), sorted(anios)


class GeneradorAnual(QObject):
    """Un reporte a la vez. `terminado(ok, ruta, texto)` llega al hilo de la GUI."""
    terminado = Signal(bool, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hilo = self._trabajo = None

    @property
    def ocupado(self):
        return self._hilo is not None

    def generar(self, rfc, anio, destino):
        if self.ocupado:
            return
        self._hilo = QThread(self)
        self._trabajo = _Generador(dict(
            rfc=rfc, ejercicio=anio, destino=destino, incluir_anual=True,
            vault_root=settings.get_vault_root()))
        self._trabajo.moveToThread(self._hilo)
        self._hilo.started.connect(self._trabajo.run)
        self._trabajo.terminado.connect(self._listo)
        self._trabajo.fallo.connect(self._fallo)
        self._hilo.start()

    def detener(self):
        if self._hilo is None:
            return
        self._hilo.quit()
        self._hilo.wait()
        self._hilo = self._trabajo = None

    @Slot(object)
    def _listo(self, r):
        self.detener()
        texto = "  ".join(t for t in (r.mensaje, r.resumen) if t)
        self.terminado.emit(r.ok, r.ruta, texto)

    @Slot(str)
    def _fallo(self, mensaje):
        self.detener()
        self.terminado.emit(False, "", f"No se pudo generar el reporte: {mensaje}")
