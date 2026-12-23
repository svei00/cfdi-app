"""Piezas visuales que comparten Clientes y Descargar del SAT."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QHBoxLayout, QLabel, QPushButton,
    QTableView, QVBoxLayout,
)

ESTILO = """
QFrame#tarjeta { background: palette(base); border: 1px solid palette(mid);
                 border-radius: 12px; }
QFrame#aviso { background: palette(alternate-base); border: 1px solid palette(mid);
               border-radius: 8px; }
QFrame#raya { background: palette(mid); border: none; }
QLabel#titulo { font-size: 20px; font-weight: bold; }
QLabel#preg { font-size: 14px; font-weight: 600; }
QLabel#fuerte { font-weight: 600; }
QLabel#grande { font-size: 17px; font-weight: 600; }
QLabel#nota { color: palette(placeholder-text); }
QPushButton { padding: 6px 12px; border-radius: 6px;
              border: 1px solid rgba(128, 128, 128, 0.5); }
QPushButton:hover { background-color: palette(alternate-base); }
QPushButton:disabled { color: rgba(128, 128, 128, 0.75); }
QPushButton#primario { border: none; background-color: palette(highlight);
    color: palette(highlighted-text); font-weight: 600; padding: 9px 20px; }
QPushButton#primario:disabled { background-color: palette(alternate-base);
    border: 1px solid rgba(128, 128, 128, 0.3); color: rgba(128, 128, 128, 0.9); }
QPushButton#liga { border: none; background: transparent; color: palette(link);
    padding: 4px 2px; text-align: left; }
QPushButton#chip { padding: 7px 4px; }
QPushButton#dia { padding: 6px 0; border-radius: 5px; }
QPushButton#medio { padding: 6px 0; border-radius: 5px;
    background-color: rgba(128, 128, 128, 0.22); border: 1px solid palette(highlight); }
QPushButton#chip:checked, QPushButton#dia:checked { background-color: palette(highlight);
    color: palette(highlighted-text); font-weight: 600; border-color: palette(highlight); }
QPushButton#seg { padding: 8px 18px; }
QPushButton#seg:checked { background-color: rgba(128, 128, 128, 0.18);
    border: 2px solid palette(highlight); font-weight: 600; padding: 7px 17px; }
QTableView::item { padding-left: 8px; padding-right: 8px; }
QProgressBar { border: 1px solid rgba(128, 128, 128, 0.5); border-radius: 5px;
    background-color: palette(alternate-base); }
QProgressBar::chunk { background-color: palette(highlight); border-radius: 4px; }
"""

# (tema claro, tema oscuro)
_SEMANTICOS = {"ok": ("#1e7d46", "#6fd39a"), "esp": ("#8a5a00", "#f0c368"),
               "mal": ("#b3261e", "#ff9a92"), "inf": ("#0b5cad", "#8cc4ff"),
               "nada": ("#5f6670", "#a8a8a8")}


def color(clave):
    oscuro = QApplication.palette().color(QPalette.Window).lightness() < 128
    return _SEMANTICOS[clave][oscuro]


def label(texto="", nombre="", envolver=False):
    w = QLabel(texto)
    w.setObjectName(nombre)
    w.setWordWrap(envolver)
    return w


def pinta(etiqueta, clave=None, texto=None):
    """Texto de estado con su color; sin clave vuelve al color normal."""
    if texto is not None:
        etiqueta.setText(texto)
    etiqueta.setStyleSheet(f"color: {color(clave)};" if clave else "")
    return etiqueta


def boton(texto, nombre="", marcable=False):
    w = QPushButton(texto)
    w.setObjectName(nombre)
    w.setCheckable(marcable)
    return w


def tarjeta(nombre="tarjeta", margenes=(20, 16, 20, 16), espacio=8):
    marco = QFrame()
    marco.setObjectName(nombre)
    caja = QVBoxLayout(marco)
    caja.setContentsMargins(*margenes)
    caja.setSpacing(espacio)
    return marco, caja


def raya():
    f = QFrame()
    f.setObjectName("raya")
    f.setFixedHeight(1)
    return f


def fila(*piezas, espacio=8):
    """Fila horizontal: widgets o layouts; None estira y un entero separa."""
    h = QHBoxLayout()
    h.setSpacing(espacio)
    for p in piezas:
        if p is None:
            h.addStretch(1)
        elif isinstance(p, int):
            h.addSpacing(p)
        elif hasattr(p, "addWidget"):
            h.addLayout(p)
        else:
            h.addWidget(p)
    return h


def encabezado(titulo, texto_volver="⌂ Inicio"):
    """(fila, boton_volver): la cabecera comun de las paginas."""
    volver = boton(texto_volver)
    return fila(volver, 6, label(titulo, "titulo"), None), volver


def tabla(columnas, padre):
    """Tabla de solo lectura, con renglones alternados."""
    modelo = QStandardItemModel(0, len(columnas), padre)
    modelo.setHorizontalHeaderLabels(columnas)
    vista = QTableView()
    vista.setModel(modelo)
    vista.setEditTriggers(QAbstractItemView.NoEditTriggers)
    vista.setSelectionBehavior(QAbstractItemView.SelectRows)
    vista.setSelectionMode(QAbstractItemView.SingleSelection)
    vista.setAlternatingRowColors(True)
    vista.setShowGrid(False)
    vista.verticalHeader().hide()
    vista.verticalHeader().setDefaultSectionSize(34)
    cabecera = vista.horizontalHeader()
    cabecera.setStretchLastSection(True)
    cabecera.setHighlightSections(False)
    cabecera.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    return vista, modelo
