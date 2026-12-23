"""Pantalla ANTERIOR de "Descargar del SAT" (F6, D66-D70).

La reemplaza `descarga_page.py`. Se conserva, desde Bóveda > «Usar la pantalla
anterior de descarga», hasta que el dueño apruebe la nueva en uso real (D11).

Tres pasos en una pantalla: abrir la e.firma, elegir qué bajar y ver en qué va
cada solicitud. El SAT arma los paquetes a su ritmo (minutos u horas), así que
la página revisa sola cada dos minutos mientras la app esté abierta y retoma lo
pendiente al volver a abrir la e.firma.

Widget autocontenido (ROADMAP §5.3): su hilo vive aquí, no en MainWindow. De la
ventana solo recibe `set_bloqueada` (bóveda en mudanza) y le avisa con
`boveda_actualizada` / `ocupada_cambio`.

La contraseña se lee del campo, abre la llave y el campo se vacía en el acto.
"""
import os
from datetime import datetime

from PySide6.QtCore import Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QProgressBar, QPushButton,
    QTableView, QVBoxLayout, QWidget,
)

from cfdi_app import paths, settings, vault
from cfdi_app.sat_descarga import efirma as ef
from cfdi_app.sat_descarga import servicio
from cfdi_app.sat_descarga import solicitudes as sol
from cfdi_app.sat_descarga.cliente import ClienteSat
from cfdi_app.ui.descarga_worker import DescargaWorker

REVISAR_CADA_MS = 2 * 60 * 1000
CARPETA_PAQUETES = "PaquetesSAT"
_MESES = ("Ene", "Feb", "Mar", "Abr", "May", "Jun",
          "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")

_ESTADOS = {  # texto y color (legibles en tema claro y oscuro)
    sol.POR_PEDIR: ("Por pedir", "#c77700"),
    sol.ENVIANDO: ("Enviando", "#c77700"),
    sol.EN_PROCESO: ("En espera del SAT", "#c77700"),
    sol.RECHAZADA: ("Rechazada", "#d64545"),
    sol.DIVIDIDA: ("Pedida en partes", "#808080"),
    sol.LISTA: ("Lista para bajar", "#2f7fd1"),
    sol.COMPLETA: ("Archivada", "#2e9e5b"),
    sol.INCOMPLETA: ("Incompleta", "#d64545"),
    sol.VACIA: ("Sin CFDI", "#808080"),
    sol.FALLO: ("Falló", "#d64545"),
}
_COLUMNAS = ("Pedida", "RFC", "Dirección", "Periodo", "Estado", "CFDI",
             "Nuevos", "Detalle")

_ESTILO = """
QFrame#tarjeta { background-color: palette(base); border: 1px solid palette(mid);
                 border-radius: 12px; }
QLabel#titulo { font-size: 20px; font-weight: bold; }
QLabel#paso { font-size: 14px; font-weight: 600; }
QLabel#nota { color: palette(placeholder-text); }
QPushButton { padding: 6px 12px; border-radius: 6px;
              border: 1px solid rgba(128, 128, 128, 0.5); }
QPushButton:hover { background-color: palette(alternate-base); }
QPushButton:disabled { color: rgba(128, 128, 128, 0.7); }
QPushButton#primario { border: none; background-color: palette(highlight);
    color: palette(highlighted-text); font-weight: 600; padding: 8px 18px; }
QPushButton#primario:disabled { background-color: palette(button);
    border: 1px solid rgba(128, 128, 128, 0.3);
    color: rgba(128, 128, 128, 0.9); }
QLabel#avance { font-weight: 600; }
QProgressBar { border: 1px solid rgba(128, 128, 128, 0.5); border-radius: 5px;
    background-color: palette(alternate-base); }
QProgressBar::chunk { background-color: palette(highlight); border-radius: 4px; }
QPushButton#mes { padding: 6px 0; }
QPushButton#mes:checked { background-color: palette(highlight);
    color: palette(highlighted-text); font-weight: 600; }
"""


def _nota(texto=""):
    label = QLabel(texto)
    label.setObjectName("nota")
    label.setWordWrap(True)
    return label


class DescargaPage(QWidget):
    go_home = Signal()
    boveda_actualizada = Signal(int)   # XML nuevos
    ocupada_cambio = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ocupada = False
        self._bloqueada = False
        self._cliente = None      # existe solo con la e.firma abierta
        self._bitacora = None     # se crea al usarse: las rutas pueden cambiar
        self._thread = None
        self._worker = None
        # La "tanda" es lo que la linea de avance cuenta: lo pendiente y lo que
        # se ha pedido desde `_desde`.
        self._tanda, self._nuevos, self._desde = set(), 0, ""

        self.setStyleSheet(_ESTILO)
        self._build_ui()
        self._timer = QTimer(self)
        self._timer.setInterval(REVISAR_CADA_MS)
        self._timer.timeout.connect(self._revision_automatica)
        self._reloj = QTimer(self)      # cuenta regresiva de la linea de avance
        self._reloj.setInterval(1000)
        self._reloj.timeout.connect(self._mostrar_espera)
        self._cerrar_efirma()
        self._cargar_guardadas()
        self._al_cambiar_anio()
        self._refrescar()

    # --- Interfaz ---------------------------------------------------------------
    def _build_ui(self):
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(24, 16, 24, 16)
        raiz.setSpacing(12)

        cabecera = QHBoxLayout()
        self.home_btn = QPushButton("⌂ Inicio")
        self.home_btn.setToolTip("Volver a la carátula")
        self.home_btn.clicked.connect(self.go_home.emit)
        titulo = QLabel("Descargar del SAT")
        titulo.setObjectName("titulo")
        cabecera.addWidget(self.home_btn)
        cabecera.addSpacing(12)
        cabecera.addWidget(titulo)
        cabecera.addStretch(1)
        raiz.addLayout(cabecera)

        tarjetas = QHBoxLayout()
        tarjetas.setSpacing(12)
        tarjetas.addWidget(self._tarjeta_efirma(), 1)
        tarjetas.addWidget(self._tarjeta_periodo(), 1)
        raiz.addLayout(tarjetas)
        raiz.addWidget(self._tarjeta_solicitudes(), 1)

    @staticmethod
    def _tarjeta(titulo):
        marco = QFrame()
        marco.setObjectName("tarjeta")
        caja = QVBoxLayout(marco)
        caja.setContentsMargins(18, 14, 18, 14)
        caja.setSpacing(8)
        paso = QLabel(titulo)
        paso.setObjectName("paso")
        caja.addWidget(paso)
        return marco, caja

    def _tarjeta_efirma(self):
        marco, caja = self._tarjeta("1. Abre la e.firma")
        self.guardadas_combo = QComboBox()
        self.guardadas_combo.activated.connect(self._elegir_guardada)
        caja.addWidget(self.guardadas_combo)

        rejilla = QGridLayout()
        self.cer_edit, self.key_edit = QLineEdit(), QLineEdit()
        self.cer_btn, self.key_btn = QPushButton("Elegir…"), QPushButton("Elegir…")
        for fila, (texto, campo, boton) in enumerate((
                ("Certificado (.cer)", self.cer_edit, self.cer_btn),
                ("Llave (.key)", self.key_edit, self.key_btn))):
            campo.setReadOnly(True)
            rejilla.addWidget(QLabel(texto), fila, 0)
            rejilla.addWidget(campo, fila, 1)
            rejilla.addWidget(boton, fila, 2)
        self.cer_btn.clicked.connect(self._elegir_cer)
        self.key_btn.clicked.connect(self._elegir_key)
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.returnPressed.connect(self.on_abrir_clicked)
        self.abrir_btn = QPushButton("Abrir")
        self.abrir_btn.clicked.connect(self.on_abrir_clicked)
        rejilla.addWidget(QLabel("Contraseña"), 2, 0)
        rejilla.addWidget(self.password_edit, 2, 1)
        rejilla.addWidget(self.abrir_btn, 2, 2)
        caja.addLayout(rejilla)

        self.consentimiento_chk = QCheckBox(
            "Autorizo usar esta e.firma para pedir y descargar mis CFDI del SAT")
        caja.addWidget(self.consentimiento_chk)
        self.efirma_label = _nota()
        caja.addWidget(self.efirma_label)
        caja.addStretch(1)
        return marco

    def _tarjeta_periodo(self):
        marco, caja = self._tarjeta("2. Elige qué bajar")
        fila = QHBoxLayout()
        self.emitidas_chk, self.recibidas_chk = QCheckBox("Emitidas"), QCheckBox("Recibidas")
        self.anio_combo = QComboBox()
        este = servicio.ahora_centro().year
        self.anio_combo.addItems(
            [str(a) for a in range(este, este - servicio.ANIOS_ATRAS - 1, -1)])
        self.anio_combo.currentIndexChanged.connect(self._al_cambiar_anio)
        for chk in (self.emitidas_chk, self.recibidas_chk):
            chk.setChecked(True)
            chk.toggled.connect(self._actualizar_controles)
            fila.addWidget(chk)
        fila.addStretch(1)
        fila.addWidget(QLabel("Año"))
        fila.addWidget(self.anio_combo)
        caja.addLayout(fila)

        rejilla = QGridLayout()
        rejilla.setSpacing(6)
        self.mes_btns = []
        for i, mes in enumerate(_MESES):
            boton = QPushButton(mes)
            boton.setObjectName("mes")
            boton.setCheckable(True)
            boton.toggled.connect(self._actualizar_controles)
            rejilla.addWidget(boton, i // 6, i % 6)
            self.mes_btns.append(boton)
        caja.addLayout(rejilla)
        self.destino_label = _nota()
        caja.addWidget(self.destino_label)
        caja.addStretch(1)

        fila = QHBoxLayout()
        self.resumen_label = _nota()
        self.solicitar_btn = QPushButton("Pedir al SAT")
        self.solicitar_btn.setObjectName("primario")
        self.solicitar_btn.clicked.connect(self.on_solicitar_clicked)
        fila.addWidget(self.resumen_label, 1)
        fila.addWidget(self.solicitar_btn)
        caja.addLayout(fila)
        return marco

    def _tarjeta_solicitudes(self):
        marco, caja = self._tarjeta("3. Solicitudes")
        fila = QHBoxLayout()
        self.estado_label = _nota()
        self.revisar_btn = QPushButton("Revisar ahora")
        self.revisar_btn.clicked.connect(self.on_revisar_clicked)
        fila.addWidget(self.estado_label, 1)
        fila.addWidget(self.revisar_btn)
        caja.addLayout(fila)

        self.avance_label = QLabel()
        self.avance_label.setObjectName("avance")
        self.avance_label.setWordWrap(True)
        self.avance_bar = QProgressBar()
        self.avance_bar.setTextVisible(False)   # las cifras van en la linea
        self.avance_bar.setFixedHeight(10)
        for w in (self.avance_label, self.avance_bar):
            w.hide()
            caja.addWidget(w)

        self.modelo = QStandardItemModel(0, len(_COLUMNAS), self)
        self.modelo.setHorizontalHeaderLabels(_COLUMNAS)
        self.tabla = QTableView()
        self.tabla.setModel(self.modelo)
        self.tabla.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setShowGrid(False)
        self.tabla.verticalHeader().hide()
        encabezado = self.tabla.horizontalHeader()
        encabezado.setStretchLastSection(True)
        encabezado.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        caja.addWidget(self.tabla, 1)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(500)
        self.log_view.setFixedHeight(84)
        self.log_view.setPlaceholderText("Aquí aparece lo que va contestando el SAT.")
        caja.addWidget(self.log_view)
        return marco

    # --- e.firma ------------------------------------------------------------------
    def _cargar_guardadas(self):
        guardadas = settings.get_efirmas()
        self.guardadas_combo.clear()
        self.guardadas_combo.addItem("Usar otra e.firma…", None)
        for rfc in sorted(guardadas):
            self.guardadas_combo.addItem(rfc, guardadas[rfc])
        self.guardadas_combo.setVisible(bool(guardadas))
        ultimo = self.guardadas_combo.findText(settings.get_last_rfc())
        if ultimo > 0:
            self.guardadas_combo.setCurrentIndex(ultimo)
            self._elegir_guardada(ultimo)

    @Slot(int)
    def _elegir_guardada(self, indice):
        rutas = self.guardadas_combo.itemData(indice) or {"cer": "", "key": ""}
        self.key_edit.setText(rutas["key"])
        self._poner_cer(rutas["cer"])

    @Slot()
    def _elegir_cer(self):
        ruta, _ = QFileDialog.getOpenFileName(
            self, "Certificado de la e.firma", os.path.dirname(self.cer_edit.text()),
            "Certificado (*.cer)")
        if not ruta:
            return
        self.key_edit.clear()
        # Lo normal es que el .cer y su .key vivan juntos: si solo hay una
        # llave en la carpeta, se propone (al abrir se comprueba que casen).
        carpeta = os.path.dirname(ruta)
        llaves = [n for n in os.listdir(carpeta) if n.lower().endswith(".key")]
        if len(llaves) == 1:
            self.key_edit.setText(os.path.join(carpeta, llaves[0]))
        self._poner_cer(ruta)

    @Slot()
    def _elegir_key(self):
        ruta, _ = QFileDialog.getOpenFileName(
            self, "Llave de la e.firma",
            os.path.dirname(self.key_edit.text() or self.cer_edit.text()), "Llave (*.key)")
        if ruta:
            self.key_edit.setText(ruta)
            self._cerrar_efirma()

    def _poner_cer(self, ruta):
        """Muestra de quien es el certificado antes de pedir la contrasena."""
        self.cer_edit.setText(ruta)
        self._cerrar_efirma()
        if not ruta:
            return
        try:
            cert = ef.leer_certificado(ruta)
        except ef.ErrorEfirma as exc:
            self._decir_efirma(str(exc), error=True)
            return
        self.consentimiento_chk.setChecked(self.bitacora.tiene_consentimiento(cert.rfc))
        self._decir_efirma(f"{cert.rfc} · {cert.nombre} · vence {cert.vence:%d/%m/%Y}",
                           error=cert.vencido())
        self.password_edit.setFocus()

    def _decir_efirma(self, texto, error=False, bien=False):
        color = "#d64545" if error else "#2e9e5b" if bien else ""
        self.efirma_label.setStyleSheet(f"color: {color};" if color else "")
        self.efirma_label.setText(texto)

    def _cerrar_efirma(self):
        self._cliente = None
        self._timer.stop()
        self._reloj.stop()
        self._olvidar_tanda()
        self._decir_efirma("La contraseña no se guarda: abre la llave en esta PC y se olvida.")
        self._actualizar_controles()

    @Slot()
    def on_abrir_clicked(self):
        if self._cliente is not None:   # el boton dice "Cerrar"
            self.password_edit.clear()
            self._cerrar_efirma()
            return
        contrasena = self.password_edit.text()
        self.password_edit.clear()
        if not self.cer_edit.text() or not self.key_edit.text():
            self._decir_efirma("Elige el archivo .cer y el archivo .key.", error=True)
            return
        if not self.consentimiento_chk.isChecked():
            self._decir_efirma("Marca la autorización para usar la e.firma.", error=True)
            return
        try:
            firma = ef.cargar(self.cer_edit.text(), self.key_edit.text(), contrasena)
        except ef.ErrorEfirma as exc:
            self._decir_efirma(str(exc), error=True)
            return
        if not vault.is_valid_rfc_folder(firma.rfc):
            self._decir_efirma(f"El RFC del certificado no es válido: {firma.rfc}", error=True)
            return
        self.bitacora.registrar_consentimiento(
            firma.rfc, self.consentimiento_chk.text())
        settings.set_efirma(firma.rfc, self.cer_edit.text(), self.key_edit.text())
        self._cliente = ClienteSat(firma)
        self._decir_efirma(
            f"✓ {firma.rfc} · {firma.certificado.nombre}. Lista hasta que cierres la app.",
            bien=True)
        self._timer.start()
        self._reloj.start()
        self._actualizar_controles()
        self._refrescar()
        self._revision_automatica()   # retoma lo que quedo pendiente

    # --- Pedir y revisar ------------------------------------------------------------
    @property
    def bitacora(self):
        ruta = os.path.join(paths.BASE_APP_DIR, sol.DB_NAME)
        if self._bitacora is None or self._bitacora.ruta != ruta:
            self._bitacora = sol.Bitacora(ruta)
        return self._bitacora

    def _tipos(self):
        return [t for t, chk in zip(vault.TIPOS, (self.emitidas_chk, self.recibidas_chk))
                if chk.isChecked()]

    def _periodos(self):
        anio = self.anio_combo.currentText()
        return [f"{anio}-{i:02d}" for i, b in enumerate(self.mes_btns, start=1)
                if b.isChecked()]

    @Slot()
    def _al_cambiar_anio(self):
        """Cada año empieza sin meses marcados y con los que no existen en gris."""
        anio = self.anio_combo.currentText()
        for i, boton in enumerate(self.mes_btns, start=1):
            boton.setChecked(False)
            try:
                servicio.ventana(f"{anio}-{i:02d}")
                boton.setEnabled(True)
            except ValueError:
                boton.setEnabled(False)

    @Slot()
    def on_solicitar_clicked(self):
        tipos, periodos = self._tipos(), self._periodos()
        if self._cliente is None or not tipos or not periodos:
            return
        if not self.bitacora.activas(self._cliente.efirma.rfc):
            self._olvidar_tanda()   # lo anterior ya termino: cuenta nueva
        self._iniciar(tipos, periodos)
        for boton in self.mes_btns:
            boton.setChecked(False)

    @Slot()
    def on_revisar_clicked(self):
        self._iniciar()

    @Slot()
    def _revision_automatica(self):
        if self._cliente is not None and self.bitacora.activas(self._cliente.efirma.rfc):
            self._iniciar()

    def _iniciar(self, tipos=(), periodos=()):
        if self._cliente is None or self.ocupada or self._bloqueada:
            return
        self._poner_ocupada(True)
        self._thread = QThread(self)
        self._worker = DescargaWorker(
            self._cliente, self.bitacora, settings.get_vault_root(),
            os.path.join(paths.BASE_APP_DIR, CARPETA_PAQUETES), tipos, periodos)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.log.connect(self._on_log)
        self._worker.avance.connect(self._on_avance)
        for fin, slot in ((self._worker.finished, self._on_terminado),
                          (self._worker.failed, self._on_fallo)):
            fin.connect(slot)
            fin.connect(self._thread.quit)
            fin.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.finished.connect(self._on_hilo_cerrado)
        self._thread.start()

    @Slot(str)
    def _on_log(self, texto):
        self.log_view.appendPlainText(f"{datetime.now():%H:%M}  {texto}")
        self._refrescar()

    @Slot(str, int, int)
    def _on_avance(self, texto, hechos, total):
        """El paso que se esta haciendo ahora mismo."""
        self._pintar_avance(texto, hechos, total)

    def _pintar_avance(self, texto, hechos=0, total=0, color=""):
        self.avance_label.setStyleSheet(f"color: {color};" if color else "")
        self.avance_label.setText(texto)
        self.avance_label.setVisible(bool(texto))
        self.avance_bar.setVisible(bool(texto))
        self.avance_bar.setRange(0, total)   # 0..0 = barra en movimiento
        self.avance_bar.setValue(hechos)

    def _olvidar_tanda(self):
        self._tanda, self._nuevos = set(), 0
        self._desde = datetime.now().isoformat(timespec="seconds")
        self._pintar_avance("")

    @Slot()
    def _mostrar_espera(self):
        """Entre un paso y otro: cuanto va de lo pedido y cuando se vuelve a
        preguntar, o como termino. Mientras el hilo trabaja manda `_on_avance`."""
        if self.ocupada or self._cliente is None or not self._tanda:
            return
        estados = {s["id"]: s["estado"] for s in self.bitacora.listar()}
        total = len(self._tanda)
        pendientes = sum(estados.get(i) in sol.ACTIVAS for i in self._tanda)
        if pendientes:
            m, s = divmod(max(self._timer.remainingTime(), 0) // 1000, 60)
            self._pintar_avance(
                f"Esperando al SAT: {total - pendientes} de {total} solicitudes "
                f"terminadas · próxima revisión en {m}:{s:02d}",
                total - pendientes, total)
            return
        fallidas = sum(estados.get(i) in (sol.FALLO, sol.INCOMPLETA, sol.RECHAZADA)
                       for i in self._tanda)
        texto = f"Terminado: {self._nuevos} XML nuevos en la bóveda."
        if fallidas:
            texto += (f" {fallidas} de {total} solicitudes fallaron o quedaron "
                      "incompletas: revisa la tabla.")
        self._pintar_avance(texto, total, total,
                            color="#d64545" if fallidas else "#2e9e5b")

    @Slot(int)
    def _on_terminado(self, nuevos):
        self._nuevos += nuevos
        if nuevos:
            self.boveda_actualizada.emit(nuevos)

    @Slot(str)
    def _on_fallo(self, mensaje):
        self._on_log(f"ERROR inesperado: {mensaje}")

    @Slot()
    def _on_hilo_cerrado(self):
        self._thread = self._worker = None
        self._poner_ocupada(False)
        self._pintar_avance("")     # fuera el ultimo paso, ya termino
        self._refrescar()

    def seleccionar_cliente(self, rfc):
        indice = self.guardadas_combo.findText(rfc)
        if indice > 0 and self._cliente is None:
            self.guardadas_combo.setCurrentIndex(indice)
            self._elegir_guardada(indice)

    def detener(self):
        """Al cerrar la app: pide parar y espera un momento. Lo pendiente queda
        en la bitacora y se retoma la proxima vez."""
        self._timer.stop()
        if self._thread is None:
            return
        self._worker.cancelar()
        self._thread.quit()
        if not self._thread.wait(5000):   # atorado esperando al SAT
            self._thread.terminate()
            self._thread.wait(1000)

    # --- Estado visible -----------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        self._actualizar_controles()   # la ruta de la boveda pudo cambiar

    def set_bloqueada(self, bloqueada):
        """La boveda se esta mudando: no se puede escribir en ella."""
        self._bloqueada = bloqueada
        self._actualizar_controles()

    def _poner_ocupada(self, ocupada):
        self.ocupada = ocupada
        self._actualizar_controles()
        self.ocupada_cambio.emit(ocupada)

    @Slot()
    def _actualizar_controles(self):
        abierta = self._cliente is not None
        libre = not self.ocupada and not self._bloqueada
        for w in (self.guardadas_combo, self.cer_btn, self.key_btn,
                  self.password_edit, self.consentimiento_chk):
            w.setEnabled(not abierta)
        self.abrir_btn.setText("Cerrar" if abierta else "Abrir")
        self.abrir_btn.setEnabled(not self.ocupada)
        n = len(self._tipos()) * len(self._periodos())
        self.resumen_label.setText(
            "Abre primero la e.firma." if not abierta
            else "Marca uno o más meses." if not n
            else f"{n} {'solicitud' if n == 1 else 'solicitudes'}: una por mes y dirección.")
        self.solicitar_btn.setEnabled(abierta and libre and n > 0)
        self.revisar_btn.setEnabled(abierta and libre)
        rfc = self._cliente.efirma.rfc if abierta else "RFC"
        boveda = settings.get_vault_root()
        self.destino_label.setText(
            f"Se guardan en {os.path.basename(boveda)}\\{rfc}, por año y mes. Lo que ya "
            "tienes no se toca. En Recibidas el SAT solo entrega XML vigentes, "
            "no los cancelados.")
        self.destino_label.setToolTip(os.path.join(boveda, rfc))

    def _refrescar(self):
        solicitudes = self.bitacora.listar()
        self.modelo.setRowCount(0)
        for s in solicitudes:
            texto, color = _ESTADOS[s["estado"]]
            fila = [QStandardItem(str(v)) for v in (
                datetime.fromisoformat(s["creada"]).strftime("%d/%m %H:%M"), s["rfc"],
                s["tipo"], s["periodo"], texto, s["num_cfdi"] or "",
                s["guardados"] or "", s["mensaje"])]
            fila[4].setForeground(QColor(color))
            fila[7].setToolTip(s["mensaje"])
            for celda in fila[5:7]:
                celda.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.modelo.appendRow(fila)

        for columna in range(len(_COLUMNAS) - 1):   # la ultima ocupa lo que sobre
            self.tabla.resizeColumnToContents(columna)

        activas = [s for s in solicitudes if s["estado"] in sol.ACTIVAS]
        if not solicitudes:
            texto = "Todavía no has pedido nada."
        elif not activas:
            texto = "Sin pendientes."
        else:
            cerradas = sorted({s["rfc"] for s in activas} - (
                {self._cliente.efirma.rfc} if self._cliente else set()))
            texto = (f"{len(activas)} pendientes. El SAT puede tardar de minutos a varias "
                     "horas; se revisa solo cada 2 minutos y puedes cerrar la app.")
            if cerradas:
                texto += f" Abre la e.firma de {', '.join(cerradas)} para continuar."
        self.estado_label.setText(texto)

        if self._cliente is not None:
            rfc = self._cliente.efirma.rfc
            # El folio provisional cambia al aceptarlo el SAT: fuera los viejos.
            self._tanda &= {s["id"] for s in solicitudes}
            self._tanda |= {
                s["id"] for s in solicitudes if s["rfc"] == rfc
                and (s["estado"] in sol.ACTIVAS or s["creada"] >= self._desde)}
        self._mostrar_espera()
