# --- cfdi_app/ui/reporte_ejercicio_panel.py ---
"""Panel de Reportes: el Excel de un ejercicio completo de un cliente, con la
casilla de la declaracion anual. Usa los XML que ya estan en la boveda."""
import logging
import os

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout,
    QLabel, QProgressBar, QPushButton, QVBoxLayout,
)

from cfdi_app import paths, settings, vault
from cfdi_app.reports import anual_fuentes, anual_servicio

logger = logging.getLogger(__name__)

_ESTILO = (
    "QFrame#panel_ejercicio {"
    "  border: 1px solid palette(mid); border-radius: 8px;"
    "}"
)


class _Generador(QObject):
    """Corre el reporte en otro hilo. Jamas abre dialogos."""
    progreso = Signal(int, int)
    terminado = Signal(object)     # ResultadoGeneracion
    fallo = Signal(str)

    def __init__(self, argumentos):
        super().__init__()
        self.argumentos = argumentos

    @Slot()
    def run(self):
        try:
            self.terminado.emit(anual_servicio.generar(
                on_progress=lambda i, total, _n: self.progreso.emit(i, total),
                **self.argumentos))
        except Exception as error:  # nunca matar el hilo en silencio
            logger.exception("No se pudo generar el reporte del ejercicio")
            self.fallo.emit(str(error))


class ReporteEjercicioPanel(QFrame):

    terminado = Signal(object)     # ResultadoGeneracion

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel_ejercicio")
        self.setStyleSheet(_ESTILO)
        self._hilo = None
        self._trabajo = None
        self._ruta_generada = ""
        self._nombres = {}
        self._anio_elegido = None     # solo si la persona lo cambio
        self._build_ui()
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.detener)

    def _build_ui(self):
        caja = QVBoxLayout(self)
        caja.setContentsMargins(16, 14, 16, 14)
        caja.setSpacing(8)

        titulo = QLabel("Reporte de un ejercicio completo")
        titulo.setStyleSheet("font-size: 14px; font-weight: 600;")
        sub = QLabel("Usa los XML que ya están en tu bóveda; no descarga nada.")
        sub.setStyleSheet("color: palette(placeholder-text);")
        sub.setWordWrap(True)
        caja.addWidget(titulo)
        caja.addWidget(sub)

        fila = QHBoxLayout()
        self.cliente_combo = QComboBox()
        self.cliente_combo.setToolTip("Contribuyente (carpeta de la bóveda)")
        self.ejercicio_combo = QComboBox()
        self.ejercicio_combo.setToolTip("Ejercicio")
        fila.addWidget(self.cliente_combo, 3)
        fila.addWidget(self.ejercicio_combo, 1)
        caja.addLayout(fila)

        self.anual_check = QCheckBox(
            "Incluir declaración anual (proyección de ISR)")
        caja.addWidget(self.anual_check)
        self.anual_hint = QLabel("La declaración anual es solo para personas "
                                 "físicas (RFC de 13).")
        self.anual_hint.setStyleSheet("color: palette(placeholder-text);")
        self.anual_hint.setWordWrap(True)
        caja.addWidget(self.anual_hint)

        self.generar_btn = QPushButton("Generar Excel…")
        self.generar_btn.setCursor(Qt.PointingHandCursor)
        self.generar_btn.setMinimumHeight(38)
        caja.addWidget(self.generar_btn)

        self.barra = QProgressBar()
        self.barra.setTextVisible(False)
        self.barra.setVisible(False)
        caja.addWidget(self.barra)
        self.estado = QLabel()
        self.estado.setWordWrap(True)
        self.estado.setVisible(False)
        caja.addWidget(self.estado)
        self.abrir_btn = QPushButton("Abrir archivo")
        self.abrir_btn.setCursor(Qt.PointingHandCursor)
        self.abrir_btn.setVisible(False)
        caja.addWidget(self.abrir_btn)

        pie = QHBoxLayout()
        self.origen_label = QLabel()
        self.origen_label.setStyleSheet(
            "color: palette(placeholder-text); font-size: 11px;")
        self.origen_label.setWordWrap(True)
        self.carpeta_btn = QPushButton("Cambiar carpeta…")
        self.carpeta_btn.setFlat(True)
        self.carpeta_btn.setCursor(Qt.PointingHandCursor)
        self.carpeta_btn.setToolTip("Carpeta del repositorio de leyes (leyes-mx)")
        pie.addWidget(self.origen_label, 1)
        pie.addWidget(self.carpeta_btn)
        caja.addLayout(pie)

        self.cliente_combo.currentIndexChanged.connect(self._cambio_cliente)
        self.ejercicio_combo.activated.connect(self._eligio_anio)
        self.generar_btn.clicked.connect(self._pedir_destino)
        self.abrir_btn.clicked.connect(self._abrir)
        self.carpeta_btn.clicked.connect(self._cambiar_carpeta)
        self._actualizar_controles()

    # --- datos ---------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        if self._hilo is None:
            self.recargar()

    def recargar(self):
        """Vuelve a leer clientes de la boveda, conservando la seleccion."""
        elegido = self.cliente_combo.currentData() or settings.get_last_rfc()
        self._nombres = self._leer_nombres()
        fuente = vault.FolderVaultSource(settings.get_vault_root())
        self.cliente_combo.blockSignals(True)
        self.cliente_combo.clear()
        for rfc in fuente.rfcs(solo_con_datos=True):
            if not anual_servicio.ejercicios_disponibles(rfc):
                continue
            nombre = self._nombres.get(rfc)
            self.cliente_combo.addItem(f"{rfc} · {nombre}" if nombre else rfc, rfc)
        indice = self.cliente_combo.findData(elegido)
        self.cliente_combo.setCurrentIndex(max(indice, 0))
        self.cliente_combo.blockSignals(False)
        self._cambio_cliente()
        carpeta = anual_fuentes.localizar()
        self.origen_label.setText(
            f"Leyes y cifras: {carpeta}" if carpeta else
            "No encontré leyes-mx: se usa la copia incluida en la app.")

    @staticmethod
    def _leer_nombres():
        try:
            from cfdi_app.clientes import datos
            return {c["rfc"]: c["nombre"] for c in datos.catalogo().listar()}
        except Exception:
            logger.exception("No se pudo leer el catálogo de clientes")
            return {}

    def _cambio_cliente(self, *_):
        rfc = self.cliente_combo.currentData()
        self.ejercicio_combo.clear()
        anios = anual_servicio.ejercicios_disponibles(rfc) if rfc else []
        for anio in anios:
            self.ejercicio_combo.addItem(str(anio), anio)
        # El año del cliente anterior no se arrastra: manda el que la persona
        # escogio y, si no escogio, el que toca declarar.
        indice = self.ejercicio_combo.findData(
            self._anio_elegido or self._anio_probable())
        self.ejercicio_combo.setCurrentIndex(max(indice, 0))
        self._actualizar_controles()

    def _eligio_anio(self, *_):
        self._anio_elegido = self.ejercicio_combo.currentData()

    @staticmethod
    def _anio_probable():
        """De enero a abril se declara el año anterior."""
        import datetime as _dt
        hoy = _dt.date.today()
        return hoy.year - 1 if hoy.month <= 4 else hoy.year

    def _actualizar_controles(self):
        rfc = self.cliente_combo.currentData() or ""
        fisica = len(rfc) == 13
        ocupado = self._hilo is not None
        self.anual_check.setEnabled(fisica and not ocupado)
        if rfc and not fisica:
            self.anual_check.setChecked(False)
        self.anual_hint.setVisible(bool(rfc) and not fisica)
        self.generar_btn.setEnabled(bool(rfc) and not ocupado)
        self.cliente_combo.setEnabled(not ocupado)
        self.ejercicio_combo.setEnabled(not ocupado)

    # --- generar ---------------------------------------------------------------
    def _seleccion(self):
        return (self.cliente_combo.currentData(),
                self.ejercicio_combo.currentData(),
                self.anual_check.isChecked())

    def ruta_sugerida(self):
        rfc, anio, anual = self._seleccion()
        carpeta = settings.get_last_save_dir() or paths.REPORTS_DIR
        return os.path.join(carpeta,
                            anual_servicio.nombre_sugerido(rfc, anio, anual))

    @Slot()
    def _pedir_destino(self):
        destino, _ = QFileDialog.getSaveFileName(
            self, "Guardar el reporte del ejercicio", self.ruta_sugerida(),
            "Excel (*.xlsx)")
        if not destino:
            return
        if not destino.lower().endswith(".xlsx"):
            destino += ".xlsx"
        settings.set_last_save_dir(os.path.dirname(destino))
        self.generar_en(destino)

    def generar_en(self, destino):
        if self._hilo is not None:
            return
        rfc, anio, anual = self._seleccion()
        if not rfc or not anio:
            return
        self.abrir_btn.setVisible(False)
        self.barra.setRange(0, 0)
        self.barra.setVisible(True)
        self._avisar("Generando…")
        self._hilo = QThread(self)
        self._trabajo = _Generador(dict(
            rfc=rfc, ejercicio=anio, destino=destino, incluir_anual=anual,
            vault_root=settings.get_vault_root()))
        self._trabajo.moveToThread(self._hilo)
        self._hilo.started.connect(self._trabajo.run)
        self._trabajo.progreso.connect(self._progreso)
        self._trabajo.terminado.connect(self._listo)
        self._trabajo.fallo.connect(self._error)
        self._actualizar_controles()
        self._hilo.start()

    @Slot(int, int)
    def _progreso(self, hechos, total):
        self.barra.setRange(0, total)
        self.barra.setValue(hechos)

    def _avisar(self, texto):
        self.estado.setText(texto)
        self.estado.setVisible(bool(texto))

    @Slot(object)
    def _listo(self, resultado):
        self.detener()
        if resultado.ok:
            self._ruta_generada = resultado.ruta
            self.abrir_btn.setVisible(True)
            partes = [resultado.mensaje, resultado.resumen]
            if resultado.resumen:
                partes.append("Para volver a generar, guarda y cierra el Excel: "
                              "lo que captures se conserva.")
            self._avisar("\n".join(p for p in partes if p))
        else:
            self._avisar(resultado.mensaje)
        self.terminado.emit(resultado)

    @Slot(str)
    def _error(self, mensaje):
        self.detener()
        self._avisar(f"No se pudo generar el reporte: {mensaje}")

    def detener(self):
        """Cierra el hilo (al terminar o al salir de la app)."""
        if self._hilo is None:
            return
        self._hilo.quit()
        self._hilo.wait()
        self._hilo = None
        self._trabajo = None
        self.barra.setVisible(False)
        self._actualizar_controles()

    # --- acciones ---------------------------------------------------------------
    @Slot()
    def _abrir(self):
        if os.path.isfile(self._ruta_generada):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._ruta_generada))

    @Slot()
    def _cambiar_carpeta(self):
        carpeta = QFileDialog.getExistingDirectory(
            self, "Carpeta de leyes-mx", anual_fuentes.localizar() or "")
        if not carpeta:
            return
        if not anual_fuentes.es_valida(carpeta):
            self._avisar("Esa carpeta no es leyes-mx (faltan series o leyes).")
            return
        anual_fuentes.guardar_carpeta(carpeta)
        self.recargar()
