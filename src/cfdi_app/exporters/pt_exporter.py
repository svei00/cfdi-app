# --- cfdi_app/exporters/pt_exporter.py ---
"""Escritura de las hojas del Papel de Trabajo (F2.8, ROADMAP §17.4) en el
MISMO libro de Excel que ya arma excel_exporter. Etapa 1: PT-Recibidas
(resumen + detalle). Consume la capa PURA reports/pt_recibidas.py; aqui solo
vive openpyxl (celdas, colores, formulas vivas).

Capacidad NUEVA de esta etapa (ROADMAP §17.4.2/D34): las hojas PT llevan
FORMULAS reales de Excel (SUMIF -> se muestra como SUMAR.SI en Excel en
español), no valores congelados - la columna manual "Conciliado banco"
recalcula sus sumas en vivo cuando el usuario marca.
"""
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from cfdi_app.exporters import pt_exporter_notas
from cfdi_app.reports import pt_emitidas as pte
from cfdi_app.reports import pt_recibidas as pt

# Nombres de hoja (cortos; Excel limita a 31 chars).
HOJA_RESUMEN = "PT-Recibidas"
HOJA_DETALLE = "PT-Recibidas Detalle"
HOJA_FUNDAMENTOS = "Fundamentos"
# F2.11 (D61): PT de EMITIDAS, hojas propias.
HOJA_EMITIDAS_RESUMEN = "PT-Emitidas"
HOJA_EMITIDAS_DETALLE = "PT-Emitidas Detalle"

# Citas legales (ROADMAP §17.2, verificadas CON LEY EN MANO - regla §13.1/§17:
# ningun articulo se cita de memoria). La regla RMF del plazo del REP se
# ubico y verifico en RMF_2026-DOF-28122025.md (regla 2.7.1.32) durante esta
# construccion (2026-07-25).
_FUNDAMENTOS = [
    ("R1", "Pagos cuyo monto exceda de $2,000 deben pagarse con forma "
           "bancarizada para ser deducibles. Se compara el monto total con "
           "IVA incluido.", "LISR art. 27, fr. III (PM); art. 147, fr. IV (PF)"),
    ("R2", "Combustibles: el pago debe ser bancarizado SIEMPRE, sin importar "
           "el monto.", "LISR art. 27, fr. III, párr. 2 (DOF 12-11-2021)"),
    ("R3", "El IVA es acreditable solo cuando fue efectivamente pagado en el "
           "mes.", "LIVA art. 5, fr. III"),
    ("R4", "Se considera efectivamente pagado cuando la obligación se extingue "
           "(incluye anticipos; cheque hasta su cobro).", "LIVA art. 1o.-B"),
    ("R5", "Devoluciones, descuentos y bonificaciones (notas de crédito) se "
           "netean en el mes en que ocurren, con restitución del IVA.",
     "LIVA art. 7"),
    ("R6", "Forma de pago bancarizada según catálogo c_FormaPago: "
           "02, 03, 04, 05, 06, 28, 29 = Sí; 01 y demás = No; 99 = por definir.",
     "Anexo 20, catálogo c_FormaPago"),
    ("R7", "Un CFDI PPD se considera pagado solo con su Complemento de Pago "
           "(REP); el mes lo da la FechaPago del REP. El REP se emite a más "
           "tardar el 5o día natural del mes siguiente al pago.",
     "CFF art. 29-A; pagos de 2026: RMF 2026 regla 2.7.1.32 (DOF "
     "28-12-2025); pagos de 2027: RMF 2027 regla 2.7.1.31 (DOF 29-12-2026)"),
    ("R8", "Combustible se identifica por concepto vía ClaveProdServ de la "
           "familia 1510.", "Catálogo c_ClaveProdServ, familia 1510"),
    ("XAXX", "CFDI expedido al RFC genérico XAXX010101000 (público en general): "
             "NO deducible e IVA NO acreditable.",
     "CFF art. 29-A, fr. IV; LISR art. 27, fr. III; LIVA art. 5, fr. II"),
    ("RET", "Alerta de retención de IVA: persona moral que recibe de una "
            "persona física el uso o goce temporal de bienes (ClaveProdServ "
            "7214170…) debe retener el IVA; la retención esperada es 2/3 del "
            "IVA trasladado (16% → 10.6667%; 8% → 5.3333% de la base). Si el "
            "CFDI no trae IVA retenido se muestra la alerta. Solo aviso: no "
            "cambia estatus ni sumas.",
     "LIVA art. 1o.-A, fr. II, inciso a): \"Sean personas morales que: "
     "Reciban servicios personales independientes, o usen o gocen "
     "temporalmente bienes, prestados u otorgados por personas físicas, "
     "respectivamente.\" RMF 2026 regla 11.9.3, fr. IV: \"Respecto a la tasa "
     "de retención del IVA, los contribuyentes capturarán la tasa que "
     "corresponda una vez aplicado el crédito del 50%...\" (el texto no "
     "menciona la cifra 5.3333%, que aquí se deriva como 2/3 de 8%: "
     "cifra PENDIENTE DE VERIFICAR). Claves de producto/servicio de la "
     "alerta: prefijo 7214170 proporcionado por el dueño (PENDIENTE DE "
     "VERIFICAR); otras categorías sin claves aún."),
    ("Nota", "La forma 06 'Dinero electrónico' se clasifica como bancarizada "
             "por catálogo, aunque LISR 27-III no la nombre textualmente.",
     "Anexo 20, catálogo c_FormaPago"),
]

_DISCLAIMER = (
    "Proyección estimada con base en los CFDI procesados. NO constituye "
    "cálculo de impuestos ni sustituye el criterio profesional. El uso y la "
    "interpretación de este papel de trabajo son responsabilidad del "
    "usuario/contador. La columna 'Conciliado banco' es manual: el CFDI "
    "declara la forma de pago, solo el estado de cuenta bancario la confirma."
)

_NOTAS_ECC = [
    "Mientras algún fundamento F1–F4 esté pendiente, las cifras del monedero "
    "se muestran pero NO se suman al IVA acreditable (columna 'IVA monedero "
    "acreditable' = 0).",
    "El monedero se ancla al mes de EMISIÓN del CFDI (decisión del dueño). La "
    "regla 3.3.1.7 permite deducir y acreditar 'hasta que' se cuente con el "
    "CFDI y el complemento: revise la columna 'Mes de timbrado (ECC)', "
    "resaltada cuando el timbrado cae en otro mes que la emisión.",
    "No se calcula el tope de deducción de automóviles (LISR art. 36) ni el "
    "IEPS del combustible.",
    "'Posible duplicado monedero' es solo una advertencia: la regla 3.3.1.7 "
    "dice que las estaciones no deben emitir CFDI por operaciones con "
    "monedero; una factura de estación por el mismo importe puede duplicar el "
    "gasto.",
]

# Colores de semaforo = los estandar de Excel (Bueno/Malo/Neutral).
_FILL_VERDE = PatternFill("solid", fgColor="C6EFCE")
_FILL_ROJO = PatternFill("solid", fgColor="FFC7CE")
_FILL_AMBAR = PatternFill("solid", fgColor="FFEB9C")
_FONT_VERDE = Font(color="006100")
_FONT_ROJO = Font(color="9C0006")
_FONT_AMBAR = Font(color="9C6500")

_SEMAFORO = {
    pt.NIVEL_VERDE: (_FILL_VERDE, _FONT_VERDE),
    pt.NIVEL_ROJO: (_FILL_ROJO, _FONT_ROJO),
    pt.NIVEL_AMBAR: (_FILL_AMBAR, _FONT_AMBAR),
}

_FILL_HEADER = PatternFill("solid", fgColor="1F4E78")
_FONT_HEADER = Font(color="FFFFFF", bold=True)
_MONEDA = '#,##0.00'
_MARCA_CONCILIADO = "✓"

# Columnas del resumen: (clave en la fila pura, encabezado visible).
_COLS_RESUMEN = [
    ("mes", "Mes"),
    ("pue_bancarizado", "PUE bancarizado"),
    ("pue_efectivo_deducible", "PUE efectivo deducible (≤$2,000)"),
    ("pue_efectivo_no_deducible", "PUE efectivo NO deducible (>$2,000)"),
    ("combustible_no_deducible", "Combustible no deducible"),
    ("ppd_facturado", "PPD facturado"),
    ("ppd_pagado", "PPD pagado (vía REP)"),
    ("ppd_provisionado", "PPD provisionado"),
    ("nc_recibidas", "NC recibidas"),
    ("subtotal_neto", "SubTotal neto"),
    ("iva_neto", "IVA neto"),
    ("total_neto", "Total neto"),
    ("iva_acreditable_estimado", "IVA acreditable estimado"),
    # F2.10 etapa 4 (D58): el monedero va SOLO en columnas nuevas, al final.
    ("combustible_monedero", "Combustible monedero"),
    ("iva_combustible_monedero", "IVA combustible monedero"),
    ("iva_monedero_acreditable", "IVA monedero acreditable"),
]
# F2.11 (D62): columnas NUEVAS, a la derecha de la formula viva (al FINAL).
_COLS_RESUMEN_EXTRA = [
    ("rep_factura_otro_mes", "REP de factura de otro mes"),
    ("retenido_iva", "Retenido IVA"),
    ("retenido_isr", "Retenido ISR"),
]
# Columna de FORMULA VIVA (D34/D58): suma las dos columnas a la vista, nunca
# un numero ya sumado. Se escribe a continuacion de las de _COLS_RESUMEN.
_TITULO_IVA_CON_MONEDERO = "IVA acreditable estimado + monedero"
_CLAVES_MONEDERO_RESUMEN = ("combustible_monedero", "iva_combustible_monedero",
                            "iva_monedero_acreditable")
_NOTA_PENDIENTE = " (pendiente de verificar fundamento)"

# Columnas del detalle: (clave en el registro clasificado, encabezado, moneda?).
_COLS_DETALLE = [
    ("mes_txt", "Mes", False),
    ("uuid", "UUID", False),
    ("fecha_emision", "Fecha", False),
    ("rfc_emisor", "RFC Emisor", False),
    ("nombre_emisor", "Nombre Emisor", False),
    ("metodo", "Método", False),
    ("forma_efectiva", "Forma efectiva", False),
    ("combustible_txt", "¿Combustible?", False),
    ("bancarizada_txt", "¿Bancarizado?", False),
    ("rep_txt", "¿Tiene REP?", False),
    ("subtotal_mxn", "SubTotal MXN", True),
    ("iva_mxn", "IVA MXN", True),
    ("total_mxn", "Total MXN", True),
    ("estatus", "Estatus", False),
    ("conciliado", "Conciliado banco", False),
    # F2.10 etapa 4: monedero, al final para no mover las columnas de arriba.
    ("ecc_cargas", "Cargas ECC", False),
    ("ecc_litros", "Litros ECC", False),
    ("ecc_importe_mxn", "Importe ECC MXN", True),
    ("ecc_iva_mxn", "IVA ECC MXN", True),
    ("ecc_estatus", "Estatus ECC", False),
    ("mes_timbrado_txt", "Mes de timbrado (ECC)", False),
    ("posible_duplicado_monedero", "Posible duplicado monedero", False),
    # F2.11 (D62): retenciones y alerta, al final.
    ("retenido_iva_mxn", "Retenido IVA", True),
    ("retenido_isr_mxn", "Retenido ISR", True),
    ("alerta_retencion_iva", "Alerta retención IVA", False),
    # F2.11 (D63): reexpediciones visibles, al final.
    ("tipo_relacion", "Tipo relación", False),
    ("uuid_original", "UUID original", False),
    ("reexpedicion_txt", "Reexpedición", False),
]
_COL_ESTATUS_ECC = 20  # posicion 1-indexed de "Estatus ECC" en el detalle
_COL_TOTAL_MXN = 13   # posicion 1-indexed de "Total MXN" en el detalle
_COL_IVA_MXN = 12
_COL_CONCILIADO = 15  # posicion 1-indexed de "Conciliado banco"
_COL_ESTATUS = 14     # posicion 1-indexed de "Estatus" en el detalle
_COL_ALERTA_RET = [c for c, _, _ in _COLS_DETALLE].index(
    "alerta_retencion_iva") + 1

# D59 (F2.11): la fila 1 de las hojas PT es SIEMPRE la linea de estatus SAT;
# el encabezado va en la fila 2 y los datos desde la 3.
_FILA_ENCABEZADO = 2
_PRIMERA_FILA_DATOS = 3


def _si_no(valor):
    return "Sí" if valor else "No"


def _escribir_banner_sat(ws, sin_verificar, num_cols):
    """Fila 1: aviso ambar si hay CFDI sin estatus SAT verificado (no se
    pueden excluir los cancelados); si no, una linea simple de verificado."""
    if sin_verificar > 0:
        texto = (f"Estatus SAT sin verificar ({sin_verificar} CFDI): los "
                 "cancelados no se pueden excluir. Pulsa Verificar estatus "
                 "SAT y vuelve a guardar.")
        for col in range(1, num_cols + 1):
            ws.cell(row=1, column=col).fill = _FILL_AMBAR
        celda = ws.cell(row=1, column=1, value=texto)
        celda.font = Font(bold=True, color="9C6500")
    else:
        ws.cell(row=1, column=1, value="Estatus SAT verificado")


def _estilo_encabezado(ws, num_cols):
    for col in range(1, num_cols + 1):
        celda = ws.cell(row=_FILA_ENCABEZADO, column=col)
        celda.fill = _FILL_HEADER
        celda.font = _FONT_HEADER
        celda.alignment = Alignment(horizontal="center", vertical="center",
                                    wrap_text=True)
    ws.freeze_panes = f"A{_PRIMERA_FILA_DATOS}"  # banner + encabezados siempre visibles al hacer scroll


def _autoajustar(ws, num_cols, ancho_max=48):
    for col in range(1, num_cols + 1):
        letra = get_column_letter(col)
        largo = max((len(str(c.value)) for c in ws[letra][1:] if c.value is not None),  # sin el banner de la fila 1
                    default=10)
        ws.column_dimensions[letra].width = min(largo + 2, ancho_max)


def _escribir_fila_total(ws, n_cols):
    """Fila TOTAL con SUM vivo sobre todas las filas de datos escritas hasta
    ahora. `ultima` se captura ANTES de escribir TOTAL: si no, ws.max_row ya
    incluye la fila de totales y el SUM se referencia a si mismo (Fase 1)."""
    ultima = ws.max_row
    total_row = ultima + 1
    ws.cell(row=total_row, column=1, value="TOTAL").font = Font(bold=True)
    for col in range(2, n_cols + 1):
        letra = get_column_letter(col)
        celda = ws.cell(row=total_row, column=col,
                        value=f"=SUM({letra}{_PRIMERA_FILA_DATOS}:{letra}{ultima})")
        celda.number_format = _MONEDA
        celda.font = Font(bold=True)


def _escribir_resumen(ws, resumen, sin_verificar=0):
    n_pure = len(_COLS_RESUMEN)
    n_cols = n_pure + 1 + len(_COLS_RESUMEN_EXTRA)  # + formula viva + nuevas
    claves = [c for c, _ in _COLS_RESUMEN]
    letra_iva = get_column_letter(claves.index("iva_acreditable_estimado") + 1)
    letra_mon = get_column_letter(claves.index("iva_monedero_acreditable") + 1)

    titulos = [titulo for _, titulo in _COLS_RESUMEN]
    claves_extra = [c for c, _ in _COLS_RESUMEN_EXTRA]
    pendiente = not pt.ecc_fundamentado()
    if pendiente:
        # Solo la columna que depende de la verificacion lleva la nota.
        i = claves.index("iva_monedero_acreditable")
        titulos[i] += _NOTA_PENDIENTE
    _escribir_banner_sat(ws, sin_verificar, n_cols)
    ws.append(titulos + [_TITULO_IVA_CON_MONEDERO]
              + [t for _, t in _COLS_RESUMEN_EXTRA])
    _estilo_encabezado(ws, n_cols)
    if pendiente:
        for clave in _CLAVES_MONEDERO_RESUMEN:
            celda = ws.cell(row=_FILA_ENCABEZADO, column=claves.index(clave) + 1)
            celda.fill = PatternFill("solid", fgColor="9C6500")

    for fila in resumen:
        r = ws.max_row + 1
        ws.append([fila[clave] for clave in claves]
                  + [f"={letra_iva}{r}+{letra_mon}{r}"]
                  + [fila[clave] for clave in claves_extra])

    # Formato de moneda a todas las columnas numericas (todas menos "Mes").
    for row in range(_PRIMERA_FILA_DATOS, ws.max_row + 1):
        for col in range(2, n_cols + 1):
            ws.cell(row=row, column=col).number_format = _MONEDA

    # Fila de totales con SUM vivo (cuadre §17.9.1 visible en el propio Excel).
    if resumen:
        _escribir_fila_total(ws, n_cols)

    _autoajustar(ws, n_cols)


def _escribir_detalle(ws, detalle, sin_verificar=0):
    _escribir_banner_sat(ws, sin_verificar, len(_COLS_DETALLE))
    ws.append([titulo for _, titulo, _ in _COLS_DETALLE])
    _estilo_encabezado(ws, len(_COLS_DETALLE))

    for reg in detalle:
        vista = {
            "mes_txt": pt._mes_clave(reg["mes"]),
            "uuid": reg["uuid"],
            "fecha_emision": reg["fecha_emision"],
            "rfc_emisor": reg["rfc_emisor"],
            "nombre_emisor": reg["nombre_emisor"],
            "metodo": reg["metodo"],
            "forma_efectiva": reg["forma_efectiva"],
            "combustible_txt": _si_no(reg["es_combustible"]),
            "bancarizada_txt": _si_no(reg["es_bancarizada"]),
            "rep_txt": _si_no(reg["tiene_rep"]),
            "subtotal_mxn": reg["subtotal_mxn"],
            "iva_mxn": reg["iva_mxn"],
            "total_mxn": reg["total_mxn"],
            "estatus": reg["estatus"],
            "conciliado": "",  # el usuario marca ✓ a mano
            "ecc_cargas": reg["ecc_cargas"],
            "ecc_litros": reg["ecc_litros"],
            "ecc_importe_mxn": reg["ecc_importe_mxn"],
            "ecc_iva_mxn": reg["ecc_iva_mxn"],
            "ecc_estatus": reg["ecc_estatus"],
            "mes_timbrado_txt": (pt._mes_clave(reg["mes_timbrado"])
                                 if reg["ecc_cargas"] else ""),
            "posible_duplicado_monedero": reg["posible_duplicado_monedero"],
            "retenido_iva_mxn": reg["retenido_iva_mxn"],
            "retenido_isr_mxn": reg["retenido_isr_mxn"],
            "alerta_retencion_iva": reg["alerta_retencion_iva"],
            "tipo_relacion": reg["tipo_relacion"],
            "uuid_original": reg["uuid_original"],
            "reexpedicion_txt": _si_no(reg["es_reexpedicion"]),
        }
        ws.append([vista[clave] for clave, _, _ in _COLS_DETALLE])

        fila = ws.max_row
        # Semaforo: colorear la celda de Estatus segun el nivel calculado.
        fill, font = _SEMAFORO[reg["nivel"]]
        celda_estatus = ws.cell(row=fila, column=14)
        celda_estatus.fill = fill
        celda_estatus.font = font
        if reg["ecc_nivel"]:
            fill_e, font_e = _SEMAFORO[reg["ecc_nivel"]]
            celda_ecc = ws.cell(row=fila, column=_COL_ESTATUS_ECC)
            celda_ecc.fill = fill_e
            celda_ecc.font = font_e
        if reg["alerta_retencion_iva"]:  # D62: que el contador lo vea
            ws.cell(row=fila, column=_COL_ALERTA_RET).fill = _FILL_AMBAR
        if reg["ecc_timbrado_otro_mes"]:  # F3: el contador debe verlo
            ws.cell(row=fila, column=_COL_ESTATUS_ECC + 1).fill = _FILL_AMBAR
        # Formato de moneda en las columnas de importe.
        for col, _, es_moneda in [(i + 1, t, m) for i, (_, t, m) in enumerate(_COLS_DETALLE)]:
            if es_moneda:
                ws.cell(row=fila, column=col).number_format = _MONEDA

    if detalle:
        # ultima ANTES de escribir el bloque SUMIF (si no, la validacion de
        # datos cubriria tambien las filas de sumas).
        ultima = ws.max_row
        _bloque_conciliacion(ws, primera=_PRIMERA_FILA_DATOS, ultima=ultima,
                             col_estatus=_COL_ESTATUS)
        _validacion_marca(ws, primera=_PRIMERA_FILA_DATOS, ultima=ultima)

    _autoajustar(ws, len(_COLS_DETALLE))


def _bloque_conciliacion(ws, primera, ultima, col_total=None, col_iva=None,
                         col_marca=None, col_estatus=None):
    """Formulas VIVAS (§17.9.6): al marcar ✓ en 'Conciliado banco', estas
    sumas recalculan solas en Excel. SUMIFS se muestra como SUMAR.SI.CONJUNTO
    en un Excel en español (el xlsx guarda el nombre canonico en ingles).

    F2.11 (D63): las filas con estatus Cancelado / Reexpedición / Sin importe
    se EXCLUYEN de las sumas con criterios "<>" sobre la columna Estatus (los
    importes mostrados no cambian)."""
    n_total = col_total or _COL_TOTAL_MXN
    col_total = get_column_letter(n_total)
    col_iva = get_column_letter(col_iva or _COL_IVA_MXN)
    col_marca = get_column_letter(col_marca or _COL_CONCILIADO)
    col_est = get_column_letter(col_estatus or _COL_ESTATUS)
    rango_total = f"{col_total}{primera}:{col_total}{ultima}"
    rango_iva = f"{col_iva}{primera}:{col_iva}{ultima}"
    rango_marca = f"{col_marca}{primera}:{col_marca}{ultima}"
    rango_est = f"{col_est}{primera}:{col_est}{ultima}"
    # Un par rango,"<>Estatus" por cada estatus que no suma.
    excluir = "".join(f',{rango_est},"<>{e}"' for e in pt.ESTATUS_EXCLUIDOS)
    marca = f'{rango_marca},"{_MARCA_CONCILIADO}"'

    base = ultima + 2
    etiquetas_formulas = [
        ("Total conciliado (✓):",
         f'=SUMIFS({rango_total},{marca}{excluir})'),
        ("Total sin conciliar:",
         f'=SUMIFS({rango_total}{excluir})'
         f'-SUMIFS({rango_total},{marca}{excluir})'),
        ("IVA conciliado (✓):",
         f'=SUMIFS({rango_iva},{marca}{excluir})'),
    ]
    for i, (etiqueta, formula) in enumerate(etiquetas_formulas):
        r = base + i
        ws.cell(row=r, column=n_total - 1, value=etiqueta).font = Font(bold=True)
        celda = ws.cell(row=r, column=n_total, value=formula)
        celda.number_format = _MONEDA
        celda.font = Font(bold=True)


def _validacion_marca(ws, primera, ultima, col_marca=None):
    """Dropdown con ✓ en la columna Conciliado banco: marcar es un clic, no
    escribir un caracter raro a mano."""
    col_marca = get_column_letter(col_marca or _COL_CONCILIADO)
    dv = DataValidation(type="list", formula1=f'"{_MARCA_CONCILIADO}"',
                        allow_blank=True)
    dv.add(f"{col_marca}{primera}:{col_marca}{ultima}")
    ws.add_data_validation(dv)


def _escribir_fundamentos(ws, solo_reglas=None):
    """Hoja de citas legales verificadas + disclaimer (§17.4.5). Cada regla del
    PT tiene aqui su fundamento (ley, articulo, fraccion) - obligacion del
    despacho: citar el fundamento en toda conclusion fiscal."""
    ws.append(["Fundamentos legales del Papel de Trabajo"])
    ws.cell(row=1, column=1).font = Font(bold=True, size=14)

    ws.append([])
    ws.append(["Regla", "Criterio aplicado", "Fundamento"])
    encabezado_fila = ws.max_row
    for col in range(1, 4):
        celda = ws.cell(row=encabezado_fila, column=col)
        celda.fill = _FILL_HEADER
        celda.font = _FONT_HEADER
        celda.alignment = Alignment(horizontal="center", vertical="center")

    for regla, criterio, fundamento in _FUNDAMENTOS:
        if solo_reglas is not None and regla not in solo_reglas:
            continue
        ws.append([regla, criterio, fundamento])
        fila = ws.max_row
        ws.cell(row=fila, column=1).font = Font(bold=True)
        ws.cell(row=fila, column=2).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=fila, column=3).alignment = Alignment(wrap_text=True, vertical="top")

    if solo_reglas is None:  # el bloque del monedero es solo de Recibidas
        # F2.10 etapa 4: combustible con monedero electronico. La cita se muestra
        # tal cual esta verificada; si no, el texto literal de pendiente.
        ws.append([])
        ws.append(["Combustible con monedero electrónico (F2.10 etapa 4)"])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        for fid, criterio, cita in pt.FUNDAMENTOS_ECC:
            ws.append([fid, criterio,
                       cita or "PENDIENTE DE VERIFICAR — no se cita de memoria "
                               "(F2.10 diseño §8.1)"])
            fila = ws.max_row
            ws.cell(row=fila, column=1).font = Font(bold=True)
            for col in (2, 3):
                ws.cell(row=fila, column=col).alignment = Alignment(
                    wrap_text=True, vertical="top")
            if cita is None:
                ws.cell(row=fila, column=3).fill = _FILL_AMBAR
        for nota in _NOTAS_ECC:
            ws.append(["Nota", nota])
            fila = ws.max_row
            ws.cell(row=fila, column=1).font = Font(bold=True)
            ws.cell(row=fila, column=2).alignment = Alignment(wrap_text=True, vertical="top")
            ws.merge_cells(start_row=fila, start_column=2, end_row=fila, end_column=3)

    ws.append([])
    fila_disc = ws.max_row + 1
    ws.cell(row=fila_disc, column=1, value="Aviso:").font = Font(bold=True, color="9C0006")
    celda_disc = ws.cell(row=fila_disc, column=2, value=_DISCLAIMER)
    celda_disc.alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=fila_disc, start_column=2, end_row=fila_disc, end_column=3)

    ws.column_dimensions["A"].width = 8
    ws.column_dimensions["B"].width = 70
    ws.column_dimensions["C"].width = 90


def escribir_hojas_pt_recibidas(workbook, invoice_data_list, pagos_data_list,
                                rfc_sujeto=None):
    """Agrega las hojas PT-Recibidas (resumen + detalle + Fundamentos) a un
    workbook openpyxl YA abierto por excel_exporter. Las notas de credito
    (tipo E) viajan dentro de invoice_data_list; los REP en pagos_data_list. Si
    no hay nada recibido, no crea hojas (no ensucia el libro con hojas vacias)."""
    parsed = list(invoice_data_list or []) + list(pagos_data_list or [])
    if not rfc_sujeto:  # solo llamadores directos (pruebas): inferirlo del lote
        rfc_sujeto = pt.determinar_rfc_sujeto(parsed)

    detalle = pt.construir_detalle(parsed, rfc_sujeto, pagos_data_list or [])
    if not detalle:
        return False  # el lote no tiene facturas recibidas para este sujeto

    resumen = pt.construir_resumen_mensual(parsed, rfc_sujeto, pagos_data_list or [])
    facturas, notas = pt.separar_recibidas(parsed, rfc_sujeto)
    reps = [p for p in (pagos_data_list or []) if pt._es_recibida(p, rfc_sujeto)]
    sin_verificar = pt.estatus_sin_verificar(facturas + notas + reps)
    notas_lista = pt_exporter_notas.filas(parsed, rfc_sujeto)
    hoja_resumen = workbook.create_sheet(HOJA_RESUMEN)
    _escribir_resumen(hoja_resumen, resumen, sin_verificar)
    pt_exporter_notas.escribir_aviso(hoja_resumen, notas_lista)
    hoja_detalle = workbook.create_sheet(HOJA_DETALLE)
    _escribir_detalle(hoja_detalle, detalle, sin_verificar)
    pt_exporter_notas.escribir_lista(hoja_detalle, notas_lista)
    _escribir_fundamentos(workbook.create_sheet(HOJA_FUNDAMENTOS))
    return True


# --- PT-Emitidas (F2.11 Fase 3, D61) ----------------------------------------

_COLS_RESUMEN_EMITIDAS = [
    ("mes", "Mes"),
    ("pue_cobrado", "PUE cobrado"),
    ("ppd_facturado", "PPD facturado"),
    ("ppd_cobrado", "PPD cobrado (REP)"),
    ("nc_emitidas", "NC emitidas"),
    ("ingreso_sin_iva", "Ingreso cobrado sin IVA"),
    ("iva_trasladado_cobrado", "IVA trasladado cobrado"),
    ("total_cobrado", "Total cobrado"),
    ("saldo_insoluto", "Saldo insoluto por cobrar"),
]

# (clave, encabezado, moneda?)
_COLS_DETALLE_EMITIDAS = [
    ("mes_txt", "Mes", False),
    ("uuid", "UUID", False),
    ("fecha", "Fecha", False),
    ("rfc_receptor", "RFC Receptor", False),
    ("nombre_receptor", "Nombre Receptor", False),
    ("metodo", "Método", False),
    ("total_mxn", "Total MXN", True),
    ("cobrado_mxn", "Cobrado MXN", True),
    ("iva_cobrado_mxn", "IVA cobrado MXN", True),
    ("saldo_mxn", "Saldo MXN", True),
    ("estatus", "Estatus", False),
    ("conciliado", "Conciliado banco", False),
    # F2.11 (D63): reexpediciones visibles, al final.
    ("tipo_relacion", "Tipo relación", False),
    ("uuid_original", "UUID original", False),
    ("reexpedicion_txt", "Reexpedición", False),
]
_E_COL_COBRADO = 8
_E_COL_IVA = 9
_E_COL_ESTATUS = 11
_E_COL_CONCILIADO = 12

_REGLAS_FUNDAMENTOS_EMITIDAS = ("R4", "R5", "R6", "R7")


def _escribir_resumen_emitidas(ws, resumen, sin_verificar):
    n_cols = len(_COLS_RESUMEN_EMITIDAS)
    _escribir_banner_sat(ws, sin_verificar, n_cols)
    ws.append([t for _, t in _COLS_RESUMEN_EMITIDAS])
    _estilo_encabezado(ws, n_cols)
    for fila in resumen:
        ws.append([fila[c] for c, _ in _COLS_RESUMEN_EMITIDAS])
    for row in range(_PRIMERA_FILA_DATOS, ws.max_row + 1):
        for col in range(2, n_cols + 1):
            ws.cell(row=row, column=col).number_format = _MONEDA
    if resumen:
        _escribir_fila_total(ws, n_cols)
    _autoajustar(ws, n_cols)


def _escribir_detalle_emitidas(ws, detalle, sin_verificar):
    n_cols = len(_COLS_DETALLE_EMITIDAS)
    _escribir_banner_sat(ws, sin_verificar, n_cols)
    ws.append([t for _, t, _ in _COLS_DETALLE_EMITIDAS])
    _estilo_encabezado(ws, n_cols)
    for reg in detalle:
        vista = dict(reg, mes_txt=pt._mes_clave(reg["mes"]), conciliado="",
                     reexpedicion_txt=_si_no(reg["es_reexpedicion"]))
        ws.append([vista[c] for c, _, _ in _COLS_DETALLE_EMITIDAS])
        fila = ws.max_row
        fill, font = _SEMAFORO[reg["nivel"]]
        celda = ws.cell(row=fila, column=_E_COL_ESTATUS)
        celda.fill = fill
        celda.font = font
        for i, (_, _, es_moneda) in enumerate(_COLS_DETALLE_EMITIDAS, start=1):
            if es_moneda:
                ws.cell(row=fila, column=i).number_format = _MONEDA
    if detalle:
        ultima = ws.max_row  # ANTES del bloque SUMIF
        _bloque_conciliacion(ws, primera=_PRIMERA_FILA_DATOS, ultima=ultima,
                             col_total=_E_COL_COBRADO, col_iva=_E_COL_IVA,
                             col_marca=_E_COL_CONCILIADO,
                             col_estatus=_E_COL_ESTATUS)
        _validacion_marca(ws, primera=_PRIMERA_FILA_DATOS, ultima=ultima,
                          col_marca=_E_COL_CONCILIADO)
    _autoajustar(ws, n_cols)


def escribir_hojas_pt_emitidas(workbook, invoice_data_list, pagos_data_list,
                               rfc_sujeto):
    """Agrega PT-Emitidas (resumen + detalle + Fundamentos) al workbook. Sin
    sujeto o sin nada emitido por el, no crea hojas. Devuelve True si escribio."""
    if not rfc_sujeto:
        return False
    parsed = list(invoice_data_list or []) + list(pagos_data_list or [])
    detalle = pte.construir_detalle(parsed, rfc_sujeto)
    if not detalle:
        return False
    resumen = pte.construir_resumen_mensual(parsed, rfc_sujeto)
    sin_verificar = pt.estatus_sin_verificar(
        pte.registros_a_verificar(parsed, rfc_sujeto))
    _escribir_resumen_emitidas(workbook.create_sheet(HOJA_EMITIDAS_RESUMEN),
                               resumen, sin_verificar)
    _escribir_detalle_emitidas(workbook.create_sheet(HOJA_EMITIDAS_DETALLE),
                               detalle, sin_verificar)
    _escribir_fundamentos(workbook.create_sheet(HOJA_FUNDAMENTOS),
                          solo_reglas=_REGLAS_FUNDAMENTOS_EMITIDAS)
    return True
