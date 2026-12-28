"""Alta y edición de un cliente: e.firma y/o contraseña del SAT.

La contraseña de la e.firma se usa para comprobar que abre la llave y no se
guarda (salvo la opción del programador). La contraseña del SAT (antes CIEC) se
guarda cifrada y sirve para descargar por el portal cuando no hay e.firma. Los
diálogos solo salen por un clic del usuario.
"""
import os
from datetime import date, datetime

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QGridLayout, QLineEdit, QMessageBox, QScrollArea,
    QVBoxLayout, QWidget,
)

from cfdi_app import settings, vault
from cfdi_app.avisos import correo, servicio
from cfdi_app.avisos.almacen import Almacen
from cfdi_app.clientes import credenciales as cred
from cfdi_app.clientes import datos
from cfdi_app.sat_descarga import efirma as ef
from cfdi_app.ui import estilo

TEXTO_CONSENTIMIENTO = ("Tengo autorización del titular para usar su e.firma o su "
                        "contraseña y descargar sus CFDI del SAT")


class ClienteForm(QWidget):
    volver = Signal()
    guardado = Signal(str)                        # rfc
    guardado_para_descargar = Signal(str, object)  # rfc, Efirma ya abierta

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rfc = ""          # el que se edita ("" = alta)
        self._cert = None
        self._borrar_ciec = False
        self.setStyleSheet(estilo.ESTILO)
        self._build_ui()
        self.nuevo()

    # --- Interfaz -----------------------------------------------------------
    def _build_ui(self):
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(24, 16, 24, 16)
        raiz.setSpacing(14)
        cabecera, self.volver_btn = estilo.encabezado("Nuevo cliente", "←  Clientes")
        self.titulo = cabecera.itemAt(2).widget()
        self.volver_btn.clicked.connect(self._cancelar)
        raiz.addLayout(cabecera)

        marco, caja = estilo.tarjeta(espacio=9)
        marco.setMaximumWidth(760)
        marco.setMinimumWidth(680)
        caja.addWidget(estilo.label("Cliente", "preg"))
        rejilla = QGridLayout()
        rejilla.setColumnMinimumWidth(0, 130)
        self.rfc_edit = QLineEdit()
        self.rfc_edit.setMaxLength(13)
        self.rfc_edit.setFixedWidth(200)
        self.nombre_edit = QLineEdit()
        rejilla.addWidget(estilo.label("RFC"), 0, 0)
        rejilla.addWidget(self.rfc_edit, 0, 1)
        rejilla.addWidget(estilo.label("Nombre"), 1, 0)
        rejilla.addWidget(self.nombre_edit, 1, 1)
        caja.addLayout(rejilla)
        caja.addWidget(estilo.raya())

        caja.addWidget(estilo.label("e.firma (si la tienes)", "preg"))
        caja.addWidget(estilo.label(
            "Elige el .cer y el RFC y el nombre se llenan solos. Si el cliente no te "
            "la da, brinca a la contraseña del SAT.", "nota", True))

        rejilla = QGridLayout()
        rejilla.setColumnMinimumWidth(0, 130)
        self.cer_edit, self.key_edit = QLineEdit(), QLineEdit()
        self.cer_btn, self.key_btn = estilo.boton("Elegir…"), estilo.boton("Elegir…")
        for i, (texto, campo, boton) in enumerate((
                ("Certificado (.cer)", self.cer_edit, self.cer_btn),
                ("Llave (.key)", self.key_edit, self.key_btn))):
            campo.setReadOnly(True)
            rejilla.addWidget(estilo.label(texto), i, 0)
            rejilla.addWidget(campo, i, 1)
            rejilla.addWidget(boton, i, 2)
        caja.addLayout(rejilla)

        ficha, dentro = estilo.tarjeta("aviso", (14, 10, 14, 10), 2)
        self.quien_label = estilo.label("", "fuerte", True)
        self.vigencia_label = estilo.label("", "", True)
        dentro.addWidget(self.quien_label)
        dentro.addWidget(self.vigencia_label)
        self.ficha = ficha
        caja.addWidget(ficha)

        rejilla = QGridLayout()
        rejilla.setColumnMinimumWidth(0, 130)
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.probar_btn = estilo.boton("Probar")
        self.password_label = estilo.label("", "nota", True)
        self.recordar_chk = QCheckBox(
            "Recordar la contraseña de esta e.firma en esta PC (opción de programador)")
        rejilla.addWidget(estilo.label("Contraseña e.firma"), 0, 0)
        rejilla.addWidget(self.password_edit, 0, 1)
        rejilla.addWidget(self.probar_btn, 0, 2)
        rejilla.addWidget(self.password_label, 1, 1)
        rejilla.addWidget(self.recordar_chk, 2, 1, 1, 2)
        caja.addLayout(rejilla)
        caja.addWidget(estilo.raya())

        caja.addWidget(estilo.label("Contraseña del SAT", "preg"))
        caja.addWidget(estilo.label(
            "La que antes se llamaba CIEC. Con ella se descarga por el portal del SAT "
            "cuando no hay e.firma (el captcha lo tecleas tú). Se guarda cifrada en "
            "esta PC.", "nota", True))
        self.ciec_estado = estilo.label("", "fuerte")
        self.ciec_cambiar_btn = estilo.boton("Cambiar…")
        self.ciec_borrar_btn = estilo.boton("Borrar")
        caja.addLayout(estilo.fila(
            self.ciec_estado, self.ciec_cambiar_btn, self.ciec_borrar_btn, None))
        self.ciec_edit = QLineEdit()
        self.ciec_edit.setEchoMode(QLineEdit.Password)
        self.ciec_edit.setPlaceholderText("Contraseña del SAT")
        self.ciec_edit.setFixedWidth(300)
        self.ciec_ver_btn = estilo.boton("Mostrar", marcable=True)
        caja.addLayout(estilo.fila(self.ciec_edit, self.ciec_ver_btn, None))
        caja.addSpacing(6)
        self.consentimiento_chk = QCheckBox(TEXTO_CONSENTIMIENTO)
        caja.addWidget(self.consentimiento_chk)
        caja.addWidget(estilo.raya())

        caja.addWidget(estilo.label("Aviso de vencimiento al cliente", "preg"))
        self.avisar_chk = QCheckBox("Avisar también a este cliente por correo")
        caja.addWidget(self.avisar_chk)
        self.correo_edit = QLineEdit()
        self.correo_edit.setPlaceholderText("correo del cliente")
        self.correo_edit.setFixedWidth(300)
        self.ver_correo_btn = estilo.boton("Ver el correo")
        caja.addLayout(estilo.fila(self.correo_edit, self.ver_correo_btn, None))
        caja.addWidget(estilo.label(
            "Apagado, solo tú recibes los avisos. Necesita la revisión diaria y tu "
            "cuenta de correo (botón Avisos en Clientes).", "nota", True))
        caja.addWidget(estilo.raya())

        self.error_label = estilo.label("", "", True)
        self.error_label.hide()     # solo ocupa lugar cuando hay algo que decir
        caja.addWidget(self.error_label)
        self.quitar_btn = estilo.boton("Quitar cliente…")
        self.quitar_nota = estilo.label("No borra sus XML.", "nota")
        self.cancelar_btn = estilo.boton("Cancelar")
        self.guardar_btn = estilo.boton("Guardar")
        self.descargar_btn = estilo.boton("Guardar y descargar  →", "primario")
        caja.addLayout(estilo.fila(
            self.quitar_btn, self.quitar_nota, None, self.cancelar_btn,
            self.guardar_btn, self.descargar_btn))

        contenido = QWidget()
        centrado = QVBoxLayout(contenido)
        centrado.setContentsMargins(0, 0, 0, 0)
        centrado.addLayout(estilo.fila(None, marco, None))
        centrado.addStretch(1)
        zona = QScrollArea()
        zona.setWidgetResizable(True)
        zona.setFrameShape(QScrollArea.NoFrame)
        zona.setWidget(contenido)
        raiz.addWidget(zona, 1)

        self.cer_btn.clicked.connect(self._elegir_cer)
        self.key_btn.clicked.connect(self._elegir_key)
        self.probar_btn.clicked.connect(self._probar)
        self.password_edit.returnPressed.connect(self._probar)
        self.ciec_cambiar_btn.clicked.connect(self._cambiar_ciec)
        self.ciec_borrar_btn.clicked.connect(self._marcar_borrar_ciec)
        self.ciec_ver_btn.toggled.connect(lambda ver: self.ciec_edit.setEchoMode(
            QLineEdit.Normal if ver else QLineEdit.Password))
        self.cancelar_btn.clicked.connect(self._cancelar)
        self.guardar_btn.clicked.connect(lambda: self._guardar(False))
        self.descargar_btn.clicked.connect(lambda: self._guardar(True))
        self.quitar_btn.clicked.connect(self._quitar)
        self.ver_correo_btn.clicked.connect(self._ver_correo)

    # --- Carga -------------------------------------------------------------
    def nuevo(self):
        self._cargar("")

    def editar(self, rfc):
        self._cargar(rfc)

    def _cargar(self, rfc):
        self._rfc, self._cert, self._borrar_ciec = rfc, None, False
        cliente = (datos.catalogo().obtener(rfc) if rfc else None) or {}
        self.titulo.setText("Editar cliente" if rfc else "Nuevo cliente")
        self._limpiar_secretos()
        self.rfc_edit.setText(rfc)
        self.rfc_edit.setReadOnly(bool(rfc))
        self.nombre_edit.setText(cliente.get("nombre", ""))
        self.nombre_edit.setReadOnly(False)
        self.cer_edit.setText("")
        self.key_edit.setText(cliente.get("key", ""))
        self.consentimiento_chk.setChecked(
            bool(rfc) and datos.bitacora().tiene_consentimiento(rfc))
        self.error_label.hide()
        self.quien_label.setText(rfc)
        estilo.pinta(self.vigencia_label, None, "")
        self.ficha.setVisible(False)       # sale al elegir el certificado
        if cliente.get("cer"):
            self._poner_cer(cliente["cer"])

        direccion, avisar = Almacen().contacto(rfc) if rfc else ("", False)
        self.correo_edit.setText(direccion)
        self.avisar_chk.setChecked(avisar)

        recordar = settings.get_recordar_efirma()
        self.recordar_chk.setVisible(recordar)
        self.recordar_chk.setChecked(
            recordar and bool(rfc) and datos.credenciales().tiene(rfc, cred.EFIRMA))
        self.password_label.setText("No se guarda: se pide al descargar.")
        estilo.pinta(self.password_label)
        self._mostrar_ciec(bool(rfc) and datos.credenciales().tiene(rfc, cred.CIEC))
        for w in (self.quitar_btn, self.quitar_nota):
            w.setVisible(bool(cliente))

    def _limpiar_secretos(self):
        self.password_edit.clear()
        self.ciec_edit.clear()
        self.ciec_ver_btn.setChecked(False)

    def _mostrar_ciec(self, guardada):
        estilo.pinta(self.ciec_estado, "ok", "✓  Guardada")
        for w in (self.ciec_estado, self.ciec_cambiar_btn, self.ciec_borrar_btn):
            w.setVisible(guardada)
        for w in (self.ciec_edit, self.ciec_ver_btn):
            w.setVisible(not guardada)

    @Slot()
    def _cambiar_ciec(self):
        self._borrar_ciec = False
        self._mostrar_ciec(False)
        self.ciec_edit.setFocus()

    @Slot()
    def _marcar_borrar_ciec(self):
        self._borrar_ciec = True
        estilo.pinta(self.ciec_estado, "esp", "Se borrará al guardar")

    # --- e.firma ------------------------------------------------------------
    @Slot()
    def _elegir_cer(self):
        ruta, _ = QFileDialog.getOpenFileName(
            self, "Certificado de la e.firma", os.path.dirname(self.cer_edit.text()),
            "Certificado (*.cer)")
        if not ruta:
            return
        self.key_edit.clear()
        carpeta = os.path.dirname(ruta)
        llaves = [n for n in os.listdir(carpeta) if n.lower().endswith(".key")]
        if len(llaves) == 1:     # al probar se comprueba que casen
            self.key_edit.setText(os.path.join(carpeta, llaves[0]))
        self._poner_cer(ruta)

    @Slot()
    def _elegir_key(self):
        ruta, _ = QFileDialog.getOpenFileName(
            self, "Llave de la e.firma",
            os.path.dirname(self.key_edit.text() or self.cer_edit.text()), "Llave (*.key)")
        if ruta:
            self.key_edit.setText(ruta)

    def _poner_cer(self, ruta):
        """Muestra de quien es el certificado antes de pedir la contraseña."""
        self.cer_edit.setText(ruta)
        self._cert = None
        self.ficha.setVisible(True)
        if not self._rfc:
            self.rfc_edit.clear()
            self.rfc_edit.setReadOnly(False)
            self.nombre_edit.setReadOnly(False)
        try:
            cert = ef.leer_certificado(ruta)
        except ef.ErrorEfirma as exc:
            self.quien_label.setText(self._rfc)
            estilo.pinta(self.vigencia_label, "mal", str(exc))
            return
        self.quien_label.setText(f"{cert.rfc}  ·  {cert.nombre}")
        problema = ""
        if cert.es_sello:
            problema = "Ese es un sello digital (CSD), no la e.firma."
        elif self._rfc and cert.rfc != self._rfc:
            problema = f"Ese certificado es de {cert.rfc}, no de {self._rfc}."
        elif not vault.is_valid_rfc_folder(cert.rfc):
            problema = f"El RFC del certificado no es válido: {cert.rfc}"
        if problema:
            estilo.pinta(self.vigencia_label, "mal", problema)
            return
        self._cert = cert
        self.rfc_edit.setText(cert.rfc)
        self.nombre_edit.setText(cert.nombre)
        self.rfc_edit.setReadOnly(True)
        self.nombre_edit.setReadOnly(True)
        vencida = cert.vencido()
        estilo.pinta(
            self.vigencia_label, "mal" if vencida else "ok",
            f"✕  Esta e.firma venció el {cert.vence:%d/%m/%Y}" if vencida
            else f"✓  e.firma vigente hasta el {cert.vence:%d/%m/%Y}")

    def _abrir(self, contrasena):
        return ef.cargar(self.cer_edit.text(), self.key_edit.text(), contrasena)

    @Slot()
    def _probar(self):
        if not self.cer_edit.text() or not self.key_edit.text():
            estilo.pinta(self.password_label, "mal", "Elige primero el .cer y el .key.")
            return
        try:
            self._abrir(self.password_edit.text())
        except ef.ErrorEfirma as exc:
            estilo.pinta(self.password_label, "mal", str(exc))
            return
        estilo.pinta(self.password_label, "ok",
                     "✓  La contraseña abre la llave. No se guarda.")

    @Slot()
    def _ver_correo(self):
        """Clic directo: el texto tal como le llegaria al cliente."""
        if not self._cert:
            return self._error("Elige primero el certificado del cliente.")
        ejemplo = servicio.Vigencia(
            self._cert.rfc, self._cert.nombre, self._cert.vence.date())
        asunto, cuerpo = correo.para_cliente(
            ejemplo, date.today(), settings.get_avisos()["firma"])
        QMessageBox.information(
            self, "Correo al cliente", f"Asunto: {asunto}\n\n{cuerpo}")

    # --- Guardar ---------------------------------------------------------------
    def _error(self, texto):
        estilo.pinta(self.error_label, "mal", texto)
        self.error_label.show()

    def _guardar(self, descargar):
        self.error_label.hide()
        cer, key = self.cer_edit.text(), self.key_edit.text()
        rfc = (self._cert.rfc if self._cert
               else self._rfc or self.rfc_edit.text().strip().upper())
        sin_efirma = not cer and not key
        if not sin_efirma and (not self._cert or not key):
            return self._error("Revisa el certificado y la llave de la e.firma.")
        if not vault.is_valid_rfc_folder(rfc):
            return self._error("Escribe un RFC válido o elige el .cer.")
        previo = datos.catalogo().obtener(rfc) or {}
        if sin_efirma and not self._rfc and previo.get("cer"):
            return self._error("Ese RFC ya está dado de alta: ábrelo desde Clientes.")
        clave = bool(self.ciec_edit.text()) or (
            not self._borrar_ciec and datos.credenciales().tiene(rfc, cred.CIEC))
        if sin_efirma and not clave and (descargar or not self._rfc):
            return self._error("Pon su e.firma o su contraseña del SAT.")
        if (not sin_efirma or clave) and not self.consentimiento_chk.isChecked():
            return self._error("Marca la autorización del titular.")
        direccion, avisar = self.correo_edit.text().strip(), self.avisar_chk.isChecked()
        if avisar and "@" not in direccion:
            return self._error("Escribe un correo válido para avisar al cliente.")

        contrasena, firma = self.password_edit.text(), None
        credenciales = datos.credenciales()
        recordar = settings.get_recordar_efirma() and self.recordar_chk.isChecked()
        if not contrasena and settings.get_recordar_efirma():
            contrasena = credenciales.leer(rfc, cred.EFIRMA) or ""
        if contrasena and not sin_efirma:
            try:
                firma = self._abrir(contrasena)
            except ef.ErrorEfirma as exc:
                return self._error(str(exc))
        if firma is None and not sin_efirma and (recordar or (descargar and not clave)):
            return self._error("Escribe la contraseña de la e.firma.")

        try:
            if self.ciec_edit.text():
                credenciales.guardar(rfc, cred.CIEC, self.ciec_edit.text())
            elif self._borrar_ciec:
                credenciales.borrar(rfc, cred.CIEC)
            if recordar:
                credenciales.guardar(rfc, cred.EFIRMA, contrasena)
            else:
                credenciales.borrar(rfc, cred.EFIRMA)
        except cred.ErrorCredencial as exc:
            return self._error(str(exc))

        catalogo = datos.catalogo()
        catalogo.guardar(
            rfc, self._cert.nombre if self._cert else self.nombre_edit.text().strip(),
            cer, key, self._cert.vence if self._cert else "")
        Almacen().guardar_contacto(rfc, direccion, avisar)
        if (not sin_efirma or clave) and self.consentimiento_chk.isChecked():
            datos.bitacora().registrar_consentimiento(rfc, TEXTO_CONSENTIMIENTO)
        if not sin_efirma:
            settings.set_efirma(rfc, cer, key)
        settings.set_last_rfc(rfc)
        self._limpiar_secretos()
        if descargar:
            self.guardado_para_descargar.emit(rfc, firma)
        else:
            self.guardado.emit(rfc)

    @Slot()
    def _quitar(self):
        respuesta = QMessageBox.question(
            self, "Quitar cliente",
            f"¿Quitar a {self._rfc} de Clientes y olvidar sus contraseñas?\n\n"
            "Sus XML de la bóveda y sus archivos .cer y .key no se tocan.")
        if respuesta != QMessageBox.Yes:
            return
        datos.quitar_cliente(self._rfc)
        self._limpiar_secretos()
        self.guardado.emit(self._rfc)

    @Slot()
    def _cancelar(self):
        self._limpiar_secretos()
        self.volver.emit()
