# Worker de la descarga masiva del SAT (mismo patron canonico que
# ProcessWorker, ROADMAP Sec.6.3). Jamas abre dialogos.
import logging
import threading

from PySide6.QtCore import QObject, Signal, Slot

from cfdi_app.sat_descarga.servicio import ServicioDescarga

logger = logging.getLogger(__name__)


class DescargaWorker(QObject):
    log = Signal(str)
    avance = Signal(str, int, int)   # texto, hechos, total (0 = sin medida)
    finished = Signal(int)     # XML nuevos en la boveda
    failed = Signal(str)

    def __init__(self, cliente, bitacora, boveda, carpeta_paquetes,
                 tipos=(), periodos=(), otros=()):
        """`cliente` recibe lo nuevo (tipos/periodos); `otros` son las demas
        e.firmas abiertas, a las que solo se les revisa lo pendiente."""
        super().__init__()
        self._cancelar = threading.Event()
        self._tipos, self._periodos = list(tipos), list(periodos)
        varios = bool(otros)
        self._servicios = [
            ServicioDescarga(
                c, bitacora, boveda, carpeta_paquetes, on_log=self._con_rfc(c, varios),
                cancelado=self._cancelar.is_set, on_avance=self.avance.emit)
            for c in (cliente, *otros)]

    def _con_rfc(self, cliente, varios):
        if not varios:
            return self.log.emit
        return lambda texto: self.log.emit(f"{cliente.efirma.rfc} · {texto}")

    def cancelar(self):
        """Se llama desde la ventana; el hilo para en el siguiente paso."""
        self._cancelar.set()

    @Slot()
    def run(self):
        try:
            if self._periodos:
                self._servicios[0].solicitar(self._tipos, self._periodos)
            nuevos = 0
            for servicio in self._servicios:
                if self._cancelar.is_set():
                    break
                nuevos += servicio.revisar()
            self.finished.emit(nuevos)
        except Exception as exc:  # red de seguridad: nunca matar el hilo en silencio
            logger.exception("Error inesperado en DescargaWorker.run")
            self.failed.emit(f"{type(exc).__name__}: {exc}")
