"""Ventana «Avisos de e.firma»: cuando avisar y por donde.

Solo presenta y pide; guardar y mandar lo hace el paquete `avisos`. Se abre por
un clic del usuario y no saca dialogos desde hilos: el resultado de las pruebas
se escribe en la propia ventana.
"""
import queue
import sys
import threading
from datetime import date

from PySide6.QtCore import QTime, QTimer, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QGridLayout, QLineEdit, QScrollArea,
    QTimeEdit, QVBoxLayout, QWidget,
)

from cfdi_app import settings
from cfdi_app.avisos import calendario, correo, notificacion, servicio, tarea
from cfdi_app.avisos.almacen import Almacen
from cfdi_app.clientes import credenciales as cred
from cfdi_app.ui import estilo


def _numeros(texto):
    """«5, 3, 2» -> [5, 3, 2]; ValueError si hay algo que no es un numero > 0."""
    lista = [int(x) for x in texto.replace(";", ",").split(",") if x.strip()]
    if any(n <= 0 for n in lista):
        raise ValueError(texto)
    return lista


class AvisosDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Avisos de e.firma")
        self.setStyleSheet(estilo.ESTILO)
        self._bandeja = None
        self._respuesta = queue.Queue()      # del hilo que manda la prueba
        self._tarea_activa = tarea.registrada()
        self._build_ui()
        self._cargar()
        self.resize(660, 680)

    # --- Interfaz -----------------------------------------------------------
    def _build_ui(self):
        contenido = QWidget()
        caja = QVBoxLayout(contenido)
        caja.setSpacing(8)

        caja.addWidget(estilo.label("Cuándo avisar", "preg"))
        self.meses_edit, self.dias_edit = QLineEdit(), QLineEdit()
        rejilla = QGridLayout()
        rejilla.setColumnMinimumWidth(0, 190)
        for i, (texto, campo) in enumerate((("Meses antes", self.meses_edit),
                                            ("Días antes", self.dias_edit))):
            rejilla.addWidget(estilo.label(texto), i, 0)
            rejilla.addWidget(campo, i, 1)
        caja.addLayout(rejilla)
        caja.addWidget(estilo.label(
            "Separados por comas. Si ya venció, se avisa una vez al mes. En la app "
            "se ven siempre, sin configurar nada más.", "nota", True))
        caja.addWidget(estilo.raya())

        caja.addWidget(estilo.label("Sin abrir la app", "preg"))
        self.tarea_chk = QCheckBox("Revisar todos los días (tarea de Windows) a las")
        self.hora_edit = QTimeEdit()
        self.hora_edit.setDisplayFormat("HH:mm")
        caja.addLayout(estilo.fila(self.tarea_chk, self.hora_edit, None))
        caja.addWidget(estilo.label(
            "Funciona con la PC encendida y tu sesión iniciada. Si estaba apagada "
            "a esa hora, revisa en cuanto se pueda.", "nota", True))
        self.notificacion_chk = QCheckBox("Mostrar notificación de Windows")
        self.probar_notificacion_btn = estilo.boton("Probar")
        caja.addLayout(estilo.fila(
            self.notificacion_chk, None, self.probar_notificacion_btn))
        caja.addWidget(estilo.raya())

        caja.addWidget(estilo.label("Correo", "preg"))
        caja.addWidget(estilo.label(
            "Sale de tu propia cuenta. Con Gmail se usa una contraseña de "
            "aplicación, no la normal. Se guarda cifrada en esta PC.", "nota", True))
        self.destinatario_edit, self.cuenta_edit = QLineEdit(), QLineEdit()
        self.password_edit, self.servidor_edit = QLineEdit(), QLineEdit()
        self.puerto_edit, self.firma_edit = QLineEdit(), QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.destinatario_edit.setPlaceholderText("vacío = no mandarme correo")
        self.cuenta_edit.setPlaceholderText("vacío = la misma")
        self.firma_edit.setPlaceholderText("tu nombre o el de tu despacho")
        rejilla = QGridLayout()
        rejilla.setColumnMinimumWidth(0, 190)
        for i, (texto, campo) in enumerate((
                ("Avisarme a", self.destinatario_edit),
                ("Cuenta que envía", self.cuenta_edit),
                ("Contraseña de aplicación", self.password_edit),
                ("Servidor SMTP", self.servidor_edit),
                ("Puerto", self.puerto_edit),
                ("Firma en correos a clientes", self.firma_edit))):
            rejilla.addWidget(estilo.label(texto), i, 0)
            rejilla.addWidget(campo, i, 1)
        caja.addLayout(rejilla)
        self.password_estado = estilo.label("", "nota")
        self.borrar_password_btn = estilo.boton("Borrar contraseña")
        caja.addLayout(estilo.fila(
            self.password_estado, None, self.borrar_password_btn))
        self.google_btn = estilo.boton("Crear contraseña de aplicación en Google…", "liga")
        self.probar_btn = estilo.boton("Probar envío")
        caja.addLayout(estilo.fila(self.google_btn, None, self.probar_btn))
        caja.addWidget(estilo.label(
            "Para avisar también a un cliente, actívalo al editarlo en Clientes.",
            "nota", True))
        caja.addWidget(estilo.raya())

        caja.addWidget(estilo.label("Calendario", "preg"))
        caja.addWidget(estilo.label(
            "Un evento en cada fecha de aviso, para Google Calendar u Outlook: "
            "avisa aunque esta PC esté apagada. Vuelve a importarlo cuando agregues "
            "o renueves una e.firma.", "nota", True))
        self.ics_btn = estilo.boton("Guardar calendario (.ics)…")
        caja.addLayout(estilo.fila(self.ics_btn, None))
        caja.addStretch(1)

        zona = QScrollArea()
        zona.setWidgetResizable(True)
        zona.setFrameShape(QScrollArea.NoFrame)
        zona.setWidget(contenido)
        raiz = QVBoxLayout(self)
        raiz.addWidget(zona, 1)
        self.mensaje_label = estilo.label("", "", True)
        raiz.addWidget(self.mensaje_label)
        self.cerrar_btn = estilo.boton("Cerrar")
        self.guardar_btn = estilo.boton("Guardar", "primario")
        raiz.addLayout(estilo.fila(None, self.cerrar_btn, self.guardar_btn))

        self.guardar_btn.clicked.connect(self._guardar)
        self.cerrar_btn.clicked.connect(self.reject)
        self.probar_btn.clicked.connect(self._probar_correo)
        self.probar_notificacion_btn.clicked.connect(self._probar_notificacion)
        self.borrar_password_btn.clicked.connect(self._borrar_password)
        self.google_btn.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl(correo.URL_CONTRASENA_DE_APLICACION)))
        self.ics_btn.clicked.connect(self._guardar_calendario)
        for b in self.findChildren(type(self.guardar_btn)):
            b.setAutoDefault(False)

        # La tarea, la notificacion y la contraseña cifrada son de Windows.
        if sys.platform != "win32":
            for w in (self.tarea_chk, self.hora_edit, self.password_edit,
                      self.probar_btn):
                w.setEnabled(False)

    def _cargar(self):
        cfg = settings.get_avisos()
        self.meses_edit.setText(", ".join(map(str, cfg["meses"])))
        self.dias_edit.setText(", ".join(map(str, cfg["dias"])))
        self.tarea_chk.setChecked(self._tarea_activa)
        self.hora_edit.setTime(QTime.fromString(cfg["hora"], "HH:mm"))
        self.notificacion_chk.setChecked(cfg["notificacion"])
        self.destinatario_edit.setText(cfg["destinatario"])
        self.cuenta_edit.setText(cfg["cuenta"])
        self.servidor_edit.setText(cfg["servidor"])
        self.puerto_edit.setText(str(cfg["puerto"]))
        self.firma_edit.setText(cfg["firma"])
        self._mostrar_estado_password()
        error = Almacen().ultimo_error()
        if error:
            self._decir("mal", f"El último correo no salió: {error}")

    def _mostrar_estado_password(self):
        hay = sys.platform == "win32" and bool(servicio.contrasena_smtp())
        self.password_estado.setText(
            "Ya hay una guardada; déjalo vacío para conservarla." if hay
            else "Todavía no hay ninguna guardada.")
        self.borrar_password_btn.setVisible(hay)

    def _decir(self, clave, texto):
        estilo.pinta(self.mensaje_label, clave, texto)

    # --- Acciones -------------------------------------------------------------
    def _leer_campos(self):
        """El diccionario de ajustes, o None (ya se dijo que esta mal)."""
        try:
            meses, dias = _numeros(self.meses_edit.text()), _numeros(self.dias_edit.text())
        except ValueError:
            return self._decir("mal", "En meses y días van números separados por comas.")
        if not meses and not dias:
            return self._decir("mal", "Deja al menos una anticipación.")
        destinatario = self.destinatario_edit.text().strip()
        if destinatario and "@" not in destinatario:
            return self._decir("mal", "El correo de «Avisarme a» no parece válido.")
        try:
            puerto = int(self.puerto_edit.text())
        except ValueError:
            return self._decir("mal", "El puerto debe ser un número (587 para Gmail).")
        return {
            "meses": meses, "dias": dias,
            "notificacion": self.notificacion_chk.isChecked(),
            "hora": self.hora_edit.time().toString("HH:mm"),
            "destinatario": destinatario,
            "cuenta": self.cuenta_edit.text().strip(),
            "servidor": self.servidor_edit.text().strip() or correo.SERVIDOR_GMAIL,
            "puerto": puerto, "firma": self.firma_edit.text().strip(),
        }

    def _guardar_ajustes(self):
        cfg = self._leer_campos()
        if cfg is None:
            return None
        contrasena = self.password_edit.text()
        if "gmail" in cfg["servidor"]:   # Google la muestra en grupos con espacios
            contrasena = "".join(contrasena.split())
        try:
            if contrasena:
                servicio.guardar_contrasena_smtp(contrasena)
        except cred.ErrorCredencial as error:
            self._decir("mal", str(error))
            return None
        settings.set_avisos(cfg)
        self.password_edit.clear()
        self._mostrar_estado_password()
        return cfg

    @Slot()
    def _guardar(self):
        anterior = settings.get_avisos()
        cfg = self._guardar_ajustes()
        if cfg is None:
            return
        quiere = self.tarea_chk.isChecked()
        try:
            if quiere and (not self._tarea_activa or cfg["hora"] != anterior["hora"]):
                tarea.registrar(cfg["hora"])
            elif not quiere and self._tarea_activa:
                tarea.quitar()
        except tarea.ErrorTarea as error:
            return self._decir("mal", f"Se guardaron los ajustes, pero: {error}")
        self._tarea_activa = quiere
        if quiere and not (cfg["notificacion"] or cfg["destinatario"] or cfg["cuenta"]):
            return self._decir("esp", "Guardado. La tarea no avisará nada hasta que "
                                      "actives la notificación o el correo.")
        if not quiere and (cfg["notificacion"] or cfg["destinatario"]):
            return self._decir("esp", "Guardado. Sin la revisión diaria no saldrán "
                                      "notificaciones ni correos.")
        self._decir("ok", "✓  Guardado.")

    @Slot()
    def _borrar_password(self):
        servicio.borrar_contrasena_smtp()
        self._mostrar_estado_password()

    @Slot()
    def _probar_notificacion(self):
        self._bandeja = notificacion.mostrar(
            "e.firma por vencer", "Así se verá el aviso de CFDI-app.", self)
        if not self._bandeja:
            return self._decir("mal", "Windows no puede mostrar la notificación.")
        QTimer.singleShot(notificacion.DURACION_MS, self._bandeja.hide)
        self._decir(None, "Enviada. Si no la ves, revisa «No molestar» en Windows.")

    @Slot()
    def _probar_correo(self):
        """Guarda y manda un correo de prueba a ti, nunca a un cliente."""
        cfg = self._guardar_ajustes()
        if cfg is None:
            return
        para = cfg["destinatario"] or cfg["cuenta"]
        if not para:
            return self._decir("mal", "Escribe tu correo en «Avisarme a».")
        contrasena = servicio.contrasena_smtp()
        self.probar_btn.setEnabled(False)
        self._decir(None, "Enviando…")

        def mandar():
            try:
                correo.enviar(cfg, contrasena, para, "CFDI-app: correo de prueba",
                              "Los avisos de e.firma quedaron configurados.\n")
                self._respuesta.put("")
            except Exception as error:
                self._respuesta.put(correo.explicar_error(error))

        threading.Thread(target=mandar, daemon=True).start()
        QTimer.singleShot(200, self._esperar_prueba)

    @Slot()
    def _esperar_prueba(self):
        try:
            problema = self._respuesta.get_nowait()
        except queue.Empty:
            QTimer.singleShot(200, self._esperar_prueba)
            return
        self.probar_btn.setEnabled(True)
        if problema:
            return self._decir("mal", problema)
        Almacen().anotar_error("")
        self._decir("ok", "✓  Salió el correo de prueba. Revisa también «No deseado».")

    @Slot()
    def _guardar_calendario(self):
        cfg = self._leer_campos()
        if cfg is None:
            return
        texto, cuantos = calendario.generar(
            servicio.vigencias(), cfg["meses"], cfg["dias"], date.today())
        if not cuantos:
            return self._decir("esp", "No hay fechas futuras: da de alta una e.firma "
                                      "en Clientes.")
        ruta, _ = QFileDialog.getSaveFileName(
            self, "Guardar calendario", "avisos-efirma.ics", "Calendario (*.ics)")
        if not ruta:
            return
        try:
            with open(ruta, "w", encoding="utf-8", newline="") as f:
                f.write(texto)
        except OSError as error:
            return self._decir("mal", f"No se pudo guardar: {error.strerror}")
        self._decir("ok", f"✓  Calendario guardado con {cuantos} eventos. Impórtalo "
                          "en tu calendario.")
