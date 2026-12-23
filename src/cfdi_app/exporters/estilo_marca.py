# --- cfdi_app/exporters/estilo_marca.py ---
"""Formato de la casa (Excel Solutions) para las hojas que escribe la app.

Portado de `xlsx_format.py` del skill excel-solutions-xlsx: la app no puede
depender en tiempo de ejecucion de una ruta del skill. Solo presentacion.
"""
import os

from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink

from cfdi_app import paths

BLUE = "3182DF"
GREEN = "21B868"
CREAM = "F1EBDF"
TAN = "D4C19C"
DEEP_RED = "621132"
GRAY_TEXT = "595959"
BAND = "F2F2F2"
INPUT_FILL = "FFF8E7"
INPUT_BLUE = "0000FF"
LINK_GREEN = "008000"
FONT = "Arial"
TOTAL_COLS = 11
LOGO = os.path.join(paths.ASSETS_DIR, "logo_excel_solutions.png")

DINERO = "#,##0.00"
DINERO_ENTERO = "$#,##0"
PORCENTAJE = "0.00%"
FECHA = "dd/mm/yyyy"


def font(size=9, bold=False, color="000000", italic=False, underline=None):
    return Font(name=FONT, size=size, bold=bold, color=color, italic=italic,
                underline=underline)


def relleno(color):
    return PatternFill("solid", fgColor=color)


def celda(ws, ref, valor=None, formato=None, **fuente):
    """Escribe una celda con Arial y, si se pide, formato numerico."""
    c = ws[ref]
    if valor is not None:
        c.value = valor
    c.font = font(**fuente)
    if formato:
        c.number_format = formato
    return c


def entrada(ws, ref, valor=None, formato=None):
    """Celda que captura la persona: fondo crema claro y letra azul."""
    c = celda(ws, ref, valor, formato, color=INPUT_BLUE)
    c.fill = relleno(INPUT_FILL)
    c.border = Border(bottom=Side(style="hair", color=TAN))
    return c


def marca(ws, total_cols=TOTAL_COLS, logo_w=150):
    """Barras azul y verde en filas 1-3 y logo en A4."""
    for col in range(1, total_cols + 1):
        ws.cell(row=1, column=col).fill = relleno(BLUE)
    for col in range(1, round(total_cols * 9 / 11) + 1):
        ws.cell(row=2, column=col).fill = relleno(GREEN)
    for fila in (1, 2, 3):
        ws.row_dimensions[fila].height = 5
    ws.row_dimensions[4].height = 40
    if not os.path.exists(LOGO):
        return
    try:
        from openpyxl.drawing.image import Image as Imagen
        from PIL import Image
        with Image.open(LOGO) as original:
            ancho, alto = original.size
        imagen = Imagen(LOGO)
        imagen.width, imagen.height = logo_w, int(logo_w * alto / ancho)
    except ImportError:  # Pillow no es dependencia declarada: sin logo
        return
    ws.add_image(imagen, "A4")
    ws.row_dimensions[4].height = imagen.height * 0.75 + 4


def titulo(ws, texto, ref="A6"):
    return celda(ws, ref, texto, size=12, bold=True, color=BLUE)


def etiqueta(ws, ref, texto):
    return celda(ws, ref, texto, size=10, bold=True)


def encabezado(ws, fila, textos, col=1, color=GREEN, ajustar=True):
    """Franja de encabezado de un bloque de resultados."""
    for i, texto in enumerate(textos):
        c = ws.cell(row=fila, column=col + i, value=texto)
        c.fill = relleno(color)
        c.font = font(bold=True, color=CREAM)
        c.alignment = Alignment(wrap_text=ajustar, vertical="center")


def bandas(ws, primera, ultima, col1=1, col2=None, ancla="A"):
    """Bandeado que respeta el filtro y bordes solo arriba y abajo."""
    if ultima < primera:
        return
    col2 = col2 or ws.max_column
    rango = (f"{get_column_letter(col1)}{primera}:"
             f"{get_column_letter(col2)}{ultima}")
    crece = (f"OFFSET(${ancla}${primera}, 0, 0, ROW() - "
             f"ROW(${ancla}${primera}) + 1)")
    ws.conditional_formatting.add(rango, FormulaRule(
        formula=[f'AND(${ancla}{primera}<>"", MOD(SUBTOTAL(3, {crece}), 2) = 0)'],
        fill=PatternFill("solid", bgColor=BAND)))
    linea = Side(style="thin", color=TAN)
    for col in range(col1, col2 + 1):
        ws.cell(row=primera, column=col).border = Border(top=linea)
        ws.cell(row=ultima, column=col).border = (
            Border(top=linea, bottom=linea) if primera == ultima
            else Border(bottom=linea))


def nota(ws, fila, texto, col1="A", col2="K", alto=30, color=DEEP_RED,
         formula=False):
    """Nota en cursiva, combinada y con ajuste de texto."""
    c = celda(ws, f"{col1}{fila}", texto, size=9, italic=True, color=color)
    c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(f"{col1}{fila}:{col2}{fila}")
    ws.row_dimensions[fila].height = alto
    return c


def enlace(c, hoja, ref="A1"):
    """Hipervinculo interno (no usa URL con #)."""
    c.hyperlink = Hyperlink(ref=c.coordinate, location=f"'{hoja}'!{ref}",
                            display=str(c.value or hoja))


def anchos(ws, valores):
    for letra, ancho in valores.items():
        ws.column_dimensions[letra].width = ancho
