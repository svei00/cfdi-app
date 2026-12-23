# --- cfdi_app/ui/inicio_page.py ---
"""Carátula de la app (Task B3-R2, D36).

Primera pantalla que ve el usuario: banner + botones grandes que navegan a
cada módulo. No conoce el motor de procesamiento ni el estado de la app -
solo emite `open_vault_module` cuando el usuario pide entrar al Administrador
de Bóveda; MainWindow decide qué hacer con eso (cambiar de página).

El contenido vive dentro de una "tarjeta" de ancho fijo, centrada horizontal
Y verticalmente en la ventana - un QVBoxLayout estirado a todo el ancho de
una ventana de escritorio se ve como un wireframe sin terminar, no como una
app profesional (feedback real del dueño sobre la primera versión).

D40 (anti-plagio): términos genéricos del dominio SAT se usan libremente,
pero NO se clona acomodo/iconografía/textos de MiAdminXML.
"""
import os

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QMovie, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from cfdi_app import paths

BANNER_URL = "https://excelsolutionsv.com"

CARD_MAX_WIDTH = 560

_CARD_STYLESHEET = (
    "QFrame#inicio_card {"
    "  background-color: palette(base);"
    "  border: 1px solid palette(mid);"
    "  border-radius: 12px;"
    "}"
)

_PRIMARY_BTN_STYLESHEET = (
    "QPushButton#module_btn_primary {"
    "  text-align: left; padding: 16px 20px; border-radius: 8px; border: none;"
    "  background-color: palette(highlight); color: palette(highlighted-text);"
    "  font-size: 14px; font-weight: 600;"
    "}"
    "QPushButton#module_btn_primary:hover { background-color: palette(link); }"
    "QPushButton#module_btn_primary:pressed { background-color: palette(dark); }"
)

_SECONDARY_BTN_STYLESHEET = (
    "QPushButton#module_btn_secondary {"
    "  text-align: left; padding: 16px 20px; border-radius: 8px;"
    "  border: 1px solid palette(mid); background-color: transparent;"
    "  color: palette(text); font-size: 13px;"
    "}"
    "QPushButton#module_btn_secondary:hover { background-color: palette(alternate-base); }"
    "QPushButton#module_btn_secondary:disabled { color: palette(placeholder-text); }"
)

_BANNER_PLACEHOLDER_STYLESHEET = (
    "font-size: 13px; font-style: italic; color: palette(link); "
    "padding: 10px 16px; border: 1px solid palette(mid); border-radius: 8px; "
    "background-color: palette(alternate-base);"
)


class InicioPage(QWidget):
    """Carátula: banner clicable + botones de módulo, en una tarjeta centrada."""

    open_vault_module = Signal()
    open_reports_page = Signal()
    open_download_page = Signal()
    open_clients_page = Signal()
    open_requests = Signal()        # «Continuar» del aviso de pendientes

    def __init__(self, parent=None):
        super().__init__(parent)
        self._banner_movie = None  # referencia viva mientras el QMovie corre
        self._build_ui()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self._build_card())
        row.addStretch(1)
        outer.addLayout(row)

        outer.addStretch(2)  # un poco mas de aire abajo que arriba

    def _build_card(self):
        card = QFrame()
        card.setObjectName("inicio_card")
        card.setStyleSheet(_CARD_STYLESHEET)
        card.setMaximumWidth(CARD_MAX_WIDTH)
        card.setMinimumWidth(CARD_MAX_WIDTH)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(14)

        title = QLabel("Procesador de CFDI XML → Excel")
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        title.setAlignment(Qt.AlignHCenter)
        title.setWordWrap(True)
        subtitle = QLabel(
            "Organiza tu bóveda de CFDI, procesa lotes de XML del SAT y "
            "genera reportes en Excel.")
        subtitle.setWordWrap(True)
        subtitle.setAlignment(Qt.AlignHCenter)
        subtitle.setStyleSheet("color: palette(placeholder-text);")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        layout.addSpacing(4)
        layout.addWidget(self._build_banner())
        layout.addSpacing(10)
        layout.addWidget(self._build_aviso())
        layout.addWidget(self._build_aviso_efirma())

        self.vault_module_btn = self._build_module_button(
            "Administrador de Bóveda",
            "Organiza y procesa los CFDI de tu bóveda.",
            enabled=True, primary=True)
        self.vault_module_btn.clicked.connect(self.open_vault_module.emit)
        layout.addWidget(self.vault_module_btn)

        self.clients_module_btn = self._build_module_button(
            "Clientes",
            "Tus RFC, su e.firma y su última descarga.",
            enabled=True, primary=False)
        self.clients_module_btn.clicked.connect(self.open_clients_page.emit)
        layout.addWidget(self.clients_module_btn)

        self.download_module_btn = self._build_module_button(
            "Descargar del SAT",
            "Baja tus CFDI emitidos y recibidos con tu e.firma y los guarda "
            "en la bóveda.",
            enabled=True, primary=False)
        self.download_module_btn.clicked.connect(self.open_download_page.emit)
        layout.addWidget(self.download_module_btn)

        # 2026-07-19: ya no es "proximamente" - la app YA genera Excel y el
        # dueño no tenia forma de llegar a ellos desde la caratula. Activo
        # ahora; abre una pagina propia (ver ReportesPage) con acceso a la
        # carpeta de Excel Y el aviso honesto de que el modulo fiscal (F2.8)
        # sigue pendiente - no se ocultan los reportes que YA existen.
        self.reports_module_btn = self._build_module_button(
            "Reportes",
            "Abre tus reportes de Excel; papeles de trabajo fiscales próximamente.",
            enabled=True, primary=False)
        self.reports_module_btn.clicked.connect(self.open_reports_page.emit)
        layout.addWidget(self.reports_module_btn)

        return card

    def _build_aviso(self):
        """Solo aparece si hay algo pedido al SAT que no ha llegado."""
        self.aviso = QFrame()
        self.aviso.setObjectName("inicio_aviso")
        self.aviso.setStyleSheet(
            "QFrame#inicio_aviso { background-color: palette(alternate-base);"
            " border: 1px solid palette(mid); border-radius: 8px; }")
        caja = QVBoxLayout(self.aviso)
        caja.setContentsMargins(14, 10, 14, 10)
        caja.setSpacing(2)
        fila = QHBoxLayout()
        self.aviso_titulo = QLabel()
        self.aviso_titulo.setStyleSheet("font-weight: 600;")
        continuar = QPushButton("Continuar")
        continuar.clicked.connect(self.open_requests.emit)
        fila.addWidget(self.aviso_titulo, 1)
        fila.addWidget(continuar)
        caja.addLayout(fila)
        self.aviso_detalle = QLabel()
        self.aviso_detalle.setWordWrap(True)
        self.aviso_detalle.setStyleSheet("color: palette(placeholder-text);")
        caja.addWidget(self.aviso_detalle)
        self.aviso.hide()
        return self.aviso

    def set_aviso(self, pendientes):
        """`pendientes` = (cuantas, [rfc], limite) o None."""
        self.aviso.setVisible(bool(pendientes))
        if not pendientes:
            return
        cuantas, rfcs, limite = pendientes
        nombre = "solicitud" if cuantas == 1 else "solicitudes"
        self.aviso_titulo.setText(f"◷  Tienes {cuantas} {nombre} esperando al SAT")
        quienes = ", ".join(rfcs[:3]) + ("…" if len(rfcs) > 3 else "")
        self.aviso_detalle.setText(
            f"{quienes}. Entra antes del {limite:%d/%m} a las {limite:%H:%M} "
            "para no perderlas.")

    def _build_aviso_efirma(self):
        """Solo aparece si alguna e.firma esta por vencer o vencida."""
        self.aviso_efirma = QFrame()
        self.aviso_efirma.setObjectName("inicio_aviso")
        self.aviso_efirma.setStyleSheet(
            "QFrame#inicio_aviso { background-color: palette(alternate-base);"
            " border: 1px solid palette(mid); border-radius: 8px; }")
        caja = QVBoxLayout(self.aviso_efirma)
        caja.setContentsMargins(14, 10, 14, 10)
        caja.setSpacing(2)
        fila = QHBoxLayout()
        self.aviso_efirma_titulo = QLabel()
        self.aviso_efirma_titulo.setStyleSheet("font-weight: 600;")
        ver = QPushButton("Ver")
        ver.clicked.connect(self.open_clients_page.emit)
        fila.addWidget(self.aviso_efirma_titulo, 1)
        fila.addWidget(ver)
        caja.addLayout(fila)
        self.aviso_efirma_detalle = QLabel()
        self.aviso_efirma_detalle.setWordWrap(True)
        self.aviso_efirma_detalle.setStyleSheet("color: palette(placeholder-text);")
        caja.addWidget(self.aviso_efirma_detalle)
        self.aviso_efirma.hide()
        return self.aviso_efirma

    def set_aviso_efirma(self, renglones):
        """`renglones` = un texto por e.firma, de la mas urgente a la menos."""
        self.aviso_efirma.setVisible(bool(renglones))
        if not renglones:
            return
        cuantas = len(renglones)
        self.aviso_efirma_titulo.setText(
            "!  Una e.firma por atender" if cuantas == 1
            else f"!  {cuantas} e.firmas por atender")
        resto = f"\ny {cuantas - 3} más" if cuantas > 3 else ""
        self.aviso_efirma_detalle.setText("\n".join(renglones[:3]) + resto)

    def _build_banner(self):
        banner = QLabel()
        banner.setObjectName("banner")
        banner.setAlignment(Qt.AlignHCenter)
        banner.setCursor(Qt.PointingHandCursor)
        banner.mousePressEvent = lambda _event: QDesktopServices.openUrl(QUrl(BANNER_URL))

        gif_path = os.path.join(paths.ASSETS_DIR, "banner.gif")
        png_path = os.path.join(paths.ASSETS_DIR, "banner.png")
        if os.path.isfile(gif_path):
            movie = QMovie(gif_path)
            banner.setMovie(movie)
            movie.start()
            self._banner_movie = movie
        elif os.path.isfile(png_path):
            pixmap = QPixmap(png_path)
            banner.setPixmap(pixmap.scaledToWidth(
                CARD_MAX_WIDTH - 64, Qt.SmoothTransformation))
        else:
            # Zona lista para el banner real sin bloquear esta fase (D36 §2).
            banner.setText("Excel Solutions — soluciones contables")
            banner.setObjectName("banner_placeholder")
            banner.setStyleSheet(_BANNER_PLACEHOLDER_STYLESHEET)
        return banner

    def _build_module_button(self, title, tooltip, enabled, primary):
        btn = QPushButton(title)
        btn.setObjectName("module_btn_primary" if primary else "module_btn_secondary")
        btn.setStyleSheet(
            _PRIMARY_BTN_STYLESHEET if primary else _SECONDARY_BTN_STYLESHEET)
        btn.setMinimumHeight(52)
        btn.setEnabled(enabled)
        btn.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)
        btn.setToolTip(tooltip if enabled else f"{tooltip} (no disponible todavía)")
        return btn
