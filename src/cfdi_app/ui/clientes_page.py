"""Página "Clientes": los RFC, la vigencia de su e.firma y su última descarga.

Los RFC que ya tienen carpeta en la bóveda aparecen aunque no estén dados de
alta; solo falta agregarles su e.firma.
"""
import os
from datetime import date, datetime

from PySide6.QtCore import QSortFilterProxyModel, Qt, Signal, Slot
from PySide6.QtGui import QColor, QStandardItem
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from cfdi_app import settings, vault
from cfdi_app.avisos import reglas, servicio
from cfdi_app.clientes import credenciales as cred
from cfdi_app.clientes import datos
from cfdi_app.sat_descarga import solicitudes as sol
from cfdi_app.ui import estilo

_COLUMNAS = ("RFC", "Nombre", "e.firma", "Contraseña SAT", "Última descarga")


def _estado_efirma(cliente, hoy, pendiente):
    """(texto, color) de la e.firma de un cliente (None = no dado de alta).
    `pendiente` = esta en etapa de aviso y sin marcar «enterado»."""
    if not cliente or not cliente["cer"]:
        return "Sin e.firma", "nada"
    if not os.path.isfile(cliente["cer"]) or not os.path.isfile(cliente["key"]):
        return "!  No encuentro los archivos", "esp"
    if not cliente["vence"]:
        return "!  No pude leer el certificado", "esp"
    vence = date.fromisoformat(cliente["vence"])
    if vence < hoy:
        return f"✕  Venció el {vence:%d/%m/%Y}", "mal"
    cfg = settings.get_avisos()
    if reglas.etapa_actual(vence, hoy, cfg["meses"], cfg["dias"]):
        faltan = (vence - hoy).days
        if pendiente:
            return f"!  Vence {vence:%d/%m/%Y} ({faltan} días)", "esp"
        return f"✓  Enterado · vence {vence:%d/%m/%Y}", None
    return f"✓  Vence {vence:%d/%m/%Y}", "ok"


def _ultima_descarga(solicitudes, en_boveda, abierta):
    pendientes = sum(s["estado"] in sol.ACTIVAS for s in solicitudes)
    if pendientes:
        nombre = "solicitud" if pendientes == 1 else "solicitudes"
        return ((f"◷  {pendientes} {nombre} esperando", "esp") if abierta
                else (f"Ⅱ  {pendientes} {nombre} en pausa", "nada"))
    hechas = [s["actualizada"] for s in solicitudes
              if s["estado"] in (sol.COMPLETA, sol.VACIA, sol.INCOMPLETA)]
    if hechas:
        return f"{datetime.fromisoformat(max(hechas)):%d/%m/%Y}", None
    return ("Nunca (tiene XML en la bóveda)" if en_boveda else "Nunca"), None


class ClientesPage(QWidget):
    go_home = Signal()
    nuevo = Signal()
    editar = Signal(str)
    descargar = Signal(str)
    avisos = Signal()

    def __init__(self, abiertas=None, parent=None):
        """`abiertas()` -> RFC con la e.firma abierta ahora mismo."""
        super().__init__(parent)
        self._abiertas = abiertas or (lambda: ())
        self._con_efirma = set()
        self._con_clave = set()      # con contraseña del SAT guardada
        self._pendientes = set()
        self.setStyleSheet(estilo.ESTILO)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(24, 16, 24, 16)
        raiz.setSpacing(14)
        cabecera, self.home_btn = estilo.encabezado("Clientes")
        self.home_btn.clicked.connect(self.go_home.emit)
        self.nuevo_btn = estilo.boton("＋  Nuevo cliente")
        self.nuevo_btn.clicked.connect(self.nuevo.emit)
        self.avisos_btn = estilo.boton("Avisos…")
        self.avisos_btn.setToolTip("Cuándo y cómo avisar antes de que venza una e.firma")
        self.avisos_btn.clicked.connect(self.avisos.emit)
        cabecera.addWidget(self.avisos_btn)
        cabecera.addWidget(self.nuevo_btn)
        raiz.addLayout(cabecera)

        marco, caja = estilo.tarjeta(espacio=12)
        self.buscar_edit = QLineEdit()
        self.buscar_edit.setPlaceholderText("Buscar por RFC o nombre")
        self.buscar_edit.setFixedWidth(300)
        self.enterado_btn = estilo.boton("Enterado")
        self.enterado_btn.setToolTip(
            "Silencia el aviso de vencimiento de este cliente hasta el siguiente")
        self.editar_btn = estilo.boton("Editar…")
        self.descargar_btn = estilo.boton("Descargar del SAT  →", "primario")
        caja.addLayout(estilo.fila(
            self.buscar_edit, None, self.enterado_btn, self.editar_btn,
            self.descargar_btn))

        self.tabla, self.modelo = estilo.tabla(_COLUMNAS, self)
        self.filtro = QSortFilterProxyModel(self)
        self.filtro.setSourceModel(self.modelo)
        self.filtro.setFilterKeyColumn(-1)
        self.filtro.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.tabla.setModel(self.filtro)
        caja.addWidget(self.tabla, 1)
        caja.addWidget(estilo.label(
            "Los RFC que ya tienen carpeta en la bóveda aparecen solos. Para descargar "
            "agrégales su e.firma o, si no la tienes, su contraseña del SAT.",
            "nota", True))
        raiz.addWidget(marco, 1)

        self.buscar_edit.textChanged.connect(self.filtro.setFilterFixedString)
        self.enterado_btn.clicked.connect(self._enterado)
        self.editar_btn.clicked.connect(self._editar)
        self.descargar_btn.clicked.connect(self._descargar)
        self.tabla.doubleClicked.connect(self._editar)
        self.tabla.selectionModel().selectionChanged.connect(self._botones)
        self._botones()

    def showEvent(self, event):
        super().showEvent(event)
        self.refrescar()

    def refrescar(self):
        elegido = self.rfc_elegido() or settings.get_last_rfc()
        # Relee los .cer antes de listar: trae la fecha de una e.firma renovada.
        self._pendientes = {p.rfc for p in servicio.pendientes()}
        catalogo = {c["rfc"]: c for c in datos.catalogo().listar()}
        en_boveda = {r.upper() for r in
                     vault.FolderVaultSource(settings.get_vault_root()).rfcs()}
        por_rfc = {}
        for s in datos.bitacora().listar():
            por_rfc.setdefault(s["rfc"], []).append(s)
        con_ciec, abiertas, hoy = datos.credenciales(), set(self._abiertas()), date.today()

        self.modelo.removeRows(0, self.modelo.rowCount())
        self._con_efirma, self._con_clave = set(), set()
        for rfc in sorted(set(catalogo) | en_boveda):
            cliente = catalogo.get(rfc)
            if cliente and cliente["cer"]:
                self._con_efirma.add(rfc)
            if con_ciec.tiene(rfc, cred.CIEC):
                self._con_clave.add(rfc)
            efirma, c_efirma = _estado_efirma(cliente, hoy, rfc in self._pendientes)
            ultima, c_ultima = _ultima_descarga(
                por_rfc.get(rfc, []), rfc in en_boveda, rfc in abiertas)
            celdas = [QStandardItem(v) for v in (
                rfc, (cliente or {}).get("nombre") or "—", efirma,
                "✓" if rfc in self._con_clave else "—", ultima)]
            celdas[3].setTextAlignment(Qt.AlignCenter)
            for celda, clave in ((celdas[2], c_efirma), (celdas[4], c_ultima),
                                 (celdas[3], "ok" if rfc in self._con_clave else None)):
                if clave:
                    celda.setForeground(QColor(estilo.color(clave)))
            self.modelo.appendRow(celdas)
        for columna, ancho in enumerate((140, 260, 250, 120)):
            self.tabla.setColumnWidth(columna, ancho)
        self.seleccionar(elegido)

    def seleccionar(self, rfc):
        for fila in range(self.filtro.rowCount()):
            if self.filtro.index(fila, 0).data() == rfc:
                self.tabla.selectRow(fila)
        self._botones()

    def rfc_elegido(self):
        filas = self.tabla.selectionModel().selectedRows()
        return filas[0].data() if filas else ""

    @Slot()
    def _botones(self, *_):
        hay = bool(self.rfc_elegido())
        self.editar_btn.setEnabled(hay)
        self.descargar_btn.setEnabled(hay)
        self.enterado_btn.setEnabled(self.rfc_elegido() in self._pendientes)

    @Slot()
    def _enterado(self):
        servicio.marcar_enterado(self.rfc_elegido())
        self.refrescar()

    @Slot()
    def _editar(self, *_):
        if self.rfc_elegido():
            self.editar.emit(self.rfc_elegido())

    @Slot()
    def _descargar(self):
        rfc = self.rfc_elegido()
        if rfc in self._con_efirma or rfc in self._con_clave:
            self.descargar.emit(rfc)
        elif rfc:
            self.editar.emit(rfc)   # primero su e.firma o su contraseña
