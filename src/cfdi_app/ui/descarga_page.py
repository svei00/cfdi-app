"""Página "Descargar del SAT": dos vistas, «Nueva descarga» y «Solicitudes».

Cada cliente va por su camino: con e.firma, por el Web Service; con solo la
contraseña del SAT, por el portal (`portal_panel`, embebido aqui; el captcha lo
resuelve el modelo local y, si falla, se escribe a mano). Varias e.firmas pueden quedar abiertas hasta cerrar la app. Lo que se pide se
anota primero en la bitácora (nada se pierde al cerrar) y un solo hilo lo manda
y lo revisa, cliente por cliente; la página vuelve a mirar cada dos minutos.

Widget autocontenido (ROADMAP §5.3): su hilo vive aquí. De MainWindow solo
recibe `set_bloqueada` y le avisa con `boveda_actualizada` / `ocupada_cambio`.
Ningún diálogo sale desde el hilo (regla anti-Bug-1).
"""
import calendar
import os
from datetime import date, datetime, timedelta

from PySide6.QtCore import Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QStandardItem
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QLineEdit, QPlainTextEdit, QProgressBar, QScrollArea,
    QStackedWidget, QVBoxLayout, QWidget,
)

from cfdi_app import paths, settings, vault
from cfdi_app.clientes import credenciales as cred
from cfdi_app.clientes import datos
from cfdi_app.sat_descarga import efirma as ef
from cfdi_app.sat_descarga import periodos
from cfdi_app.sat_descarga import solicitudes as sol
from cfdi_app.sat_descarga.cliente import ClienteSat
from cfdi_app.ui import estilo
from cfdi_app.ui.descarga_worker import DescargaWorker
from cfdi_app.ui.selector_periodo import SelectorPeriodo

REVISAR_CADA_MS = 2 * 60 * 1000
CARPETA_PAQUETES = "PaquetesSAT"
VENCEN_PAQUETES = timedelta(hours=72)
_COLUMNAS = ("Periodo", "CFDI", "Estado", "Total", "Nuevos", "Detalle", "Cliente")
_ANCHOS = (140, 90, 150, 60, 70, 300)
_ESTADOS = {
    sol.POR_PEDIR: ("◷  Por pedir", "esp"), sol.ENVIANDO: ("↑  Enviando", "inf"),
    sol.EN_PROCESO: ("◷  En espera", "esp"), sol.LISTA: ("↓  Por bajar", "inf"),
    sol.COMPLETA: ("✓  En la bóveda", "ok"), sol.INCOMPLETA: ("!  Incompleta", "mal"),
    sol.VACIA: ("—  Sin CFDI", "nada"), sol.FALLO: ("✕  Falló", "mal"),
    sol.RECHAZADA: ("✕  Rechazada", "mal"), sol.DIVIDIDA: ("÷  En partes", "nada"),
}
_CON_FALLA = (sol.FALLO, sol.INCOMPLETA, sol.RECHAZADA)
_REPETIBLES = (*_CON_FALLA, sol.VACIA, sol.COMPLETA)
NUEVA, SOLICITUDES, PORTAL = 0, 1, 2


def crear_portal(rfc, tipos, pedidos, padre):
    """El navegador se carga hasta que hace falta (pesa)."""
    from cfdi_app.ui.portal_panel import PanelPortal
    return PanelPortal(rfc, tipos, pedidos, padre)


def meses_hechos(solicitudes, rfc, tipos):
    """{(año, mes)} que se pidieron ya cerrados y quedaron completos, en TODAS
    las direcciones marcadas."""
    por_tipo = {tipo: set() for tipo in tipos}
    for s in solicitudes:
        if (s["rfc"] != rfc or s["tipo"] not in por_tipo
                or s["estado"] not in (sol.COMPLETA, sol.VACIA)):
            continue
        desde, hasta = periodos.limites(s["periodo"])
        creada = date.fromisoformat(s["creada"][:10])
        anio, mes = desde.year, desde.month
        while (anio, mes) <= (hasta.year, hasta.month):
            if (periodos.cubre(s["periodo"], anio, mes)
                    and creada > date(anio, mes, calendar.monthrange(anio, mes)[1])):
                por_tipo[s["tipo"]].add((anio, mes))
            anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return set.intersection(*por_tipo.values()) if por_tipo else set()


class DescargaPage(QWidget):
    go_home = Signal()
    nuevo_cliente = Signal()
    boveda_actualizada = Signal(int)   # XML nuevos
    ocupada_cambio = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ocupada = False
        self._bloqueada = False
        self.portal_activo = False   # hay una descarga por el portal en curso
        self._portal = None
        self._solo_clave = set()     # clientes sin e.firma, con contraseña del SAT
        self._abiertas = {}          # {rfc: ClienteSat}, hasta cerrar la app
        self._thread = self._worker = None
        self._otra_vez = False       # se pidio algo mientras el hilo trabajaba
        self._tanda, self._nuevos, self._desde = set(), 0, ""
        self.setStyleSheet(estilo.ESTILO)
        self._build_ui()

        self._timer = QTimer(self)
        self._timer.setInterval(REVISAR_CADA_MS)
        self._timer.timeout.connect(self._revision_automatica)
        self._reloj = QTimer(self)
        self._reloj.setInterval(1000)
        self._reloj.timeout.connect(self._mostrar_espera)

        datos.bitacora().cerrar_huerfanas()
        self._olvidar_tanda()
        self.recargar_clientes()
        self._refrescar()

    # --- Interfaz ---------------------------------------------------------------
    def _build_ui(self):
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(24, 16, 24, 16)
        raiz.setSpacing(12)
        cabecera, self.home_btn = estilo.encabezado("Descargar del SAT")
        self.home_btn.clicked.connect(self.go_home.emit)
        self.nueva_tab = estilo.boton("Nueva descarga", "seg", True)
        self.solicitudes_tab = estilo.boton("Solicitudes", "seg", True)
        self.nueva_tab.clicked.connect(lambda: self.mostrar(NUEVA))
        self.solicitudes_tab.clicked.connect(lambda: self.mostrar(SOLICITUDES))
        cabecera.addWidget(self.nueva_tab)
        cabecera.addWidget(self.solicitudes_tab)
        self.portal_tab = estilo.boton("Portal del SAT", "seg", True)
        self.portal_tab.clicked.connect(lambda: self.mostrar(PORTAL))
        self.portal_tab.hide()          # solo mientras hay un portal abierto
        cabecera.addWidget(self.portal_tab)
        raiz.addLayout(cabecera)

        self.vistas = QStackedWidget()
        self.vistas.addWidget(self._vista_nueva())
        self.vistas.addWidget(self._vista_solicitudes())
        raiz.addWidget(self.vistas, 1)
        self.mostrar(NUEVA)

    def _vista_nueva(self):
        self.nueva_stack = QStackedWidget()

        vacia = QWidget()
        centro = QVBoxLayout(vacia)
        marco, caja = estilo.tarjeta(margenes=(36, 32, 36, 32), espacio=12)
        marco.setFixedWidth(560)
        caja.addWidget(estilo.label("Primero da de alta a un cliente", "grande"))
        caja.addWidget(estilo.label(
            "Necesitas su e.firma (.cer, .key y contraseña) o, si no la tienes, su "
            "contraseña del SAT.", "nota", True))
        for texto in ("1   Das de alta al cliente una sola vez.",
                      "2   Eliges qué año, mes o días bajar, o todo de golpe.",
                      "3   El SAT prepara los archivos y la app los guarda en tu bóveda."):
            caja.addWidget(estilo.label(texto, "", True))
        self.primer_cliente_btn = estilo.boton("＋  Nuevo cliente", "primario")
        self.primer_cliente_btn.clicked.connect(self.nuevo_cliente.emit)
        caja.addLayout(estilo.fila(self.primer_cliente_btn, None))
        centro.addStretch(1)
        centro.addLayout(estilo.fila(None, marco, None))
        centro.addStretch(2)
        self.nueva_stack.addWidget(vacia)

        pagina = QWidget()
        columna = QVBoxLayout(pagina)
        columna.setContentsMargins(0, 0, 0, 0)
        columna.setSpacing(12)
        self.fin_marco, caja = estilo.tarjeta("aviso", (16, 8, 16, 8))
        self.fin_label = estilo.label("", "fuerte", True)
        entendido = estilo.boton("Entendido")
        entendido.clicked.connect(self.fin_marco.hide)
        linea = estilo.fila(self.fin_label, entendido)
        linea.setStretch(0, 1)
        caja.addLayout(linea)
        self.fin_marco.hide()           # sale cuando el portal termina bien
        columna.addWidget(self.fin_marco)
        marco, caja = estilo.tarjeta(margenes=(24, 18, 24, 18), espacio=10)
        caja.addWidget(estilo.label("¿De quién?", "preg"))
        self.cliente_combo = QComboBox()
        self.cliente_combo.setMinimumWidth(470)
        self.otro_cliente_btn = estilo.boton("＋  Nuevo cliente")
        self.otro_cliente_btn.clicked.connect(self.nuevo_cliente.emit)
        caja.addLayout(estilo.fila(self.cliente_combo, self.otro_cliente_btn, None))
        caja.addSpacing(8)
        caja.addWidget(estilo.label("¿Qué CFDI?", "preg"))
        self.emitidas_chk, self.recibidas_chk = QCheckBox("Emitidas"), QCheckBox("Recibidas")
        caja.addLayout(estilo.fila(
            self.emitidas_chk, 14, self.recibidas_chk,
            estilo.label("(el SAT solo entrega las vigentes)", "nota"), None))
        caja.addSpacing(8)
        caja.addWidget(estilo.label("¿De cuándo?", "preg"))
        self.selector = SelectorPeriodo()
        caja.addWidget(self.selector)
        caja.addStretch(1)
        zona = QScrollArea()
        zona.setWidgetResizable(True)
        zona.setFrameShape(QScrollArea.NoFrame)
        zona.setWidget(marco)
        columna.addWidget(zona, 1)

        pie, caja = estilo.tarjeta(margenes=(20, 12, 20, 12), espacio=2)
        izquierda = QVBoxLayout()
        self.resumen_label = estilo.label("", "preg", True)
        self.detalle_label = estilo.label("", "nota", True)
        izquierda.addWidget(self.resumen_label)
        izquierda.addWidget(self.detalle_label)
        self.abierta_label = estilo.label("", "fuerte")
        self.cerrar_btn = estilo.boton("Cerrarla", "liga")
        self.password_titulo = estilo.label("Contraseña de la e.firma")
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.setFixedWidth(160)
        self.pedir_btn = estilo.boton("Pedir y descargar", "primario")
        linea = estilo.fila(self.abierta_label, self.cerrar_btn, self.password_titulo,
                            self.password_edit, self.pedir_btn)
        completa = estilo.fila(izquierda, 12, linea)
        completa.setStretch(0, 1)
        caja.addLayout(completa)
        columna.addWidget(pie)
        self.nueva_stack.addWidget(pagina)

        for chk in (self.emitidas_chk, self.recibidas_chk):
            chk.setChecked(True)
            chk.toggled.connect(self._al_cambiar_eleccion)
        self.cliente_combo.currentIndexChanged.connect(self.password_edit.clear)
        self.cliente_combo.currentIndexChanged.connect(self._al_cambiar_eleccion)
        self.selector.cambiado.connect(self._actualizar_controles)
        self.password_edit.returnPressed.connect(self.on_pedir_clicked)
        self.pedir_btn.clicked.connect(self.on_pedir_clicked)
        self.cerrar_btn.clicked.connect(lambda: self.cerrar_efirma(self.rfc_elegido()))
        return self.nueva_stack

    def _vista_solicitudes(self):
        vista = QWidget()
        columna = QVBoxLayout(vista)
        columna.setContentsMargins(0, 0, 0, 0)
        columna.setSpacing(12)

        marco, caja = estilo.tarjeta(margenes=(24, 14, 24, 14))
        self.avance_label = estilo.label("", "grande", True)
        self.cuenta_label = estilo.label("", "nota")
        self.revisar_btn = estilo.boton("Revisar ahora")
        linea = estilo.fila(self.avance_label, self.cuenta_label, self.revisar_btn)
        linea.setStretch(0, 1)
        caja.addLayout(linea)
        self.avance_bar = QProgressBar()
        self.avance_bar.setTextVisible(False)
        self.avance_bar.setFixedHeight(10)
        caja.addWidget(self.avance_bar)
        self.plazo_label = estilo.label("", "nota", True)
        caja.addWidget(self.plazo_label)
        columna.addWidget(marco)

        self.pausa_marco, caja = estilo.tarjeta("aviso", (16, 8, 16, 8))
        self.pausa_label = estilo.label("", "", True)
        self.pausa_edit = QLineEdit()
        self.pausa_edit.setEchoMode(QLineEdit.Password)
        self.pausa_edit.setPlaceholderText("Contraseña")
        self.pausa_edit.setFixedWidth(160)
        self.pausa_btn = estilo.boton("Continuar")
        linea = estilo.fila(self.pausa_label, self.pausa_edit, self.pausa_btn)
        linea.setStretch(0, 1)
        caja.addLayout(linea)
        columna.addWidget(self.pausa_marco)

        marco, caja = estilo.tarjeta(espacio=10)
        self.filtro_combo = QComboBox()
        self.filtro_combo.setMinimumWidth(200)
        self.repetir_btn = estilo.boton("Volver a pedir")
        caja.addLayout(estilo.fila(self.filtro_combo, None, self.repetir_btn))
        self.tabla, self.modelo = estilo.tabla(_COLUMNAS, self)
        for i, ancho in enumerate(_ANCHOS):
            self.tabla.setColumnWidth(i, ancho)
        caja.addWidget(self.tabla, 1)
        self.mensajes_btn = estilo.boton("▸  Ver mensajes del SAT", "liga", True)
        caja.addLayout(estilo.fila(self.mensajes_btn, None))
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(500)
        self.log_view.setFixedHeight(96)
        self.log_view.hide()
        caja.addWidget(self.log_view)
        columna.addWidget(marco, 1)

        self.revisar_btn.clicked.connect(self.on_revisar_clicked)
        self.pausa_edit.returnPressed.connect(self.on_continuar_clicked)
        self.pausa_btn.clicked.connect(self.on_continuar_clicked)
        self.filtro_combo.currentIndexChanged.connect(self._llenar_tabla)
        self.tabla.selectionModel().selectionChanged.connect(self._actualizar_controles)
        self.repetir_btn.clicked.connect(self.on_repetir_clicked)
        self.mensajes_btn.toggled.connect(self._ver_mensajes)
        return vista

    def mostrar(self, cual):
        self.vistas.setCurrentIndex(cual)
        self.nueva_tab.setChecked(cual == NUEVA)
        self.solicitudes_tab.setChecked(cual == SOLICITUDES)
        self.portal_tab.setChecked(cual == PORTAL)

    def showEvent(self, event):
        super().showEvent(event)
        self.recargar_clientes()
        self._refrescar()

    @Slot(bool)
    def _ver_mensajes(self, ver):
        self.log_view.setVisible(ver)
        self.mensajes_btn.setText(("▾  Ocultar" if ver else "▸  Ver") + " mensajes del SAT")

    # --- Clientes y e.firmas ------------------------------------------------------
    @property
    def bitacora(self):
        return datos.bitacora()

    def recargar_clientes(self):
        elegido = self.rfc_elegido() or settings.get_last_rfc()
        credenciales = datos.credenciales()
        clientes, self._solo_clave = [], set()
        for c in datos.catalogo().listar():
            if c["cer"] and c["key"]:
                clientes.append(c)
            elif credenciales.tiene(c["rfc"], cred.CIEC):
                clientes.append(c)
                self._solo_clave.add(c["rfc"])
        self.cliente_combo.blockSignals(True)
        self.cliente_combo.clear()
        for c in clientes:
            texto = "  ·  ".join(t for t in (c["rfc"], c["nombre"]) if t)
            if c["rfc"] in self._solo_clave:
                texto += "   (sin e.firma: portal del SAT)"
            self.cliente_combo.addItem(texto, c["rfc"])
        indice = self.cliente_combo.findData(elegido)
        self.cliente_combo.setCurrentIndex(max(indice, 0) if clientes else -1)
        self.cliente_combo.blockSignals(False)
        if self.rfc_elegido() != elegido:
            self.password_edit.clear()
        for rfc in set(self._abiertas) - {c["rfc"] for c in clientes} | (
                set(self._abiertas) & self._solo_clave):
            self.cerrar_efirma(rfc)
        self.nueva_stack.setCurrentIndex(1 if clientes else 0)
        self._al_cambiar_eleccion()

    def seleccionar_cliente(self, rfc):
        indice = self.cliente_combo.findData(rfc)
        if indice >= 0:
            self.cliente_combo.setCurrentIndex(indice)
        self.mostrar(NUEVA)

    def rfc_elegido(self):
        return self.cliente_combo.currentData() or ""

    def abiertas(self):
        return tuple(self._abiertas)

    def usar_efirma(self, firma):
        """Deja abierta una e.firma ya comprobada y retoma lo pendiente."""
        self._abiertas[firma.rfc] = ClienteSat(firma)
        self._timer.start()
        self._reloj.start()
        self._refrescar()
        self._actualizar_controles()
        # Si el hilo esta ocupado, que vuelva a pasar por este cliente al acabar.
        if any(s["rfc"] in self._abiertas for s in self.bitacora.activas()):
            self._iniciar(pedido_por_el_usuario=True)

    def cerrar_efirma(self, rfc):
        self._abiertas.pop(rfc, None)
        if not self._abiertas:
            self._timer.stop()
            self._reloj.stop()
        self._refrescar()
        self._actualizar_controles()

    def _cargar_efirma(self, rfc, contrasena):
        """Lanza ErrorEfirma con un mensaje para el usuario."""
        cliente = datos.catalogo().obtener(rfc)
        if not cliente or not cliente["cer"]:
            raise ef.ErrorEfirma("Ese cliente no tiene e.firma: agrégala en Clientes.")
        if not datos.bitacora().tiene_consentimiento(rfc):
            raise ef.ErrorEfirma(
                "Falta la autorización del titular: abre el cliente en Clientes.")
        if not contrasena and settings.get_recordar_efirma():
            contrasena = datos.credenciales().leer(rfc, cred.EFIRMA) or ""
        firma = ef.cargar(cliente["cer"], cliente["key"], contrasena)
        if firma.rfc != rfc:
            raise ef.ErrorEfirma(f"Ese certificado es de {firma.rfc}, no de {rfc}.")
        return firma

    # --- Pedir y revisar -----------------------------------------------------------
    def _tipos(self):
        return [t for t, chk in zip(vault.TIPOS, (self.emitidas_chk, self.recibidas_chk))
                if chk.isChecked()]

    @Slot()
    def on_pedir_clicked(self):
        rfc, tipos = self.rfc_elegido(), self._tipos()
        pedidos = self.selector.periodos()
        if self._bloqueada or not rfc or not tipos or not pedidos:
            return
        if rfc in self._solo_clave:
            self._abrir_portal(rfc, tipos, pedidos)
            return
        contrasena = self.password_edit.text()
        self.password_edit.clear()
        firma = None
        if rfc not in self._abiertas:
            try:
                firma = self._cargar_efirma(rfc, contrasena)
            except ef.ErrorEfirma as exc:
                estilo.pinta(self.detalle_label, "mal", str(exc))
                return
        settings.set_last_rfc(rfc)
        self._encolar(rfc, tipos, pedidos)
        self.selector.limpiar()
        self.mostrar(SOLICITUDES)
        if firma:
            self.usar_efirma(firma)
        else:
            self._refrescar()
            self._iniciar(pedido_por_el_usuario=True)

    def _abrir_portal(self, rfc, tipos, pedidos):
        if self.portal_activo:
            self.mostrar(PORTAL)
            return
        if not datos.bitacora().tiene_consentimiento(rfc):
            estilo.pinta(self.detalle_label, "mal",
                         "Falta la autorización del titular: abre el cliente en Clientes.")
            return
        settings.set_last_rfc(rfc)
        self.fin_marco.hide()
        self._quitar_portal()              # el anterior y su sesion
        self._portal = crear_portal(rfc, tipos, pedidos, self)
        self._portal.terminado.connect(self._on_portal_terminado)
        self._portal.cerrado.connect(self._quitar_portal)
        self.vistas.addWidget(self._portal)
        self.portal_activo = True
        self.portal_tab.show()
        self.mostrar(PORTAL)
        self.selector.limpiar()
        self._actualizar_controles()
        self.ocupada_cambio.emit(True)

    @Slot(int)
    def _on_portal_terminado(self, nuevos):
        self.portal_activo = False
        self._actualizar_controles()
        self.ocupada_cambio.emit(self.ocupada)
        if nuevos:
            self.boveda_actualizada.emit(nuevos)
        panel = self._portal
        if panel and getattr(panel, "completo", False):   # con fallas se queda a la vista
            estilo.pinta(self.fin_label, "ok", f"✓  {panel.rfc}. {panel.resumen}")
            self._quitar_portal()
            self.fin_marco.show()
            QApplication.alert(self.window())     # parpadea en la barra de tareas

    @Slot()
    def _quitar_portal(self):
        if not self._portal:
            return
        panel, self._portal = self._portal, None
        self.portal_tab.hide()
        self.mostrar(NUEVA)
        self.vistas.removeWidget(panel)
        panel.deleteLater()

    def _encolar(self, rfc, tipos, pedidos):
        if not self.bitacora.activas():
            self._olvidar_tanda()       # lo anterior ya termino: cuenta nueva
        _anotadas, repetidas = self.bitacora.encolar(rfc, tipos, pedidos)
        for nombre in repetidas:
            self._anotar_mensaje(f"{rfc} · {nombre}: ya estaba pedido, sigue en espera.")

    @Slot()
    def on_revisar_clicked(self):
        self._iniciar(pedido_por_el_usuario=True)

    @Slot()
    def on_continuar_clicked(self):
        rfc = self.pausa_marco.property("rfc")
        contrasena = self.pausa_edit.text()
        self.pausa_edit.clear()
        try:
            firma = self._cargar_efirma(rfc, contrasena)
        except ef.ErrorEfirma as exc:
            estilo.pinta(self.pausa_label, "mal", f"{rfc}: {exc}")
            return
        self.usar_efirma(firma)

    @Slot()
    def on_repetir_clicked(self):
        fila = self._fila_elegida()
        if not fila or fila["estado"] not in _REPETIBLES:
            return
        self._encolar(fila["rfc"], [fila["tipo"]], [fila["periodo"]])
        self._refrescar()
        self._iniciar(pedido_por_el_usuario=True)

    @Slot()
    def _revision_automatica(self):
        if any(s["rfc"] in self._abiertas for s in self.bitacora.activas()):
            self._iniciar()

    def _iniciar(self, pedido_por_el_usuario=False):
        if not self._abiertas or self._bloqueada:
            return
        if self.ocupada:
            self._otra_vez = self._otra_vez or pedido_por_el_usuario
            return
        elegido = self.rfc_elegido()
        clientes = sorted(self._abiertas.values(), key=lambda c: c.efirma.rfc != elegido)
        self._poner_ocupada(True)
        self._thread = QThread(self)
        self._worker = DescargaWorker(
            clientes[0], self.bitacora, settings.get_vault_root(),
            os.path.join(paths.BASE_APP_DIR, CARPETA_PAQUETES), otros=clientes[1:])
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

    def _anotar_mensaje(self, texto):
        self.log_view.appendPlainText(f"{datetime.now():%H:%M}  {texto}")

    @Slot(str)
    def _on_log(self, texto):
        self._anotar_mensaje(texto)
        self._refrescar()

    @Slot(str, int, int)
    def _on_avance(self, texto, hechos, total):
        """El paso que se esta haciendo ahora mismo."""
        self._pintar_avance(texto, hechos, total)
        self.cuenta_label.setText("")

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
        self._refrescar()
        if self._otra_vez:
            self._otra_vez = False
            self._iniciar()

    def detener(self):
        """Al cerrar la app: pide parar y espera un momento. Lo pendiente queda
        anotado y se retoma la proxima vez."""
        if self.portal_activo:
            self._portal.close()
        self._timer.stop()
        self._reloj.stop()
        self._otra_vez = False
        if self._thread is None:
            return
        self._worker.cancelar()
        self._thread.quit()
        if not self._thread.wait(5000):   # atorado esperando al SAT
            self._thread.terminate()
            self._thread.wait(1000)

    # --- Estado visible --------------------------------------------------------------
    def set_bloqueada(self, bloqueada):
        """La boveda se esta mudando: no se puede escribir en ella."""
        self._bloqueada = bloqueada
        self._actualizar_controles()

    def _poner_ocupada(self, ocupada):
        self.ocupada = ocupada
        self._actualizar_controles()
        self.ocupada_cambio.emit(ocupada)

    @Slot()
    def _al_cambiar_eleccion(self, *_):
        self.selector.set_hechos(meses_hechos(
            self.bitacora.listar(), self.rfc_elegido(), self._tipos()))
        self._actualizar_controles()

    @Slot()
    def _actualizar_controles(self, *_):
        rfc, tipos = self.rfc_elegido(), self._tipos()
        pedidos = self.selector.periodos()
        abierta = rfc in self._abiertas
        guardada = bool(rfc) and not abierta and settings.get_recordar_efirma() \
            and datos.credenciales().tiene(rfc, cred.EFIRMA)

        n = len(tipos) * len(pedidos)
        if not tipos:
            resumen = "Marca Emitidas, Recibidas o ambas."
        elif not pedidos:
            resumen = "Elige uno o más meses."
        else:
            if self.selector.es_todo:
                cuando = f"todo, {len(pedidos)} años"
            elif len(pedidos) <= 3:
                cuando = ", ".join(periodos.texto(p) for p in pedidos)
            else:
                cuando = f"{len(pedidos)} periodos"
            if rfc in self._solo_clave:     # el portal no lleva solicitudes
                resumen = f"{' y '.join(tipos)}: {cuando}"
            else:
                resumen = f"{n} {'solicitud' if n == 1 else 'solicitudes'}: {cuando}"
        self.resumen_label.setText(resumen)
        boveda = settings.get_vault_root()
        portal = rfc in self._solo_clave
        estilo.pinta(self.detalle_label, None,
                     ("Se abre el portal del SAT: tecleas el captcha. " if portal else "")
                     + f"Se guardan en {os.path.basename(boveda)}\\{rfc or 'RFC'}. "
                     "Lo que ya tienes no se toca.")
        self.pedir_btn.setText("Abrir el portal del SAT" if portal else "Pedir y descargar")

        estilo.pinta(self.abierta_label, "ok", "✓  e.firma abierta")
        for w in (self.abierta_label, self.cerrar_btn):
            w.setVisible(abierta)
        for w in (self.password_titulo, self.password_edit):
            w.setVisible(not abierta and not portal)
        self.password_edit.setPlaceholderText("Guardada" if guardada else "")
        self.pedir_btn.setEnabled(bool(rfc and n) and not self._bloqueada)
        self.revisar_btn.setEnabled(
            bool(self._abiertas) and not self.ocupada and not self._bloqueada)
        fila = self._fila_elegida()
        self.repetir_btn.setEnabled(bool(fila) and fila["estado"] in _REPETIBLES)

    def _fila_elegida(self):
        filas = self.tabla.selectionModel().selectedRows()
        return filas[0].data(Qt.UserRole) if filas else None

    def _refrescar(self):
        solicitudes = self.bitacora.listar()
        existentes = {s["id"] for s in solicitudes}
        self._tanda = (self._tanda & existentes) | {
            s["id"] for s in solicitudes
            if s["estado"] in sol.ACTIVAS or s["creada"] >= self._desde}
        activas = [s for s in solicitudes if s["estado"] in sol.ACTIVAS]
        self.solicitudes_tab.setText(
            f"Solicitudes  ·  {len(activas)}" if activas else "Solicitudes")

        elegido = self.filtro_combo.currentData()
        self.filtro_combo.blockSignals(True)
        self.filtro_combo.clear()
        self.filtro_combo.addItem("Todos los clientes", "")
        for rfc in sorted({s["rfc"] for s in solicitudes}):
            self.filtro_combo.addItem(rfc, rfc)
        self.filtro_combo.setCurrentIndex(max(self.filtro_combo.findData(elegido), 0))
        self.filtro_combo.blockSignals(False)
        self._llenar_tabla()

        pausadas = [s for s in reversed(self._reanudables(activas))
                    if s["rfc"] not in self._abiertas]
        self.pausa_marco.setVisible(bool(pausadas))
        if pausadas:
            rfc = pausadas[0]["rfc"]
            cuantas = sum(s["rfc"] == rfc for s in pausadas)
            if self.pausa_marco.property("rfc") != rfc or not self.pausa_edit.text():
                estilo.pinta(
                    self.pausa_label, None,
                    f"◷  {rfc} tiene {cuantas} "
                    f"{'solicitud' if cuantas == 1 else 'solicitudes'} en pausa. Escribe "
                    "la contraseña de su e.firma para seguir.")
            self.pausa_marco.setProperty("rfc", rfc)

        if activas:
            limite = self._limite(activas)
            self.plazo_label.setText(
                "El SAT tarda de minutos a días. Puedes cerrar la app, pero vuelve antes "
                f"del {limite.day}/{periodos.MESES[limite.month - 1].lower()} a las "
                f"{limite:%H:%M}: lo que el SAT prepara vence a las 72 horas.")
        self.plazo_label.setVisible(bool(activas))
        self._mostrar_espera()

    @staticmethod
    def _reanudables(activas):
        """Las de clientes que siguen dados de alta con su e.firma: las de uno
        que se quito no se pueden retomar, y no se le insiste al usuario."""
        con_efirma = {c["rfc"] for c in datos.catalogo().listar() if c["cer"] and c["key"]}
        return [s for s in activas if s["rfc"] in con_efirma]

    @staticmethod
    def _limite(activas):
        """Lo mas pronto que podria vencer algo de lo pendiente."""
        return min(datetime.fromisoformat(s["creada"]) for s in activas) + VENCEN_PAQUETES

    def resumen_pendientes(self):
        """(cuantas, [rfc], limite) de lo que sigue pendiente, o None."""
        activas = self._reanudables(self.bitacora.activas())
        if not activas:
            return None
        return (len(activas), sorted({s["rfc"] for s in activas}), self._limite(activas))

    @Slot()
    def _llenar_tabla(self, *_):
        rfc = self.filtro_combo.currentData()
        antes = self._fila_elegida()
        self.modelo.removeRows(0, self.modelo.rowCount())
        for s in self.bitacora.listar():
            if rfc and s["rfc"] != rfc:
                continue
            texto, clave = _ESTADOS[s["estado"]]
            detalle = s["mensaje"]
            if s["estado"] in sol.ACTIVAS and s["rfc"] not in self._abiertas:
                texto, clave = "Ⅱ  En pausa", "nada"
                detalle = "Falta abrir su e.firma."
            celdas = [QStandardItem(str(v)) for v in (
                periodos.texto(s["periodo"]), s["tipo"], texto, s["num_cfdi"] or "",
                s["guardados"] or "", detalle, s["rfc"])]
            pedida = f"Pedida {datetime.fromisoformat(s['creada']):%d/%m/%Y %H:%M}"
            for celda in celdas:
                celda.setToolTip(f"{detalle}\n{pedida}" if detalle else pedida)
            celdas[0].setData(s, Qt.UserRole)
            celdas[2].setForeground(QColor(estilo.color(clave)))
            for celda in celdas[3:5]:
                celda.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.modelo.appendRow(celdas)
            if antes and antes["id"] == s["id"]:
                self.tabla.selectRow(self.modelo.rowCount() - 1)
        self._actualizar_controles()

    def _pintar_avance(self, texto, hechos=0, total=1, clave=None):
        estilo.pinta(self.avance_label, clave, texto)
        self.avance_bar.setRange(0, total)   # 0..0 = barra en movimiento
        self.avance_bar.setValue(hechos)

    def _olvidar_tanda(self):
        self._tanda, self._nuevos = set(), 0
        self._desde = datetime.now().isoformat(timespec="seconds")

    @Slot()
    def _mostrar_espera(self):
        """Entre un paso y otro: cuanto va de lo pedido y cuando se vuelve a
        preguntar, o como termino. Mientras el hilo trabaja manda `_on_avance`."""
        if self.ocupada:
            return
        estados = self.bitacora.estados(self._tanda)
        total = len(estados)
        self.cuenta_label.setText("")
        self.avance_bar.setVisible(bool(total))
        if not total:
            self._pintar_avance("Sin pendientes." if self.modelo.rowCount()
                                else "Todavía no has pedido nada.")
            return
        pendientes = sum(e in sol.ACTIVAS for e in estados.values())
        if pendientes:
            esperando = bool(self._abiertas) and self._timer.isActive()
            self._pintar_avance(
                f"{'Esperando al SAT' if esperando else 'En pausa'}: "
                f"{total - pendientes} de {total} solicitudes terminadas",
                total - pendientes, total)
            if esperando:
                m, s = divmod(max(self._timer.remainingTime(), 0) // 1000, 60)
                self.cuenta_label.setText(f"Próxima revisión en {m}:{s:02d}")
            return
        fallidas = sum(e in _CON_FALLA for e in estados.values())
        texto = f"Terminado: {self._nuevos} XML nuevos en la bóveda."
        if fallidas:
            texto += f" {fallidas} de {total} con problemas: revisa la tabla."
        self._pintar_avance(texto, total, total, "mal" if fallidas else "ok")
