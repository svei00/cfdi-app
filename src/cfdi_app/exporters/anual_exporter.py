# --- cfdi_app/exporters/anual_exporter.py ---
"""Las 9 hojas de la declaracion anual, al final del reporte de la app.

Todo importe calculado es FORMULA de Excel (funciones clasicas, sin macros).
`Invoices`, `Nomina` y `Pagos` solo se LEEN; sus columnas se buscan por el
encabezado de la fila 1, nunca por letra fija.

Nombres definidos: `an_*` son resultados y parametros; `anin_*` son celdas y
bloques de captura (los lee anual_entradas para no perderlos al regenerar).
"""
from dataclasses import dataclass, field

from openpyxl.chart import BarChart, Reference, ScatterChart, Series
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.marker import DataPoint
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

from cfdi_app.exporters import anual_exporter_pendientes
from cfdi_app.exporters import estilo_marca as est
from cfdi_app.reports import anual_motor, anual_reglas

VERSION_LIBRO = 1

RESUMEN, PPR, CALCULO = "Anual", "Anual PPR", "Anual Cálculo"
INGRESOS, DEDUCCIONES = "Anual Ingresos", "Anual Deducciones"
CAPTURAS, PARAMETROS = "Anual Capturas", "Anual Parámetros"
FUNDAMENTOS, DATOS = "Anual Fundamentos", "Anual Datos"
HOJAS = (RESUMEN, PPR, CALCULO, INGRESOS, DEDUCCIONES, CAPTURAS, PARAMETROS,
         FUNDAMENTOS, DATOS)
_BOTONES = ("Resumen", "PPR", "Cálculo", "Ingresos", "Deducciones",
            "Capturas", "Parámetros", "Fundamentos", "Datos")

ENC_EVENTOS = ("Pago", "Fecha", "Patrón", "Incluir", "Gravado", "Exento",
               "ISR por tarifa", "Tasa observada", "ISR a usar", "ISR usado",
               "Mismo pago año anterior", "Mes", "Clave", "Grupo pago")
ENC_MANUALES = ("Pago", "Fecha", "Clave SAT", "Gravado", "Exento", "ISR",
                "Grupo exento", "Mes", "Clave")
ENC_LINEAS = ("Pago", "Concepto", "Clave SAT", "Gravado estimado",
              "Exento estimado", "Gravado a usar", "Exento a usar",
              "Gravado usado", "Exento usado", "Grupo exento", "Evento",
              "Llave", "Grupo pago")
ENC_INTERESES = ("Institución", "Saldo promedio diario", "Días",
                 "Interés nominal", "Interés real (constancia)",
                 "Pérdida (constancia)", "ISR retenido", "Real usado",
                 "Pérdida usada", "Origen")
ENC_PERDIDAS = ("Año", "Remanente", "Factor de actualización", "¿Confirmada?",
                "Aplicable")
ENC_DIVIDENDOS = ("Sociedad", "Dividendo", "ISR según constancia", "ISR usado",
                  "Acumulable")
ENC_OTRAS = ("Descripción", "Rubro", "Importe", "Nota")
ENC_DEDUCCIONES = (
    "Fecha", "Emisor", "Concepto", "Uso CFDI", "Forma de pago", "Pagado",
    "Rubro propuesto", "Propuesta", "Por qué", "¿Deducible?",
    "Cambiar rubro", "Importe a considerar", "Nota", "Rubro", "Se deduce",
    "Estado SAT", "CURP alumno", "Fila", "UUID", "Clave")

# Filas en blanco para capturar.
FILAS_MANUALES, FILAS_INTERESES, FILAS_PERDIDAS = 6, 6, 5
FILAS_DIVIDENDOS, FILAS_OTRAS = 4, 8

_VERDE_CF, _ROJO_CF, _AMBAR_CF = "C6EFCE", "FFC7CE", "FFEB9C"


@dataclass
class PaqueteAnual:
    datos: object               # anual_datos.DatosAnual
    entradas: object            # anual_entradas.Entradas
    referencia: dict = field(default_factory=dict)  # año anterior


def escribir_hojas_anual(workbook, paquete):
    _Escritor(workbook, paquete).escribir()


def _pesos(expresion):
    return f'TEXT({expresion},"$#,##0")'


def _peso_cff(ref):
    """Redondeo CFF 20 en formula (1-50 centavos baja, 51-99 sube)."""
    return (f"IF(MOD(ROUND({ref},2),1)<=0.5,INT(ROUND({ref},2)),"
            f"INT(ROUND({ref},2))+1)")


class _Escritor:
    def __init__(self, workbook, paquete):
        self.wb = workbook
        self.datos = paquete.datos
        self.entradas = paquete.entradas
        self.referencia = paquete.referencia or {}
        self.par = paquete.datos.parametros
        self.fila_regla = {}        # clave de regla -> fila en Fundamentos
        self.usos = {}              # clave de regla -> (hoja, celda)
        self.hojas = {}

    # --- utilidades ---------------------------------------------------------
    def nombrar(self, nombre, ws, col, fila, col2=None, fila2=None):
        ref = f"'{ws.title}'!${col}${fila}"
        if col2:
            ref += f":${col2}${fila2}"
        self.wb.defined_names[nombre] = DefinedName(nombre, attr_text=ref)

    def columnas(self, hoja):
        """{encabezado: letra} de una hoja existente del reporte."""
        if hoja not in self.wb.sheetnames:
            return {}
        ws = self.wb[hoja]
        return {str(c.value): get_column_letter(c.column)
                for c in ws[1] if c.value is not None}

    def valor(self, clave, defecto=None):
        v = self.entradas.escalares.get(clave)
        return defecto if v in (None, "") else v

    def fundamento(self, ws, ref, clave):
        """Cita corta con vinculo a su renglon en Anual Fundamentos."""
        marca = "" if anual_reglas.estatus(clave) == anual_reglas.VERIFICADO else " ◆"
        c = est.celda(ws, ref, anual_reglas.cita(clave) + marca,
                      color=est.BLUE, underline="single")
        fila = self.fila_regla.get(clave)
        if fila:
            est.enlace(c, FUNDAMENTOS, f"A{fila}")
        self.usos.setdefault(clave, (ws.title, ref))

    def lista(self, ws, formula, rangos):
        if not rangos:
            return
        dv = DataValidation(type="list", formula1=formula, allow_blank=True)
        ws.add_data_validation(dv)
        for rango in rangos:
            dv.add(rango)

    def decimal_no_negativo(self, ws, ref):
        dv = DataValidation(type="decimal", operator="greaterThanOrEqual",
                            formula1="0", allow_blank=True)
        dv.error, dv.showErrorMessage = "Escribe un importe de 0 o más.", True
        ws.add_data_validation(dv)
        dv.add(ref)

    def preparar_hoja(self, ws, texto_titulo):
        ws.sheet_view.showGridLines = False
        est.marca(ws)
        est.titulo(ws, texto_titulo)
        for i, (hoja, boton) in enumerate(zip(HOJAS, _BOTONES)):
            c = ws.cell(row=7, column=i + 1, value=boton)
            c.fill = est.relleno(est.GREEN if hoja == ws.title else est.BLUE)
            c.font = est.font(8, True, est.CREAM)
            c.alignment = Alignment(horizontal="center", vertical="center")
            est.enlace(c, hoja)

    def pie_rombo(self, ws, fila):
        est.nota(ws, fila, "◆ = lectura razonada o dato sin verificar; ver "
                 "Anual Fundamentos.", alto=14, color=est.GRAY_TEXT)

    # --- orquestacion -------------------------------------------------------
    def escribir(self):
        for nombre in HOJAS:
            self.hojas[nombre] = self.wb.create_sheet(nombre)
        self.fundamentos()
        self.parametros()
        self.datos_base()
        self.ingresos()
        self.capturas()
        self.deducciones()
        self.calculo()
        self.ppr()
        self.resumen()
        self.usos_en_fundamentos()
        self.terminar()

    def terminar(self):
        self.wb.active = self.wb.sheetnames.index(RESUMEN)
        for ws in self.wb.worksheets:
            ws.sheet_view.tabSelected = ws.title == RESUMEN
        for nombre in HOJAS:
            ws = self.hojas[nombre]
            ws.page_setup.orientation = (
                "portrait" if nombre == RESUMEN else "landscape")
            ws.page_setup.fitToWidth = 1
            ws.page_setup.fitToHeight = 1 if nombre == RESUMEN else 0
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.page_margins.left = ws.page_margins.right = 0.4
        self.wb.calculation.fullCalcOnLoad = True

    # ======================================================================
    # Anual Fundamentos
    # ======================================================================
    def fundamentos(self):
        ws = self.hojas[FUNDAMENTOS]
        self.preparar_hoja(ws, "Fundamento legal de cada regla, tope y cifra")
        est.anchos(ws, {"A": 26, "B": 46, "C": 13, "D": 14, "E": 11, "F": 14,
                        "G": 60, "H": 30, "I": 13, "J": 10, "K": 16, "L": 44,
                        "M": 14})
        cabecera = ("Tema", "Regla", "Valor", "Ordenamiento", "Artículo",
                    "Fracción", "Texto de la ley", "Dónde comprobarlo",
                    "Última reforma", "Fuente", "Estatus",
                    "Por qué / alternativa", "Dónde se usa")
        est.encabezado(ws, 9, cabecera)
        fila = 10
        for regla in anual_reglas.reglas_del(self.datos.ejercicio):
            hallazgo = self.par.reglas.get(regla.clave, {})
            estatus = hallazgo.get("estatus") or regla.estatus
            donde = (f"{hallazgo['archivo']}, línea {hallazgo['linea']}"
                     if hallazgo.get("linea") else "")
            self._fila_fundamento(
                ws, fila, regla.tema, regla.llano, regla.norma, regla.articulo,
                regla.fraccion, hallazgo.get("texto", ""), donde,
                hallazgo.get("reforma", ""), regla.enlace, estatus, regla.nota)
            self.fila_regla[regla.clave] = fila
            fila += 1
        for manual in anual_reglas.MANUALES:
            if manual.ejercicios and self.datos.ejercicio not in manual.ejercicios:
                continue
            self._fila_fundamento(
                ws, fila, manual.tema, manual.llano, manual.norma,
                manual.articulo, "", "", "Captura manual", "", manual.url,
                manual.estatus, manual.nota)
            self.fila_regla[manual.clave] = fila
            fila += 1
        est.bandas(ws, 10, fila - 1, 1, 13)
        self._estatus_cf(ws, f"K10:K{fila - 1}", "K10")

        fila += 2
        est.etiqueta(ws, f"A{fila}", "Textos consultados")
        fila += 1
        est.encabezado(ws, fila, ("Archivo", "Última reforma", "Descargado",
                                  "SHA-256 (corto)"))
        for archivo, reforma, descargado, huella in self.par.textos:
            fila += 1
            for col, v in zip("ABCD", (archivo, reforma, descargado, huella)):
                est.celda(ws, f"{col}{fila}", v)
        fila += 2
        est.etiqueta(ws, f"A{fila}", "Decretos posteriores por revisar "
                     f"(después del {anual_reglas.REVISADO_HASTA})")
        for texto in self.par.decretos or ("Ninguno en la última lectura.",):
            fila += 1
            est.celda(ws, f"A{fila}", texto)
        fila += 2
        est.etiqueta(ws, f"A{fila}", "Origen de las cifras: " + self.par.origen)
        ws.freeze_panes = "B10"

    def _fila_fundamento(self, ws, fila, tema, llano, norma, articulo,
                         fraccion, texto, donde, reforma, url, estatus, nota):
        valores = (tema, llano, None, norma, articulo, fraccion, texto, donde,
                   reforma, "abrir" if url else "", estatus, nota)
        for i, v in enumerate(valores):
            c = ws.cell(row=fila, column=i + 1, value=v)
            c.font = est.font()
            c.alignment = Alignment(wrap_text=True, vertical="top")
        if url:
            c = ws.cell(row=fila, column=10)
            c.hyperlink = url
            c.font = est.font(color=est.BLUE, underline="single")

    def _estatus_cf(self, ws, rango, primera):
        for texto, color in ((anual_reglas.VERIFICADO, _VERDE_CF),
                             (anual_reglas.RAZONADA, _AMBAR_CF),
                             (anual_reglas.SIN_VERIFICAR, _ROJO_CF),
                             ("El texto cambió: revisar", _ROJO_CF)):
            ws.conditional_formatting.add(rango, FormulaRule(
                formula=[f'{primera}="{texto}"'], fill=est.PatternFill(
                    "solid", bgColor=color)))

    def usos_en_fundamentos(self):
        ws = self.hojas[FUNDAMENTOS]
        for clave, (hoja, ref) in self.usos.items():
            fila = self.fila_regla.get(clave)
            if not fila:
                continue
            c = est.celda(ws, f"M{fila}", hoja.replace("Anual ", ""),
                          color=est.BLUE, underline="single")
            est.enlace(c, hoja, ref)
        # Valor de la regla: vinculo al parametro que la usa.
        tasas = {f"an_{k}" for k, v in self.par.topes.items()
                 if v.unidad == "tasa"} | {"an_FactorINPC"}
        for nombre, clave in self.valores_de_regla:
            fila = self.fila_regla.get(clave)
            if fila and ws[f"C{fila}"].value is None:
                est.celda(ws, f"C{fila}", f"={nombre}",
                          est.PORCENTAJE if nombre in tasas else "General",
                          color=est.LINK_GREEN)
        for fila in self.fila_regla.values():
            for col in "CM":
                ws[f"{col}{fila}"].alignment = Alignment(vertical="top")

    # ======================================================================
    # Anual Parámetros
    # ======================================================================
    def parametros(self):
        ws = self.hojas[PARAMETROS]
        par = self.par
        self.preparar_hoja(ws, f"Cifras del ejercicio {self.datos.ejercicio}")
        est.anchos(ws, {"A": 46, "B": 16, "C": 22, "D": 34, "E": 16, "F": 10,
                        "G": 24, "H": 16, "I": 16, "J": 4, "K": 4})
        self.valores_de_regla = []
        est.encabezado(ws, 9, ("Parámetro", "Valor", "Unidad", "Fundamento",
                               "Publicado / reforma", "Fuente", "Origen",
                               "Estatus", "Valor escrito"))
        fila = 9

        def renglon(nombre, texto, valor, unidad, clave=None, publicado="",
                    url="", origen="", estatus="", formato="#,##0.00##"):
            nonlocal fila
            fila += 1
            est.celda(ws, f"A{fila}", texto)
            est.celda(ws, f"B{fila}", valor, formato)
            est.celda(ws, f"C{fila}", unidad)
            if clave:
                self.fundamento(ws, f"D{fila}", clave)
                self.valores_de_regla.append((nombre, clave))
            est.celda(ws, f"E{fila}", publicado)
            if url:
                c = est.celda(ws, f"F{fila}", "abrir", color=est.BLUE,
                              underline="single")
                c.hyperlink = url
            est.celda(ws, f"G{fila}", origen,
                      color="9C5700" if origen == "captura manual" else "000000")
            est.celda(ws, f"H{fila}", estatus)
            if not str(valor).startswith("="):
                est.celda(ws, f"I{fila}", valor, formato, color=est.GRAY_TEXT)
            self.nombrar(nombre, ws, "B", fila)

        renglon("an_Ejercicio", "Ejercicio", self.datos.ejercicio, "año",
                formato="0")
        renglon("an_UMAd", "UMA diaria vigente desde febrero", par.uma_diaria,
                "pesos", "J_UMA_ANUAL", par.uma.get("publicado", ""),
                par.uma.get("url", ""), par.origenes.get("uma", ""))
        renglon("an_UMAa", "UMA anual", par.uma_anual, "pesos", "J_UMA_ANUAL",
                par.uma.get("publicado", ""), par.uma.get("url", ""),
                par.origenes.get("uma", ""))
        nombres = {
            "pAgui": "Aguinaldo exento", "pPTU": "PTU exenta",
            "pPV": "Prima vacacional exenta",
            "pPD": "Prima dominical exenta por domingo",
            "pSep": "Separación exenta por año de servicio",
            "pFA": "Fondo y caja de ahorro", "p7": "Límite de previsión social",
            "pPSPiso": "Previsión social exenta si se limita",
            "pGlobPct": "Tope global: % del ingreso total",
            "pGlobUMA": "Tope global: UMA anuales",
            "pPPRpct": "PPR: % de ingresos acumulables",
            "pPPRuma": "PPR: máximo en UMA anuales",
            "pFun": "Funerales", "pDonPct": "Donativos: % del año anterior",
            "p185": "Art. 185: depósito máximo",
            "pDivF": "Factor de acumulación de dividendos",
            "pDivT": "ISR acreditable de dividendos",
            "pLentes": "Lentes graduados por persona",
            "pPerdAnios": "Años para usar una pérdida",
            "pDeclara": "Sueldos que obligan a declarar",
            "pInforma": "Ingresos totales para informar exentos",
            "TasaRetInt": "Retención anual sobre capital (intereses)",
        }
        for clave, texto in nombres.items():
            v = par.topes.get(clave)
            if v is None:
                continue
            formato = est.PORCENTAJE if v.unidad == "tasa" else "#,##0.00##"
            renglon(f"an_{clave}", texto, v.valor, v.unidad, v.regla,
                    v.publicado, v.url, v.origen, v.estatus, formato)
        inpc = par.inpc or {}
        renglon("an_INPCini", f"INPC {inpc.get('periodo_inicio', '')}",
                inpc.get("inicio", 1), "índice", url=inpc.get("url", ""),
                origen=par.origenes.get("inpc", ""), formato="0.000")
        renglon("an_INPCfin", f"INPC {inpc.get('periodo_fin', '')} (último)",
                inpc.get("fin", 1), "índice", publicado=inpc.get("publicado", ""),
                url=inpc.get("url", ""), origen=par.origenes.get("inpc", ""),
                formato="0.000")
        renglon("an_FactorINPC", "Inflación del periodo (ajuste de intereses)",
                "=an_INPCfin/an_INPCini-1", "tasa", "INTERES_REAL",
                formato=est.PORCENTAJE)
        est.bandas(ws, 10, fila, 1, 9)
        for col in ("B",):
            ws.conditional_formatting.add(f"{col}10:{col}{fila}", FormulaRule(
                formula=['AND($I10<>"",$B10<>$I10)'],
                fill=est.PatternFill("solid", bgColor=_AMBAR_CF)))

        fila += 2
        est.etiqueta(ws, f"A{fila}", "Supuestos de la proyección (no son ley)")
        for nombre, clave, texto, defecto, formato in (
                ("an_NComp", "an_NComp",
                 "Pagos que se promedian para estimar lo que falta", 3, "0"),
                ("an_FactorPend", "an_FactorPend",
                 "Porcentaje del promedio que se proyecta", 1.0,
                 est.PORCENTAJE)):
            fila += 1
            est.celda(ws, f"A{fila}", texto)
            est.entrada(ws, f"B{fila}", self.valor(clave, defecto), formato)
            self.nombrar(nombre, ws, "B", fila)
            self.nombrar("anin_" + clave[3:], ws, "B", fila)

        fila = self._tarifa(ws, fila + 2, "Tarifa anual", par.tarifas["anual"],
                            ("an_LI", "an_LS", "an_CF", "an_PCT"))
        periodos = {e.periodicidad for e in self.datos.eventos} | {"mensual"}
        for periodo in sorted(periodos):
            tramos = par.tarifas.get(periodo) or par.tarifas["mensual"]
            fila = self._tarifa(
                ws, fila + 2, f"Tarifa de retención {periodo}", tramos,
                tuple(f"an_T_{periodo}_{x}" for x in ("LI", "LS", "CF", "PCT")))

        fila += 2
        est.etiqueta(ws, f"A{fila}", "Colegiaturas: tope anual por alumno")
        fila += 1
        est.encabezado(ws, fila, ("Nivel", "Tope", "Fundamento"))
        primero = fila + 1
        for nivel in par.niveles:
            fila += 1
            est.celda(ws, f"A{fila}", nivel.clave)
            est.celda(ws, f"B{fila}", nivel.tope, est.DINERO)
            self.fundamento(ws, f"C{fila}", "COL_" + nivel.clave.upper())
        est.bandas(ws, primero, fila, 1, 3)
        self.nombrar("an_NivClave", ws, "A", primero, "A", fila)
        self.nombrar("an_NivTope", ws, "B", primero, "B", fila)

        fila += 2
        est.etiqueta(ws, f"A{fila}", "Rubros de deducción")
        fila += 1
        est.encabezado(ws, fila, ("Rubro", "Código", "¿Tope global?"))
        primero = fila + 1
        for codigo, texto, en_tope, _regla in anual_motor.RUBROS:
            fila += 1
            est.celda(ws, f"A{fila}", texto)
            est.celda(ws, f"B{fila}", codigo)
            est.celda(ws, f"C{fila}", "Sí" if en_tope else "No")
        est.bandas(ws, primero, fila, 1, 3)
        self.nombrar("an_RubCod", ws, "B", primero, "B", fila)

        fila += 2
        est.etiqueta(ws, f"A{fila}", "Clave de percepción y grupo de exención")
        fila += 1
        est.encabezado(ws, fila, ("Grupo", "Clave SAT", "Grupo (código)"))
        primero = fila + 1
        for clave, grupo in sorted(par.grupos_percepcion.items()):
            fila += 1
            est.celda(ws, f"A{fila}", anual_reglas.NOMBRES_GRUPO[grupo])
            est.celda(ws, f"B{fila}", clave).number_format = "@"
            est.celda(ws, f"C{fila}", grupo)
        est.bandas(ws, primero, fila, 1, 3)
        self.nombrar("an_GrupoClave", ws, "B", primero, "B", fila)
        self.nombrar("an_GrupoCod", ws, "C", primero, "C", fila)

        fila += 2
        est.etiqueta(ws, f"A{fila}", "Referencia (no se usa en el cálculo)")
        if par.salario_minimo:
            fila += 1
            est.celda(ws, f"A{fila}", "Salario mínimo general diario. No se usa "
                      "en los topes: donde la ley dice salario mínimo se lee "
                      "UMA (CPEUM, transitorio tercero, decreto 27-01-2016)")
            ws[f"A{fila}"].alignment = Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[fila].height = 36
            est.celda(ws, f"B{fila}", par.salario_minimo["diario"], est.DINERO)
        if par.subsidio:
            fila += 1
            fila = anual_exporter_pendientes.bloque_subsidio(self, ws, fila)
        if par.recargos:
            fila += 1
            est.celda(ws, f"A{fila}", "Recargo mensual por mora "
                      f"({par.recargos['fundamento']})")
            est.celda(ws, f"B{fila}", par.recargos["valor"], est.PORCENTAJE)

    def _tarifa(self, ws, fila, texto, tramos, nombres):
        est.etiqueta(ws, f"A{fila}", texto)
        fila += 1
        est.encabezado(ws, fila, ("Límite inferior", "Límite superior",
                                  "Cuota fija", "% sobre excedente"))
        primero = fila + 1
        for t in tramos:
            fila += 1
            for col, v, formato in (("A", t.li, est.DINERO), ("B", t.ls, est.DINERO),
                                    ("C", t.cf, est.DINERO),
                                    ("D", t.pct, est.PORCENTAJE)):
                est.celda(ws, f"{col}{fila}", v, formato)
        est.bandas(ws, primero, fila, 1, 4)
        for col, nombre in zip("ABCD", nombres):
            self.nombrar(nombre, ws, col, primero, col, fila)
        return fila

    # ======================================================================
    # Anual Datos (tablas de origen)
    # ======================================================================
    def datos_base(self):
        ws = self.hojas[DATOS]
        self.preparar_hoja(ws, "Datos de origen de la declaración anual")
        nomina = self.columnas("Nomina")
        recibos = self.datos.recibos
        enc_rec = ("UUID", "Fila", "Fecha pago", "Mes", "Patrón", "Tipo",
                   "Fin de periodo", "Gravado", "Exento", "ISR", "Estado SAT",
                   "Exclusión", "Cuenta", "Grupo pago", "Orden", "RFC patrón")
        enc_nom = ("UUID", "Tipo", "Clave", "Concepto", "Llave", "Gravado",
                   "Exento", "Importe", "Mes", "Patrón", "Cuenta", "Grupo pago",
                   "Orden", "Grupo exento")
        est.anchos(ws, {get_column_letter(i): 14 for i in range(1, 32)})
        for col in ("A", "R"):
            ws.column_dimensions[col].width = 38
        for col in ("E", "U", "V"):
            ws.column_dimensions[col].width = 30
        ws.column_dimensions["Q"].width = 3

        # Identidad del libro: la lee la cosecha de capturas.
        for ref, v, nombre in (("A8", "RFC", None), ("B8", self.datos.rfc, "an_RFC"),
                               ("C8", "Versión", None),
                               ("D8", VERSION_LIBRO, "an_version")):
            est.celda(ws, ref, v, color=est.GRAY_TEXT)
            if nombre:
                self.nombrar(nombre, ws, ref[0], 8)

        def origen(columna, fila, defecto):
            letra = nomina.get(columna)
            if not letra:
                return defecto
            return f"INDEX(Nomina!${letra}:${letra},B{fila})"

        for i, r in enumerate(recibos or [None]):
            f = 10 + i
            if r is None:
                valores = ("", "", None, "", "", "", None, 0, 0, 0, "", "", "No",
                           "", "", "")
            else:
                uuid_col = nomina.get("UUID", "A")
                patron = origen("Nombre Emisor", f, None)
                estado = origen("Estado SAT", f, None)
                valores = (
                    r.uuid,
                    f"=MATCH(A{f},Nomina!${uuid_col}:${uuid_col},0)",
                    r.fecha_pago, f"=MONTH(C{f})",
                    f"={patron}" if patron else r.patron,
                    r.tipo, r.fin,
                    "=" + origen("TotalGravado", f, repr(r.gravado)),
                    "=" + origen("TotalExcento", f, repr(r.exento)),
                    "=" + origen("ImpuestosRetenidos", f, repr(r.isr)),
                    f'={estado}&""' if estado else r.estado_sat,
                    r.exclusion,
                    f'=IF(OR(K{f}="Cancelado",L{f}<>""),"No","Sí")',
                    r.grupo_pago,
                    f'=IF(M{f}="Sí",COUNTIFS(tblAnRec[Grupo pago],N{f},'
                    f'tblAnRec[Cuenta],"Sí",tblAnRec[Fecha pago],">"&C{f})+1,"")',
                    r.rfc_patron)
            formatos = (None, "0", est.FECHA, "0", None, None, est.FECHA,
                        est.DINERO, est.DINERO, est.DINERO, None, None, None,
                        None, "0", None)
            for j, (v, formato) in enumerate(zip(valores, formatos)):
                c = ws.cell(row=f, column=1 + j, value=v)
                c.font = est.font()
                if formato:
                    c.number_format = formato
        self._tabla(ws, "tblAnRec", 9, 1, enc_rec, max(1, len(recibos)))

        uuids = {r.uuid for r in recibos}
        lineas = [x for x in self.datos.lineas if x.uuid in uuids]
        for i, x in enumerate(lineas or [None]):
            f = 10 + i
            if x is None:
                valores = ("", "", "", "", "", 0, 0, 0, "", "", "No", "", "", "")
            else:
                m = f"MATCH(R{f},tblAnRec[UUID],0)"
                valores = (
                    x.uuid, x.tipo, x.clave, x.concepto, x.llave, x.gravado,
                    x.exento, x.importe,
                    f"=INDEX(tblAnRec[Mes],{m})", f"=INDEX(tblAnRec[Patrón],{m})",
                    f"=INDEX(tblAnRec[Cuenta],{m})",
                    f"=INDEX(tblAnRec[Grupo pago],{m})",
                    f"=INDEX(tblAnRec[Orden],{m})", x.grupo)
            for j, v in enumerate(valores):
                c = ws.cell(row=f, column=18 + j, value=v)
                c.font = est.font()
                if j in (5, 6, 7):
                    c.number_format = est.DINERO
                if j == 2:
                    c.number_format = "@"
        self._tabla(ws, "tblAnNom", 9, 18, enc_nom, max(1, len(lineas)))
        ws.freeze_panes = "B10"
        anual_exporter_pendientes.bloque_destinos(self, ws, ws.max_row + 3)

    def _tabla(self, ws, nombre, fila_enc, col, encabezados, filas):
        est.encabezado(ws, fila_enc, encabezados, col, est.BLUE, ajustar=False)
        ref = (f"{get_column_letter(col)}{fila_enc}:"
               f"{get_column_letter(col + len(encabezados) - 1)}{fila_enc + filas}")
        tabla = Table(displayName=nombre, ref=ref)
        tabla.tableStyleInfo = TableStyleInfo(name="TableStyleLight1",
                                              showRowStripes=True)
        ws.add_table(tabla)

    # ======================================================================
    # Anual Ingresos
    # ======================================================================
    def ingresos(self):
        ws = self.hojas[INGRESOS]
        datos = self.datos
        self.preparar_hoja(ws, "Ingresos por sueldos: lo timbrado y lo que falta")
        est.anchos(ws, {"A": 34, "B": 24, "C": 26, "D": 16, "E": 16, "F": 16,
                        "G": 16, "H": 16, "I": 16, "J": 16, "K": 18, "L": 14,
                        "M": 28, "N": 24})

        # --- A. por patron --------------------------------------------------
        est.etiqueta(ws, "A9", "A. Por patrón")
        est.encabezado(ws, 10, ("Patrón", "RFC", "Recibos", "Total pagado",
                                "Gravado", "Exento", "ISR retenido",
                                "Último pago"))
        patrones = {}
        for r in datos.recibos:
            patrones.setdefault(r.rfc_patron, r.patron)
        fila = 10
        for rfc, nombre in sorted(patrones.items()):
            fila += 1
            filtro = f'tblAnRec[RFC patrón],$B{fila},tblAnRec[Cuenta],"Sí"'
            valores = (
                nombre, rfc, f"=COUNTIFS({filtro})", f"=E{fila}+F{fila}",
                f"=SUMIFS(tblAnRec[Gravado],{filtro})",
                f"=SUMIFS(tblAnRec[Exento],{filtro})",
                f"=SUMIFS(tblAnRec[ISR],{filtro})",
                f'=SUMPRODUCT(MAX((tblAnRec[RFC patrón]=$B{fila})*'
                f'(tblAnRec[Cuenta]="Sí")*tblAnRec[Fecha pago]))')
            for j, v in enumerate(valores):
                c = ws.cell(row=fila, column=j + 1, value=v)
                c.font = est.font()
                c.number_format = ("0" if j == 2 else
                                   est.FECHA if j == 7 else est.DINERO)
        est.bandas(ws, 11, fila, 1, 8)

        # --- C. pagos que faltan (antes que B: B suma sus resultados) ------
        inicio_mes = fila + 2
        inicio_ev = inicio_mes + 17
        ev_ini, ev_fin, man_ini, man_fin, lin_ini, lin_fin = self._eventos(
            ws, inicio_ev)

        # --- B. por mes ------------------------------------------------------
        est.etiqueta(ws, f"A{inicio_mes}", "B. Por mes")
        est.encabezado(ws, inicio_mes + 1, (
            "Mes", "Gravado ya pagado", "Exento ya pagado",
            "Por pagar (estimado)", "ISR"))
        meses = ("Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep",
                 "Oct", "Nov", "Dic")
        for m, mes in enumerate(meses, start=1):
            f = inicio_mes + 1 + m
            filtro = f'tblAnRec[Mes],{m},tblAnRec[Cuenta],"Sí"'
            por_pagar = (
                f"SUMIFS($E${ev_ini}:$E${ev_fin},$L${ev_ini}:$L${ev_fin},{m})"
                f"+SUMIFS($F${ev_ini}:$F${ev_fin},$L${ev_ini}:$L${ev_fin},{m})"
                f"+SUMIFS($D${man_ini}:$D${man_fin},$H${man_ini}:$H${man_fin},{m})"
                f"+SUMIFS($E${man_ini}:$E${man_fin},$H${man_ini}:$H${man_fin},{m})")
            isr = (
                f"SUMIFS(tblAnRec[ISR],{filtro})"
                f"+SUMIFS($J${ev_ini}:$J${ev_fin},$L${ev_ini}:$L${ev_fin},{m})"
                f"+SUMIFS($F${man_ini}:$F${man_fin},$H${man_ini}:$H${man_fin},{m})")
            valores = (mes, f"=SUMIFS(tblAnRec[Gravado],{filtro})",
                       f"=SUMIFS(tblAnRec[Exento],{filtro})", "=" + por_pagar,
                       "=" + isr)
            for j, v in enumerate(valores):
                c = ws.cell(row=f, column=j + 1, value=v)
                c.font = est.font()
                c.number_format = est.DINERO
        est.bandas(ws, inicio_mes + 2, inicio_mes + 13, 1, 5)
        self.meses_fila = inicio_mes + 1

        self._exentos(ws, lin_fin + 3, man_ini, man_fin)
        ws.freeze_panes = "B9"

    def _eventos(self, ws, inicio):
        datos, ent = self.datos, self.entradas
        est.etiqueta(ws, f"A{inicio}", "C. Pagos que faltan de aquí al 31 de "
                     "diciembre (estimados; las celdas azules mandan)")
        cab = inicio + 1
        est.encabezado(ws, cab, ENC_EVENTOS)
        eventos = datos.eventos
        ev_ini = cab + 1
        ev_fin = cab + max(1, len(eventos))
        lineas = datos.lineas_pendientes

        man_tit = ev_fin + 2
        man_cab = man_tit + 1
        man_ini, man_fin = man_cab + 1, man_cab + FILAS_MANUALES
        lin_tit = man_fin + 2
        lin_cab = lin_tit + 1
        lin_ini, lin_fin = lin_cab + 1, lin_cab + max(1, len(lineas))

        rango = lambda col: f"${col}${lin_ini}:${col}${lin_fin}"  # noqa: E731
        for i, e in enumerate(eventos or [None]):
            f = ev_ini + i
            if e is None:
                est.celda(ws, f"A{f}", "No falta ningún pago por proyectar.")
                for col in "EFGJ":
                    est.celda(ws, f"{col}{f}", 0, est.DINERO)
                continue
            capt = ent.eventos.get(e.clave, {})
            tabla = e.periodicidad if f"an_T_{e.periodicidad}_LI" in self.wb.defined_names else "mensual"
            li, cf, pct = (f"an_T_{tabla}_{x}" for x in ("LI", "CF", "PCT"))
            if e.tipo == "O":
                k = f"MATCH(MAX(E{f},0.01),{li},1)"
                tarifa = (f"=IF(E{f}<0.01,0,ROUND((E{f}-INDEX({li},{k}))*"
                          f"INDEX({pct},{k})+INDEX({cf},{k}),2))")
            else:
                tarifa = (f"=IF(E{f}<=0,0,ROUND(E{f}*INDEX(an_T_mensual_PCT,"
                          f"MATCH({e.salario_mensual!r},an_T_mensual_LI,1)),2))")
            base = (f'tblAnRec[Grupo pago],N{f},tblAnRec[Cuenta],"Sí",'
                    'tblAnRec[Orden],"<="&an_NComp')
            valores = (
                (e.pago, None), (e.fecha, est.FECHA), (e.patron, None), None,
                (f"=SUMIFS({rango('H')},{rango('K')},M{f})", est.DINERO),
                (f"=SUMIFS({rango('I')},{rango('K')},M{f})", est.DINERO),
                (tarifa, est.DINERO),
                (f'=IFERROR(SUMIFS(tblAnRec[ISR],{base})/'
                 f'SUMIFS(tblAnRec[Gravado],{base}),"")', est.PORCENTAJE),
                None,
                (f'=IF(D{f}="No",0,IF(I{f}="",G{f},I{f}))', est.DINERO),
                (e.anterior, est.DINERO), (f"=MONTH(B{f})", "0"),
                (e.clave, None), (e.grupo_pago, None))
            for j, par_valor in enumerate(valores):
                if par_valor is None:
                    continue
                v, formato = par_valor
                c = est.celda(ws, f"{get_column_letter(j + 1)}{f}", v, formato)
                if j >= 12:
                    c.font = est.font(7, color=est.GRAY_TEXT)
            est.entrada(ws, f"D{f}", capt.get("incluir") or None)
            est.entrada(ws, f"I{f}", capt.get("isr"), est.DINERO)
        self.nombrar("anin_Eventos", ws, "A", cab, "N", ev_fin)
        self.nombrar("an_EvISRusado", ws, "J", ev_ini, "J", ev_fin)
        if eventos:
            self.lista(ws, '"Sí,No"', [f"D{ev_ini}:D{ev_fin}"])
        est.bandas(ws, ev_ini, ev_fin, 1, 14)

        # --- Pagos que agrega la persona -----------------------------------
        est.etiqueta(ws, f"A{man_tit}", "Pagos que agregas tú (bono no "
                     "previsto, finiquito, etc.)")
        est.encabezado(ws, man_cab, ENC_MANUALES)
        for i in range(FILAS_MANUALES):
            f = man_ini + i
            capt = ent.manuales[i] if i < len(ent.manuales) else {}
            est.entrada(ws, f"A{f}", capt.get("pago") or None)
            est.entrada(ws, f"B{f}", _como_fecha(capt.get("fecha")), est.FECHA)
            est.entrada(ws, f"C{f}", capt.get("clave") or None).number_format = "@"
            for col, campo in (("D", "gravado"), ("E", "exento"), ("F", "isr")):
                est.entrada(ws, f"{col}{f}", capt.get(campo), est.DINERO)
            est.celda(ws, f"G{f}", f'=IFERROR(INDEX(an_GrupoCod,MATCH(C{f}&"",'
                      'an_GrupoClave,0)),"OT")')
            est.celda(ws, f"H{f}", f'=IF(B{f}="",12,MONTH(B{f}))', "0")
            est.celda(ws, f"I{f}", f"M{i + 1}", color=est.GRAY_TEXT)
        est.bandas(ws, man_ini, man_fin, 1, 9)
        self.nombrar("anin_Manuales", ws, "A", man_cab, "I", man_fin)
        for nombre, col in (("an_ManFecha", "B"),
                            ("an_ManGrav", "D"), ("an_ManEx", "E"),
                            ("an_ManISR", "F"), ("an_ManGrupo", "G")):
            self.nombrar(nombre, ws, col, man_ini, col, man_fin)

        # --- D. conceptos ----------------------------------------------------
        est.etiqueta(ws, f"A{lin_tit}", "D. Conceptos de cada pago que falta")
        est.encabezado(ws, lin_cab, ENC_LINEAS)
        fechas = {e.clave: e.pago for e in eventos}
        for i, x in enumerate(lineas or [None]):
            f = lin_ini + i
            if x is None:
                for col in "DEHI":
                    est.celda(ws, f"{col}{f}", 0, est.DINERO)
                continue
            capt = ent.lineas.get(f"{x.evento}|{x.llave}", {})
            estimados = []
            for col_tabla, fijo in (("Gravado", x.gravado_fijo),
                                    ("Exento", x.exento_fijo)):
                if fijo is not None:
                    estimados.append(fijo)
                    continue
                estimados.append(
                    f"=IFERROR(ROUND(an_FactorPend*SUMIFS(tblAnNom[{col_tabla}],"
                    f"tblAnNom[Llave],L{f},tblAnNom[Grupo pago],M{f},"
                    f'tblAnNom[Cuenta],"Sí",tblAnNom[Orden],"<="&an_NComp)/'
                    f"MIN(an_NComp,COUNTIFS(tblAnRec[Grupo pago],M{f},"
                    f'tblAnRec[Cuenta],"Sí")),2),0)')
            incluido = (f"INDEX($D${ev_ini}:$D${ev_fin},"
                        f"MATCH(K{f},$M${ev_ini}:$M${ev_fin},0))")
            for col, v, formato in (
                    ("A", fechas.get(x.evento, ""), None),
                    ("B", x.concepto, None), ("C", x.clave, "@"),
                    ("D", estimados[0], est.DINERO),
                    ("E", estimados[1], est.DINERO),
                    ("H", f'=IF({incluido}="No",0,IF(F{f}="",D{f},F{f}))',
                     est.DINERO),
                    ("I", f'=IF({incluido}="No",0,IF(G{f}="",E{f},G{f}))',
                     est.DINERO),
                    ("J", x.grupo, None), ("K", x.evento, None),
                    ("L", x.llave, None), ("M", x.grupo_pago, None)):
                c = est.celda(ws, f"{col}{f}", v, formato)
                if col in "KLM":
                    c.font = est.font(7, color=est.GRAY_TEXT)
            est.entrada(ws, f"F{f}", capt.get("gravado"), est.DINERO)
            est.entrada(ws, f"G{f}", capt.get("exento"), est.DINERO)
        self.nombrar("anin_Lineas", ws, "A", lin_cab, "M", lin_fin)
        for nombre, col in (("an_PlGrav", "H"), ("an_PlEx", "I"),
                            ("an_PlGrupo", "J")):
            self.nombrar(nombre, ws, col, lin_ini, col, lin_fin)
        est.bandas(ws, lin_ini, lin_fin, 1, 13)
        return ev_ini, ev_fin, man_ini, man_fin, lin_ini, lin_fin

    def _exentos(self, ws, inicio, man_ini, man_fin):
        est.etiqueta(ws, f"A{inicio}", "E. Ingresos exentos y sus topes "
                     "(sobre todo el año y todos los patrones)")
        cab = inicio + 1
        est.encabezado(ws, cab, (
            "Concepto", "Grupo", "Pagado", "Exento según recibos", "Tope",
            "Exento permitido", "Pasa a ser gravado", "Fundamento",
            "Exento sin aprovechar"))
        gravado_total = ('(SUMIFS(tblAnRec[Gravado],tblAnRec[Cuenta],"Sí")'
                         "+SUM(an_PlGrav)+SUM(an_ManGrav))")
        reglas = {"AG": "AGUI_DIAS", "PTU": "PV_PTU_DIAS", "PV": "PV_PTU_DIAS",
                  "PD": "PD_UMA", "SEP": "SEP_DIAS", "FA": "FA_VECES",
                  "PRE": "J_EXENTO_CFDI", "PS": "PS_VECES",
                  "LIB": "J_EXENTO_CFDI", "OT": "J_EXENTO_CFDI"}
        fila = cab
        self.fila_grupo = {}
        for grupo, nombre in anual_reglas.NOMBRES_GRUPO.items():
            fila += 1
            self.fila_grupo[grupo] = fila

            def suma(columna):
                return (f'SUMIFS(tblAnNom[{columna}],tblAnNom[Grupo exento],'
                        f'B{fila},tblAnNom[Tipo],"P",tblAnNom[Cuenta],"Sí")')

            pend = lambda r: f"SUMIFS({r},an_PlGrupo,B{fila})"   # noqa: E731
            man = lambda r: f"SUMIFS({r},an_ManGrupo,B{fila})"   # noqa: E731
            pagado = (f"={suma('Importe')}+{pend('an_PlGrav')}+"
                      f"{pend('an_PlEx')}+{man('an_ManGrav')}+{man('an_ManEx')}")
            exento = f"={suma('Exento')}+{pend('an_PlEx')}+{man('an_ManEx')}"
            tope = {
                "AG": "=an_pAgui*an_UMAd", "PTU": "=an_pPTU*an_UMAd",
                "PV": "=an_pPV*an_UMAd",
                "PD": f'=IF(anin_Domingos="",D{fila},anin_Domingos*an_pPD*an_UMAd)',
                "SEP": f'=IF(anin_AniosSep="",D{fila},an_pSep*an_UMAd*anin_AniosSep)',
                "FA": "=an_pFA*an_UMAa", "PRE": 0,
                "PS": (f"=IF({gravado_total}+D{fila}<=an_p7*an_UMAa,D{fila},"
                       f"MAX(an_pPSPiso*an_UMAa,an_p7*an_UMAa-{gravado_total}))"),
            }.get(grupo, f"=D{fila}")
            for col, v, formato in (
                    ("A", nombre, None), ("B", grupo, None),
                    ("C", pagado, est.DINERO), ("D", exento, est.DINERO),
                    ("E", tope, est.DINERO),
                    ("F", f"=MIN(D{fila},E{fila})", est.DINERO),
                    ("G", f"=D{fila}-F{fila}", est.DINERO)):
                est.celda(ws, f"{col}{fila}", v, formato)
            if grupo not in ("LIB", "OT", "PRE"):
                est.celda(ws, f"I{fila}", f"=IF(C{fila}=0,0,MAX(0,E{fila}-F{fila}))",
                          est.DINERO, color=est.GRAY_TEXT)
            self.fundamento(ws, f"H{fila}", reglas[grupo])
        est.bandas(ws, cab + 1, fila, 1, 9)
        total = fila + 1
        est.celda(ws, f"A{total}", "Total", bold=True)
        for col in "CDFG":
            est.celda(ws, f"{col}{total}", f"=SUM({col}{cab + 1}:{col}{fila})",
                      est.DINERO, bold=True)
        self.nombrar("an_ExentoTot", ws, "F", total)
        self.nombrar("an_SepPagado", ws, "C", self.fila_grupo["SEP"])
        est.nota(ws, total + 1, "Previsión social: con sueldos altos la ley "
                 "limita la exención a una UMA anual, aunque el recibo la traiga "
                 "exenta (art. 93 LISR, penúltimo párrafo).", "A", "H", 28)
        self.pie_rombo(ws, total + 2)

    # ======================================================================
    # Anual Capturas
    # ======================================================================
    def capturas(self):
        ws = self.hojas[CAPTURAS]
        ent, anio = self.entradas, self.datos.ejercicio
        self.preparar_hoja(ws, "Lo que no viene en los CFDI (celdas azules)")
        est.anchos(ws, {"A": 46, "B": 22, "C": 16, "D": 18, "E": 18, "F": 18,
                        "G": 16, "H": 16, "I": 16, "J": 14})
        est.nota(ws, 8, f"¿Tuviste intereses o dividendos en {anio}? No vienen "
                 "en los recibos ni en las facturas. Las constancias llegan a "
                 "más tardar el 15 de febrero; mientras tanto se estiman.",
                 alto=26)

        # Intereses
        est.etiqueta(ws, "A9", "Intereses por institución")
        est.encabezado(ws, 10, ENC_INTERESES)
        ini, fin = 11, 10 + FILAS_INTERESES
        for i in range(FILAS_INTERESES):
            f = ini + i
            filas = ent.tablas.get("intereses", [])
            capt = filas[i] if i < len(filas) else {}
            est.entrada(ws, f"A{f}", capt.get("institucion"))
            for col, campo, formato in (
                    ("B", "saldo", est.DINERO), ("C", "dias", "0"),
                    ("D", "nominal", est.DINERO), ("E", "real_const", est.DINERO),
                    ("F", "perdida_const", est.DINERO), ("G", "isr", est.DINERO)):
                est.entrada(ws, f"{col}{f}", capt.get(campo), formato)
            estimado = (f'(N(D{f})-N(B{f})*an_FactorINPC*'
                        f'IF(C{f}="",365,C{f})/365)')
            est.celda(ws, f"H{f}", f'=IF(OR(E{f}<>"",F{f}<>""),N(E{f}),'
                      f"MAX(0,{estimado}))", est.DINERO)
            est.celda(ws, f"I{f}", f'=IF(OR(E{f}<>"",F{f}<>""),N(F{f}),'
                      f"MAX(0,-{estimado}))", est.DINERO)
            est.celda(ws, f"J{f}", f'=IF(AND(B{f}="",D{f}="",E{f}="",F{f}=""),"",'
                      f'IF(OR(E{f}<>"",F{f}<>""),"Constancia","Estimado"))')
        est.bandas(ws, ini, fin, 1, 10)
        self.nombrar("anin_Intereses", ws, "A", 10, "J", fin)
        total = fin + 1
        est.celda(ws, f"A{total}", "Total", bold=True)
        for col in "GHI":
            est.celda(ws, f"{col}{total}", f"=SUM({col}{ini}:{col}{fin})",
                      est.DINERO, bold=True)
        self.nombrar("an_IntISR", ws, "G", total)
        self.nombrar("an_RealTot", ws, "H", total)
        self.nombrar("an_PerdAnio", ws, "I", total)
        self.int_rango = (ini, fin)

        # Perdidas
        fila = total + 2
        est.etiqueta(ws, f"A{fila}", "Pérdidas por intereses de años anteriores "
                     "(en blanco en ¿Confirmada? = No)")
        est.encabezado(ws, fila + 1, ENC_PERDIDAS)
        ini, fin = fila + 2, fila + 1 + FILAS_PERDIDAS
        for i in range(FILAS_PERDIDAS):
            f = ini + i
            filas = ent.tablas.get("perdidas", [])
            capt = filas[i] if i < len(filas) else {}
            est.entrada(ws, f"A{f}", capt.get("anio"), "0")
            est.entrada(ws, f"B{f}", capt.get("remanente"), est.DINERO)
            est.entrada(ws, f"C{f}", capt.get("factor"), "0.0000")
            est.entrada(ws, f"D{f}", capt.get("confirmada"))
            est.celda(ws, f"E{f}", f'=IF(AND(D{f}="Sí",A{f}<>""),IF(an_Ejercicio-'
                      f'A{f}<=an_pPerdAnios,N(B{f})*IF(C{f}="",1,C{f}),0),0)',
                      est.DINERO)
        self.lista(ws, '"Sí,No"', [f"D{ini}:D{fin}"])
        est.bandas(ws, ini, fin, 1, 5)
        self.nombrar("anin_Perdidas", ws, "A", fila + 1, "E", fin)
        total = fin + 1
        est.celda(ws, f"A{total}", "Total de pérdida aplicable (año y "
                  "anteriores)", bold=True)
        est.celda(ws, f"E{total}", f"=an_PerdAnio+SUM(E{ini}:E{fin})", est.DINERO,
                  bold=True)
        self.nombrar("an_PerdTot", ws, "E", total)
        self.fundamento(ws, f"F{total}", "PERD_SUELDO")
        self.fundamento(ws, f"G{total}", "J_PERDIDA")

        # Dividendos
        fila = total + 2
        est.etiqueta(ws, f"A{fila}", "Dividendos de sociedades mexicanas "
                     "(los extranjeros van por otras reglas)")
        est.encabezado(ws, fila + 1, ENC_DIVIDENDOS)
        ini, fin = fila + 2, fila + 1 + FILAS_DIVIDENDOS
        for i in range(FILAS_DIVIDENDOS):
            f = ini + i
            filas = ent.tablas.get("dividendos", [])
            capt = filas[i] if i < len(filas) else {}
            est.entrada(ws, f"A{f}", capt.get("sociedad"))
            est.entrada(ws, f"B{f}", capt.get("dividendo"), est.DINERO)
            est.entrada(ws, f"C{f}", capt.get("isr_const"), est.DINERO)
            est.celda(ws, f"D{f}", f'=IF(C{f}<>"",C{f},ROUND(N(B{f})*an_pDivF*'
                      "an_pDivT,2))", est.DINERO)
            est.celda(ws, f"E{f}", f"=N(B{f})+D{f}", est.DINERO)
        est.bandas(ws, ini, fin, 1, 5)
        self.nombrar("anin_Dividendos", ws, "A", fila + 1, "E", fin)
        total = fin + 1
        est.celda(ws, f"A{total}", "Total", bold=True)
        for col in "BDE":
            est.celda(ws, f"{col}{total}", f"=SUM({col}{ini}:{col}{fin})",
                      est.DINERO, bold=True)
        self.nombrar("an_DivISR", ws, "D", total)
        self.nombrar("an_DivCol", ws, "E", total)
        self.fundamento(ws, f"F{total}", "DIV_FACTOR")
        self.div_rango = (ini, fin)
        est.nota(ws, total + 1, "La retención adicional sobre el dividendo es "
                 "pago definitivo: no se acredita ni entra en este cálculo.",
                 "A", "H", 14, est.GRAY_TEXT)

        # Deducciones sin CFDI
        fila = total + 3
        est.etiqueta(ws, f"A{fila}", "Deducciones sin CFDI en la bóveda "
                     "(constancia hipotecaria, PPR sin CFDI, etc.)")
        est.encabezado(ws, fila + 1, ENC_OTRAS)
        ini, fin = fila + 2, fila + 1 + FILAS_OTRAS
        for i in range(FILAS_OTRAS):
            f = ini + i
            filas = ent.tablas.get("otras", [])
            capt = filas[i] if i < len(filas) else {}
            est.entrada(ws, f"A{f}", capt.get("descripcion"))
            est.entrada(ws, f"B{f}", capt.get("rubro"))
            est.entrada(ws, f"C{f}", capt.get("importe"), est.DINERO)
            est.entrada(ws, f"D{f}", capt.get("nota"))
        self.lista(ws, "an_RubCod", [f"B{ini}:B{fin}"])
        est.bandas(ws, ini, fin, 1, 4)
        self.nombrar("anin_Otras", ws, "A", fila + 1, "D", fin)
        self.nombrar("an_OtrasRub", ws, "B", ini, "B", fin)
        self.nombrar("an_OtrasImp", ws, "C", ini, "C", fin)

        # Otros datos
        fila = fin + 2
        est.etiqueta(ws, f"A{fila}", "Otros datos")
        est.encabezado(ws, fila + 1, ("Dato", "Captura", f"Referencia {anio - 1}"))
        fila += 1
        referencia = self.referencia.get("escalares", {})
        for clave, texto, formato in (
                ("an_OtrosIng", "Otros ingresos acumulables", est.DINERO),
                ("an_PagProv", "Pagos provisionales efectuados", est.DINERO),
                ("an_AjRet", "Ajuste a las retenciones de sueldos (+ / −)",
                 est.DINERO),
                ("an_AcumAnt", "Ingresos acumulables del año anterior (para "
                 "donativos)", est.DINERO),
                ("an_Domingos", "Domingos trabajados (prima dominical)", "0"),
                ("an_AniosSep", "Años de servicio (pagos por separación)", "0"),
                ("an_PersLentes", "Personas con lentes graduados", "0"),
                ("an_OtrosExentos", "¿Otros ingresos exentos que informar? "
                 "(viáticos, venta de casa, herencia, premios)", None),
                ("an_PlanPatronal", "¿El patrón tiene plan de pensiones?", None),
                ("an_SubsidioCap", "Subsidio para el empleo según constancia o "
                 "visor (sustituye al de los CFDI)", est.DINERO)):
            fila += 1
            est.celda(ws, f"A{fila}", texto)
            ws[f"A{fila}"].alignment = Alignment(wrap_text=True, vertical="top")
            est.entrada(ws, f"B{fila}", self.valor(clave), formato)
            est.celda(ws, f"C{fila}", referencia.get(clave), formato,
                      color=est.GRAY_TEXT)
            self.nombrar("anin_" + clave[3:], ws, "B", fila)
            if formato is None:
                self.lista(ws, '"Sí,No"', [f"B{fila}"])
        fila += 1
        est.celda(ws, f"A{fila}", "Subsidio causado según tus CFDI")
        est.celda(ws, f"B{fila}", self.datos.subsidio_causado, est.DINERO)
        self.nombrar("an_SubsidioCFDI", ws, "B", fila)
        self.fundamento(ws, f"C{fila}", "J_SUBSIDIO")
        fila = anual_exporter_pendientes.bloque_999(self, ws, fila + 2)
        previo = self._resumen_previo()
        if previo:
            est.nota(ws, fila + 2, previo, alto=26, color=est.GRAY_TEXT)

    def _resumen_previo(self):
        tablas = self.referencia.get("tablas", {})
        real = sum(anual_motor.num(f.get("real_const"))
                   for f in tablas.get("intereses", ()))
        div = sum(anual_motor.num(f.get("dividendo"))
                  for f in tablas.get("dividendos", ()))
        if not (real or div):
            return ""
        return (f"El año anterior se capturaron: interés real ${real:,.0f} y "
                f"dividendos ${div:,.0f}.")

    # ======================================================================
    # Anual Deducciones
    # ======================================================================
    def deducciones(self):
        ws = self.hojas[DEDUCCIONES]
        ent = self.entradas
        self.preparar_hoja(ws, "Deducciones personales: qué entra y por qué")
        est.anchos(ws, {"A": 11, "B": 30, "C": 36, "D": 20, "E": 12, "F": 14,
                        "G": 14, "H": 11, "I": 52, "J": 12, "K": 14, "L": 19,
                        "M": 18, "N": 8, "O": 14, "P": 10, "Q": 20, "R": 6,
                        "S": 38, "T": 38, "U": 3, "V": 22, "W": 30, "X": 16,
                        "Y": 16, "Z": 16, "AA": 14, "AB": 16})
        est.etiqueta(ws, "A9", "A. Comprobantes y descuentos de nómina "
                     "(contesta ¿Deducible? en lo que diga Revisar)")
        inv, pag = self.columnas("Invoices"), self.columnas("Pagos")
        filas = self.datos.deducciones
        anio = self.datos.ejercicio
        for i, d in enumerate(filas or [None]):
            f = 11 + i
            if d is None:
                for col, v in (("B", "Sin comprobantes personales"), ("F", 0),
                               ("H", "No"), ("N", "NO"), ("O", 0)):
                    est.celda(ws, f"{col}{f}", v)
                continue
            capt = ent.deducciones.get(d.clave, {})
            valores = {
                "A": (d.fecha, est.FECHA), "B": (d.emisor, None),
                "C": (d.concepto, None), "D": (d.uso, None),
                "E": (d.forma_pago, "@"),
                "F": (self._formula_pagado(d, f, inv, pag, anio), est.DINERO),
                "G": (d.rubro, None), "H": (d.propuesta, None),
                "I": (d.motivo, None),
                "N": (f'=IF(K{f}="",G{f},K{f})', None),
                "O": (f'=IF(P{f}="Cancelado",0,IF(L{f}<>"",L{f},IF(J{f}="Sí",'
                      f'F{f},IF(J{f}="No",0,IF(H{f}="Sí",F{f},0)))))', est.DINERO),
                "P": (f'=IF(ISNUMBER(R{f}),INDEX(Invoices!${inv["Estado SAT"]}:'
                      f'${inv["Estado SAT"]},R{f})&"","")'
                      if "Estado SAT" in inv else "", None),
                "Q": (d.curp or None, None),
                "R": (f'=IFERROR(MATCH(S{f},Invoices!${inv["UUID"]}:'
                      f'${inv["UUID"]},0),"")'
                      if d.fuente == "factura" and "UUID" in inv else None, "0"),
                "S": (d.uuid or None, None), "T": (d.clave, None),
            }
            for col, (v, formato) in valores.items():
                c = est.celda(ws, f"{col}{f}", v, formato)
                if col in "ST":
                    c.font = est.font(7, color=est.GRAY_TEXT)
                if col in "CI":
                    c.alignment = Alignment(wrap_text=True, vertical="top")
            est.entrada(ws, f"J{f}", capt.get("deducible") or None)
            est.entrada(ws, f"K{f}", capt.get("rubro") or None)
            est.entrada(ws, f"L{f}", capt.get("importe"), est.DINERO)
            est.entrada(ws, f"M{f}", capt.get("nota") or None)
        ultima = 10 + max(1, len(filas))
        self._tabla(ws, "tblAnDed", 10, 1, ENC_DEDUCCIONES, max(1, len(filas)))
        self.lista(ws, '"Sí,No"', [f"J11:J{ultima}"])
        self.lista(ws, "an_RubCod", [f"K11:K{ultima}"])
        for texto, color in (("Sí", _VERDE_CF), ("No", _ROJO_CF),
                             ("Revisar", _AMBAR_CF)):
            ws.conditional_formatting.add(f"H11:H{ultima}", FormulaRule(
                formula=[f'H11="{texto}"'],
                fill=est.PatternFill("solid", bgColor=color)))
        ws.conditional_formatting.add(f"J11:J{ultima}", FormulaRule(
            formula=['AND(H11="Revisar",J11="",L11="")'],
            fill=est.PatternFill("solid", bgColor=_AMBAR_CF)))

        fin_alumnos = self._alumnos(ws)
        self._rubros(ws, fin_alumnos + 3)
        self._desgloses(ws, filas)
        ws.freeze_panes = "C11"

    def _desgloses(self, ws, filas):
        """Seguro medico por concepto y notas de credito: bloques aparte y las
        formulas de "Se deduce" que dependen de ellos."""
        pendientes = anual_exporter_pendientes
        tabla = [(11 + i, d) for i, d in enumerate(filas)]
        inicio = self.fin_rubros + 3
        ws.column_dimensions["AC"].width = 52
        for f, celda in pendientes.bloque_gmm(self, ws, tabla, inicio).items():
            ws[f"O{f}"] = (f'=IF(P{f}="Cancelado",0,IF(L{f}<>"",L{f},'
                           f'IF(J{f}="Sí",{celda},IF(J{f}="No",0,'
                           f'IF(H{f}="Sí",{celda},0)))))')
            inicio = max(inicio, ws[celda].row + 3)
        pendientes.bloque_notas(self, ws, tabla, inicio)
        origen = {(d.uuid, d.curp): f for f, d in tabla
                  if d.pagado_tipo != "nc"}
        for f, d in tabla:
            if not d.relacionado:
                continue
            ws[f"O{f}"] = pendientes.formula_nota_ligada(f, d, tabla)
            fila_factura = origen.get((d.relacionado, d.curp))
            if fila_factura:
                ws[f"N{f}"] = f'=IF(K{f}="",N{fila_factura},K{f})'

    def _formula_pagado(self, d, f, inv, pag, anio):
        if d.pagado_tipo == "nomina":
            llave = d.llave.replace('"', '""')
            return (f'=SUMIFS(tblAnNom[Importe],tblAnNom[Llave],"{llave}",'
                    'tblAnNom[Cuenta],"Sí",tblAnNom[Tipo],"D")')
        if d.pagado_tipo == "constante" or "Total" not in inv:
            return d.pagado
        total = f"INDEX(Invoices!${inv['Total']}:${inv['Total']},R{f})"
        if "Tipo De Cambio" in inv:
            tc = (f"INDEX(Invoices!${inv['Tipo De Cambio']}:"
                  f"${inv['Tipo De Cambio']},R{f})")
            total = f"{total}*IF(N({tc})=0,1,{tc})"
        if d.pagado_tipo == "nc":
            return f"=-{total}"
        if d.pagado_tipo == "ppd":
            necesarias = ("ImpPagado", "IdDocumento Relacionado", "Estado SAT",
                          "FechaPago")
            if not all(c in pag for c in necesarias):
                return d.pagado
            col = {c: f"Pagos!${pag[c]}:${pag[c]}" for c in necesarias}
            return (f'=MIN({total},SUMIFS({col["ImpPagado"]},'
                    f'{col["IdDocumento Relacionado"]},S{f},'
                    f'{col["Estado SAT"]},"<>Cancelado",'
                    f'{col["FechaPago"]},"*/{anio}*"))')
        return f"={total}"

    def _alumnos(self, ws):
        est.etiqueta(ws, "V9", "B. Colegiaturas por alumno")
        est.encabezado(ws, 10, ("CURP", "Nombre", "Nivel", "Pagado", "Tope",
                                "Permitido"), 22)
        fila = 10
        for alumno in self.datos.alumnos:
            fila += 1
            niveles = sorted(n for n in alumno.niveles if n)
            tope = ("=0" if not niveles else "=MAX(" + ",".join(
                f'IFERROR(INDEX(an_NivTope,MATCH("{n}",an_NivClave,0)),0)'
                for n in niveles) + ")")
            for col, v, formato in (
                    ("V", alumno.curp, None), ("W", alumno.nombre, None),
                    ("X", ", ".join(niveles), None),
                    ("Y", f'=SUMIFS(tblAnDed[Se deduce],tblAnDed[CURP alumno],'
                          f'V{fila},tblAnDed[Rubro],"COL")', est.DINERO),
                    ("Z", tope, est.DINERO),
                    ("AA", f"=MIN(Y{fila},Z{fila})", est.DINERO)):
                est.celda(ws, f"{col}{fila}", v, formato)
        if not self.datos.alumnos:
            fila += 1
            est.celda(ws, f"V{fila}", "Sin colegiaturas con complemento.")
            est.celda(ws, f"AA{fila}", 0, est.DINERO)
        est.bandas(ws, 11, fila, 22, 27, "V")
        self.nombrar("an_ColAlumnos", ws, "AA", 11, "AA", fila)
        return fila

    def _rubros(self, ws, inicio):
        est.etiqueta(ws, f"V{inicio}", "C. Resumen por rubro")
        cab = inicio + 1
        est.encabezado(ws, cab, ("Código", "Rubro", "Suma", "Tope del rubro",
                                 "Permitido", "¿Tope global?", "Fundamento"), 22)
        topes = {
            "LEN": '=an_pLentes*IF(anin_PersLentes="",1,anin_PersLentes)',
            "FUN": "=an_pFun*an_UMAa", "DON": "=an_pDonPct*N(anin_AcumAnt)",
            "PPR": "=MIN(an_pPPRpct*an_Acum,an_pPPRuma*an_UMAa)",
            "E185": "=an_p185", "NO": 0,
        }
        fila, fila_rubro = cab, {}
        for codigo, texto, en_tope, regla in anual_motor.RUBROS:
            fila += 1
            fila_rubro[codigo] = fila
            suma = (f"SUMIFS(tblAnDed[Se deduce],tblAnDed[Rubro],V{fila})"
                    f"+SUMIFS(an_OtrasImp,an_OtrasRub,V{fila})")
            if codigo == "COL":
                permitido = (
                    f'=SUMIFS(tblAnDed[Se deduce],tblAnDed[Rubro],V{fila},'
                    f'tblAnDed[CURP alumno],"")+SUMIFS(an_OtrasImp,an_OtrasRub,'
                    f"V{fila})+SUM(an_ColAlumnos)")
            else:
                permitido = (f'=MAX(0,IF(Y{fila}="",X{fila},'
                             f"MIN(X{fila},Y{fila})))")
            for col, v, formato in (
                    ("V", codigo, None), ("W", texto, None),
                    ("X", "=" + suma, est.DINERO),
                    ("Y", topes.get(codigo), est.DINERO),
                    ("Z", permitido, est.DINERO),
                    ("AA", "Sí" if en_tope else "No", None)):
                est.celda(ws, f"{col}{fila}", v, formato)
            self.fundamento(ws, f"AB{fila}", regla)
        est.bandas(ws, cab + 1, fila, 22, 28, "V")
        self.rubro_rango = (cab + 1, fila)

        rango = lambda col: f"{col}{cab + 1}:{col}{fila}"    # noqa: E731
        resumen = (
            ("an_TopePPR", "Tope del PPR (el menor de % y UMA)",
             "=MIN(an_pPPRpct*an_Acum,an_pPPRuma*an_UMAa)", "PPR_UMA"),
            ("an_SumaGlobal", "Suma de lo que entra al tope global",
             f'=SUMIFS({rango("Z")},{rango("AA")},"Sí")', None),
            ("an_TopeGlobal", "Tope global (el menor de % y UMA)",
             "=MIN(an_pGlobPct*an_IngTotal,an_pGlobUMA*an_UMAa)", "GLOB_PCT"),
            ("an_DedPPR", "PPR ya aportado que se deduce",
             f"=Z{fila_rubro['PPR']}", "PPR_PCT"),
            ("an_Ded185", "Art. 185 ya depositado que se deduce",
             f"=Z{fila_rubro['E185']}", "A185_MAX"),
            ("an_DedPers", "Deducciones personales (sin art. 185)",
             f"=MIN(an_SumaGlobal,an_TopeGlobal)+Z{fila_rubro['DIS']}"
             f"+an_DedPPR+Z{fila_rubro['COL']}", "ORDEN"),
            ("an_GastoFact", "Gastos personales facturados",
             '=SUMIFS(tblAnDed[Pagado],tblAnDed[Uso CFDI],"<>Nómina",'
             'tblAnDed[Estado SAT],"<>Cancelado")', None),
            ("an_PorRevisar", "Todavía por revisar (no suma)",
             '=SUMPRODUCT((tblAnDed[Propuesta]="Revisar")*'
             '(tblAnDed[¿Deducible?]="")*(tblAnDed[Importe a considerar]="")*'
             '(tblAnDed[Estado SAT]<>"Cancelado")*ABS(tblAnDed[Pagado]))', None),
        )
        fila += 1
        for nombre, texto, formula, regla in resumen:
            fila += 1
            est.celda(ws, f"W{fila}", texto, bold=nombre == "an_DedPers")
            est.celda(ws, f"Z{fila}", formula, est.DINERO,
                      bold=nombre == "an_DedPers")
            if regla:
                self.fundamento(ws, f"AB{fila}", regla)
            self.nombrar(nombre, ws, "Z", fila)
        self.fin_rubros = fila

    # ======================================================================
    # Anual Cálculo
    # ======================================================================
    def calculo(self):
        ws = self.hojas[CALCULO]
        self.preparar_hoja(ws, f"Cálculo del ISR anual {self.datos.ejercicio}")
        est.anchos(ws, {"A": 11, "B": 52, "C": 17, "D": 17, "E": 18, "F": 16,
                        "G": 15, "H": 20, "I": 12, "J": 12, "K": 12})
        est.celda(ws, "A8", f"{self.datos.nombre} · {self.datos.rfc}", bold=True)
        est.encabezado(ws, 9, ("", "Concepto", "Ya timbrado",
                               "Por pagar (estimado)", "Total al 31 dic",
                               "Según el SAT", "Diferencia", "Fundamento"))
        renglones = (
            ("an_Sueldos", "", "Ingresos por sueldos, total", "EFECTIVO",
             '=SUMIFS(tblAnNom[Gravado],tblAnNom[Cuenta],"Sí",tblAnNom[Tipo],"P")'
             '+SUMIFS(tblAnNom[Exento],tblAnNom[Cuenta],"Sí",tblAnNom[Tipo],"P")',
             "=SUM(an_PlGrav)+SUM(an_PlEx)+SUM(an_ManGrav)+SUM(an_ManEx)", None),
            ("an_Exento", "(−)", "Exentos permitidos", "J_EXENTO_CFDI", None,
             None, "=an_ExentoTot"),
            ("an_SueldoAcum", "(=)", "Sueldos acumulables", "ORDEN", None, None,
             "=an_Sueldos-an_Exento"),
            ("an_IntAcum", "(+)", "Interés real acumulable", "INTERES_REAL",
             None, None, "=MAX(0,an_RealTot-an_PerdTot)"),
            ("an_DivAcum", "(+)", "Dividendos acumulables", "DIV_FACTOR", None,
             None, "=an_DivCol"),
            ("an_PerdDiv", "(−)", "Pérdida por intereses aplicada a dividendos",
             "PERD_SUELDO", None, None,
             "=MIN(an_DivAcum,MAX(0,an_PerdTot-an_RealTot))"),
            ("an_OtrosIng", "(+)", "Otros ingresos acumulables", "ORDEN", None,
             None, '=N(anin_OtrosIng)+SUMIFS(an_999Imp,an_999Dec,"Acumulable")'),
            ("an_Acum", "(=)", "Ingresos acumulables", "ORDEN", None, None,
             "=an_SueldoAcum+an_IntAcum+an_DivAcum-an_PerdDiv+an_OtrosIng"),
            ("", "(−)", "Deducciones personales", "GLOB_PCT", None, None,
             "=an_DedPers"),
            ("", "(−)", "Depósitos del art. 185", "A185_MAX", None, None,
             "=an_Ded185"),
            ("an_Base", "(=)", "Base gravable", "ORDEN", None, None,
             "=MAX(0,an_Acum-an_DedPers-an_Ded185)"),
            ("an_k", "", "Renglón de la tarifa anual", "ORDEN", None, None,
             "=IF(an_Base<0.01,1,MATCH(an_Base,an_LI,1))"),
            ("", "(−)", "Límite inferior", "ORDEN", None, None,
             "=INDEX(an_LI,an_k)"),
            ("", "(=)", "Excedente", "ORDEN", None, None,
             "=MAX(0,an_Base-INDEX(an_LI,an_k))"),
            ("", "(×)", "Porcentaje", "ORDEN", None, None,
             "=INDEX(an_PCT,an_k)"),
            ("", "(+)", "Cuota fija", "ORDEN", None, None, "=INDEX(an_CF,an_k)"),
            ("an_ISR", "(=)", "ISR del ejercicio", "ORDEN", None, None,
             "=IF(an_Base<0.01,0,ROUND((an_Base-INDEX(an_LI,an_k))*"
             "INDEX(an_PCT,an_k)+INDEX(an_CF,an_k),2))"),
            ("an_RetSue", "(−)", "ISR retenido por sueldos", "ACREDITA",
             '=SUMIFS(tblAnRec[ISR],tblAnRec[Cuenta],"Sí")+N(anin_AjRet)',
             "=SUM(an_EvISRusado)+SUM(an_ManISR)", None),
            ("an_RetInt", "(−)", "ISR retenido por intereses", "ACREDITA", None,
             None, "=an_IntISR"),
            ("an_PagProv", "(−)", "Pagos provisionales", "ACREDITA", None, None,
             "=N(anin_PagProv)"),
            ("an_AcrDiv", "(−)", "ISR acreditable por dividendos", "TASA_PM",
             None, None, "=an_DivISR"),
            ("an_Subsidio", "(−)", "Subsidio para el empleo", "J_SUBSIDIO",
             None, None, '=MIN(an_ISR,IF(anin_SubsidioCap="",an_SubsidioCFDI,'
             "N(anin_SubsidioCap)))"),
            ("an_Acred", "(=)", "Total acreditable", "ACREDITA", None, None,
             "=an_RetSue+an_RetInt+an_PagProv+an_AcrDiv+an_Subsidio"),
            ("an_Neto", "", "", "REDONDEO", None, None, "=an_ISR-an_Acred"),
        )
        fila = 9
        for nombre, signo, texto, regla, timbrado, pendiente, total in renglones:
            fila += 1
            fuerte = signo == "(=)" or nombre == "an_Neto"
            formato = ("0" if nombre == "an_k" else
                       est.PORCENTAJE if texto == "Porcentaje" else est.DINERO)
            est.celda(ws, f"A{fila}", signo, bold=fuerte)
            est.celda(ws, f"B{fila}", texto, bold=fuerte)
            if timbrado:
                est.celda(ws, f"C{fila}", timbrado, formato)
                est.celda(ws, f"D{fila}", pendiente, formato)
                total = f"=C{fila}+D{fila}"
            est.celda(ws, f"E{fila}", total, formato, bold=fuerte)
            if nombre:
                self.nombrar(nombre, ws, "E", fila)
            if nombre and nombre != "an_k":
                clave = nombre[3:]
                sat = self.entradas.sat.get("an_" + clave)
                est.entrada(ws, f"F{fila}", sat, est.DINERO)
                self.nombrar("anin_sat_" + clave, ws, "F", fila)
                est.celda(ws, f"G{fila}", f'=IF(F{fila}="","",E{fila}-F{fila})',
                          est.DINERO)
            self.fundamento(ws, f"H{fila}", regla)
            if nombre == "an_Neto":
                ws[f"B{fila}"] = ('=IF(an_Neto>=0,"ISR a cargo (por pagar)",'
                                  '"Saldo a favor (negativo)")')
                for col in "ABCDE":
                    ws[f"{col}{fila}"].border = Border(
                        top=Side(style="medium", color=est.BLUE),
                        bottom=Side(style="medium", color=est.BLUE))
        est.bandas(ws, 10, fila - 1, 1, 8, "B")

        # Cifras de apoyo
        fila += 2
        est.etiqueta(ws, f"A{fila}", "Cifras de apoyo")
        for nombre, texto, formula in (
                ("an_IngTotal", "Total de ingresos, incluidos los exentos",
                 "=an_Sueldos+an_IntAcum+an_DivAcum+an_OtrosIng"),
                ("an_RetEfec", "Impuesto efectivamente retenido o pagado "
                 "(límite de una devolución)", "=an_RetSue+an_RetInt+an_PagProv"),
                ("an_Cargo", "A cargo", "=MAX(0,an_Neto)"),
                ("an_Favor", "A favor que se puede devolver",
                 "=MIN(MAX(0,-an_Neto),an_RetEfec)"),
                ("an_CargoPeso", "A cargo, en pesos (CFF 20)",
                 "=" + _peso_cff("an_Cargo")),
                ("an_FavorPeso", "A favor, en pesos (CFF 20)",
                 "=" + _peso_cff("an_Favor"))):
            fila += 1
            est.celda(ws, f"B{fila}", texto)
            est.celda(ws, f"E{fila}", formula, est.DINERO)
            self.nombrar(nombre, ws, "E", fila)
        fila += 1
        est.nota(ws, fila, "Una devolución solo alcanza el impuesto retenido o "
                 "pagado (art. 152 LISR). Si el acreditamiento de dividendos "
                 "rebasa ese límite, revisar los criterios 40 y 41/ISR/N.",
                 "B", "H", 26, est.GRAY_TEXT)
        fila += 2
        est.etiqueta(ws, f"A{fila}", "Datos de la gráfica del resumen")
        self.grafica_fila = fila + 1
        for texto, formula in (("Impuesto del año", "=an_ISR"),
                               ("Ya te retuvieron", "=an_Acred")):
            fila += 1
            est.celda(ws, f"B{fila}", texto)
            est.celda(ws, f"E{fila}", formula, est.DINERO_ENTERO)

        fila = self._controles(ws, fila + 2)
        self._avisos(ws, fila + 2)
        ws.freeze_panes = "C10"

    def _controles(self, ws, inicio):
        est.etiqueta(ws, f"A{inicio}", "Controles")
        cab = inicio + 1
        est.encabezado(ws, cab, ("", "Control", "Valor", "Esperado",
                                 "Diferencia", "Estado"))
        cambiadas = sum(
            1 for r in self.par.reglas.values()
            if r.get("estatus") == "El texto cambió: revisar"
            or (r.get("origen") == "copia incluida en la app"))
        filtro = 'tblAnNom[Cuenta],"Sí",tblAnNom[Tipo],"P"'
        controles = [
            ("Gravado por renglón contra gravado por recibo",
             f"=SUMIFS(tblAnNom[Gravado],{filtro})",
             '=SUMIFS(tblAnRec[Gravado],tblAnRec[Cuenta],"Sí")', 1),
            ("Exento por renglón contra exento por recibo",
             f"=SUMIFS(tblAnNom[Exento],{filtro})",
             '=SUMIFS(tblAnRec[Exento],tblAnRec[Cuenta],"Sí")', 1),
            ("ISR en deducciones (clave 002) contra ISR del recibo",
             '=SUMIFS(tblAnNom[Importe],tblAnNom[Clave],"002",tblAnNom[Tipo],'
             '"D",tblAnNom[Cuenta],"Sí")',
             '=SUMIFS(tblAnRec[ISR],tblAnRec[Cuenta],"Sí")', 1),
            ("CFDI repetidos en la bóveda", self.datos.repetidos, 0, 0),
            ("CFDI sin respuesta del SAT", self.datos.sin_estado_sat, 0, 0),
            ("Recibos faltantes antes del último", self.datos.faltantes, 0, 0),
            ("Importe por revisar en deducciones", "=an_PorRevisar", 0, 0),
            ("Reglas que no se leyeron de leyes-mx", cambiadas, 0, 0),
            # Un pago agregado a mano cuyo recibo ya llego se contaria dos veces.
            ("Pagos que agregaste con fecha que ya tiene recibo (¿doble?)",
             '=COUNTIFS(an_ManFecha,"<="&MAX(tblAnRec[Fecha pago]))', 0, 0),
            ("Colegiaturas sin alumno: se restan sin tope por nivel",
             '=SUMIFS(tblAnDed[Se deduce],tblAnDed[Rubro],"COL",'
             'tblAnDed[CURP alumno],"")+SUMIFS(an_OtrasImp,an_OtrasRub,"COL")',
             0, 0),
        ]
        if "TasaRetInt" in self.par.topes:
            ini, fin = self.int_rango
            capturas = f"'{CAPTURAS}'!"
            dias = "+".join(
                f"N({capturas}B{i})*IF({capturas}C{i}=\"\",365,{capturas}C{i})"
                for i in range(ini, fin + 1))
            esperado = f"=({dias})/365*an_TasaRetInt"
            # Sin saldo capturado no hay contra que comparar.
            capital = f"SUM({capturas}B{ini}:B{fin})"
            esperado = f"=IF({capital}=0,an_IntISR,{esperado[1:]})"
            controles.append(("Retención de intereses contra la esperada (±15 %)",
                              "=an_IntISR", esperado, "15%"))
        controles.append(("Pagos por separación (falta cálculo del art. 95)",
                          "=an_SepPagado", 0, 0))
        integridad = anual_exporter_pendientes.control_integridad(self)
        if integridad:
            controles.append(integridad)
        fila = cab
        for texto, valor, esperado, tolerancia in controles:
            fila += 1
            est.celda(ws, f"B{fila}", texto)
            est.celda(ws, f"C{fila}", valor, est.DINERO)
            est.celda(ws, f"D{fila}", esperado, est.DINERO)
            est.celda(ws, f"E{fila}", f"=C{fila}-D{fila}", est.DINERO)
            limite = (f"ABS(D{fila})*0.15+1" if tolerancia == "15%"
                      else str(tolerancia + 0.005))
            extra = (f'IF(D{fila}=0,"OK",' if tolerancia == "15%" else "")
            cierre = ")" if extra else ""
            est.celda(ws, f"F{fila}", f'={extra}IF(ABS(E{fila})<={limite},"OK",'
                      f'"Revisar"){cierre}', bold=True)
        for texto, color in (("OK", _VERDE_CF), ("Revisar", _AMBAR_CF)):
            ws.conditional_formatting.add(f"F{cab + 1}:F{fila}", FormulaRule(
                formula=[f'F{cab + 1}="{texto}"'],
                fill=est.PatternFill("solid", bgColor=color)))
        fila += 1
        est.celda(ws, f"B{fila}", "Controles por revisar", bold=True)
        est.celda(ws, f"F{fila}", f'=COUNTIF(F{cab + 1}:F{fila - 1},"Revisar")',
                  "0", bold=True)
        self.nombrar("an_nRevisar", ws, "F", fila)
        return fila

    def _avisos(self, ws, inicio):
        est.etiqueta(ws, f"A{inicio}", "Avisos")
        fila = inicio
        for aviso in self.datos.avisos:
            fila += 1
            est.nota(ws, fila, aviso, "B", "H",
                     14 if len(aviso) < 110 else 28, "000000")
        # "Sin avisos" solo cuando de verdad no queda nada por decidir.
        fila += 1
        vacio = "" if self.datos.avisos else "Sin avisos."
        est.nota(ws, fila, '=IF(an_nPendientes>0,"Por decidir: "&an_nPendientes'
                 '&" (ver Anual Deducciones y Anual Capturas).",'
                 f'"{vacio}")', "B", "H", 14, "000000")
        fila += 1
        est.celda(ws, f"B{fila}", "Renglones por decidir")
        est.celda(ws, f"E{fila}", '=SUMPRODUCT((tblAnDed[Propuesta]="Revisar")*'
                  '(tblAnDed[¿Deducible?]="")*(tblAnDed[Importe a considerar]'
                  '="")*(tblAnDed[Estado SAT]<>"Cancelado"))+COUNTIFS('
                  'an_999Prop,"Revisar",an_999Dec,"")', "0")
        self.nombrar("an_nPendientes", ws, "E", fila)

    # ======================================================================
    # Anual PPR
    # ======================================================================
    def ppr(self):
        ws = self.hojas[PPR]
        anio = self.datos.ejercicio
        self.preparar_hoja(ws, "¿Cuánto aportar al plan personal de retiro?")
        est.anchos(ws, {"A": 30, "B": 17, "C": 17, "D": 17, "E": 10, "F": 17,
                        "G": 19, "H": 18, "I": 14, "J": 4, "K": 4, "L": 4,
                        "M": 26, "N": 16})
        est.etiqueta(ws, "A9", "A. Lo que quieres")
        for i, (clave, texto) in enumerate((
                ("an_Meta", "Devolución que quiero (0 = quedar en ceros)"),
                ("an_Plan", "Lo que pienso aportar al PPR"),
                ("an_Plan185", "Lo que pienso depositar (art. 185)"))):
            f = 10 + i
            est.celda(ws, f"A{f}", texto)
            ws[f"A{f}"].alignment = Alignment(wrap_text=True)
            est.entrada(ws, f"B{f}", self.valor(clave), est.DINERO)
            self.decimal_no_negativo(ws, f"B{f}")
            self.nombrar("anin_" + clave[3:], ws, "B", f)

        est.etiqueta(ws, "A14", "B. El cálculo al revés, paso por paso")
        est.encabezado(ws, 15, ("Paso", "Importe", "Qué es"))
        ws.merge_cells("C15:I15")
        pasos = (
            ("an_MetaOk", "Devolución que se puede pedir",
             "=MIN(N(anin_Meta),an_RetEfec)",
             "No puede pasar de lo que te retuvieron."),
            ("an_ISRObj", "ISR que debe resultar",
             "=MAX(0,an_Acred-an_MetaOk)",
             "Lo retenido menos la devolución que quieres."),
            ("an_kObj", "Renglón de la tarifa",
             "=MATCH(an_ISRObj,an_CF,1)", "El renglón donde cae ese impuesto."),
            ("an_BaseObj", "Base que produce ese ISR",
             "=IF(an_ISRObj<=0,0,ROUNDDOWN(MIN(INDEX(an_LS,an_kObj),INDEX(an_LI,"
             "an_kObj)+(an_ISRObj-INDEX(an_CF,an_kObj))/INDEX(an_PCT,an_kObj)),2))",
             "La tarifa anual, despejada."),
            ("an_Nec", "Cuánto hay que bajar la base",
             "=MAX(0,an_Base-an_BaseObj)",
             "Lo que falta deducir sobre lo que ya tienes."),
            ("an_EspPPR", "Espacio que queda en el PPR",
             "=MAX(0,MIN(an_TopePPR-an_DedPPR,an_Base))",
             "Tope del PPR menos lo ya aportado."),
            ("an_Esp185", "Espacio en el artículo 185",
             "=MAX(0,MIN(an_p185-an_Ded185,an_Base-an_EspPPR))",
             "Adicional al PPR."),
            ("an_RecPPR", "Aportar al PPR",
             "=MIN(ROUNDUP(an_Nec,0),an_EspPPR)", "Redondeado hacia arriba."),
            ("an_Rec185", "Depositar (art. 185)",
             "=MIN(ROUNDUP(MAX(0,an_Nec-an_RecPPR),0),an_Esp185)",
             "Solo lo que ya no cupo en el PPR."),
            ("an_Falta", "Lo que ni así se cubre",
             "=MAX(0,an_Nec-an_RecPPR-an_Rec185)",
             "Si es mayor que cero, la meta no se alcanza."),
            ("an_TopePPR_", "Tope del PPR",
             "=an_TopePPR", "El menor del porcentaje y el máximo en UMA."),
            ("an_TopePPRsue", "Tope contando solo el sueldo",
             "=MIN(an_pPPRpct*an_SueldoAcum,an_pPPRuma*an_UMAa)",
             "Sin riesgo de interpretación hasta este importe."),
        )
        regla_paso = {"an_EspPPR": "PPR_PCT", "an_Esp185": "A185_MAX",
                      "an_TopePPR_": "PPR_UMA", "an_TopePPRsue": "J_PPR_BASE",
                      "an_BaseObj": "ORDEN"}
        fila = 15
        for nombre, texto, formula, explica in pasos:
            fila += 1
            est.celda(ws, f"A{fila}", texto, bold=nombre.startswith("an_Rec"))
            est.celda(ws, f"B{fila}", formula,
                      "0" if nombre == "an_kObj" else est.DINERO,
                      bold=nombre.startswith("an_Rec"))
            est.celda(ws, f"C{fila}", explica, color=est.GRAY_TEXT)
            ws.merge_cells(f"C{fila}:G{fila}")
            if nombre in regla_paso:
                self.fundamento(ws, f"H{fila}", regla_paso[nombre])
            if not nombre.endswith("_"):
                self.nombrar(nombre, ws, "B", fila)
        est.bandas(ws, 16, fila, 1, 8)

        # Ayudas para "quedar en ceros" (meta 0), a la derecha.
        est.etiqueta(ws, "M14", "Ayuda: meta en ceros")
        for i, (texto, formula) in enumerate((
                ("Renglón", "=MATCH(an_Acred,an_CF,1)"),
                ("Base que produce ese ISR",
                 "=IF(an_Acred<=0,0,ROUNDDOWN(MIN(INDEX(an_LS,N15),INDEX(an_LI,"
                 "N15)+(an_Acred-INDEX(an_CF,N15))/INDEX(an_PCT,N15)),2))"),
                ("Cuánto bajar", "=MAX(0,an_Base-N16)"),
                ("PPR", "=MIN(ROUNDUP(N17,0),an_EspPPR)"),
                ("Art. 185", "=MIN(ROUNDUP(MAX(0,N17-N18),0),an_Esp185)"))):
            f = 15 + i
            est.celda(ws, f"M{f}", texto, color=est.GRAY_TEXT)
            est.celda(ws, f"N{f}", formula, "0" if i == 0 else est.DINERO,
                      color=est.GRAY_TEXT)

        # Escenarios
        inicio = fila + 2
        est.etiqueta(ws, f"A{inicio}", "C. Escenarios")
        cab = inicio + 1
        est.encabezado(ws, cab, (
            "Escenario", "Aportación PPR", "Art. 185", "Base", "Renglón", "ISR",
            "Resultado (+ pagar / − favor)", "Impuesto que te ahorras",
            "Ahorro por cada $100"))
        escenarios = (
            ("Sin aportar más", "=0", "=0"),
            ("Para quedar en ceros", "=N18", "=N19"),
            ("Para mi meta", "=an_RecPPR", "=an_Rec185"),
            ("Máximo PPR", "=an_EspPPR", "=0"),
            ("Máximo PPR + art. 185", "=an_EspPPR", "=an_Esp185"),
            ("Lo que pienso aportar", "=MIN(N(anin_Plan),an_EspPPR)",
             "=MIN(N(anin_Plan185),an_Esp185)"),
        )
        fila = cab
        for texto, ppr, s185 in escenarios:
            fila += 1
            self._fila_escenario(ws, fila, texto, ppr, s185)
        est.bandas(ws, cab + 1, fila, 1, 9)
        self.esc_fila = cab + 1
        maximo = cab + 4
        self.nombrar("an_ResMaxPPR", ws, "G", maximo)
        self.nombrar("an_ResMax185", ws, "G", cab + 5)
        ws.conditional_formatting.add(f"B11", FormulaRule(
            formula=["N($B$11)>an_EspPPR+0.005"],
            fill=est.PatternFill("solid", bgColor=_ROJO_CF)))
        est.celda(ws, "C11", '=IF(N(anin_Plan)>an_EspPPR+0.005,"Rebasa el tope: '
                  'solo se deducen "&' + _pesos("an_EspPPR") + ',"")',
                  color=est.DEEP_RED, bold=True)

        fila += 2
        est.celda(ws, f"A{fila}", "A favor con el máximo de PPR")
        est.celda(ws, f"B{fila}", "=MIN(MAX(0,-an_ResMaxPPR),an_RetEfec)",
                  est.DINERO)
        self.nombrar("an_FavorMaxPPR", ws, "B", fila)

        fila += 1
        est.celda(ws, f"A{fila}", "Recomendación", bold=True)
        ws[f"A{fila}"].alignment = Alignment(vertical="top")
        est.celda(ws, f"B{fila}", self._mensaje_ppr(), size=10, bold=True,
                  color=est.BLUE)
        ws[f"B{fila}"].alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(f"B{fila}:I{fila}")
        ws.row_dimensions[fila].height = 44
        self.nombrar("an_MsjPPR", ws, "B", fila)

        fila += 1
        notas = (
            '="Incertidumbre: por cada $10,000 más de interés real, el '
            'impuesto sube cerca de "&' + _pesos("10000*INDEX(an_PCT,an_k)")
            + '&". Si dudas del dato, pide como meta un colchón."',
            "Aportación voluntaria a la AFORE: para que se deduzca hay que "
            "avisar a la AFORE a más tardar el último día hábil del año (regla "
            "3.17.9 RMF).",
            "El art. 185 difiere el impuesto: al retirar, la aportación y sus "
            "rendimientos se acumulan completos (LISR 185).",
            "El dinero del PPR es para tu retiro: si lo sacas antes de los 65 "
            "años, paga impuesto.",
        )
        for texto in notas:
            fila += 1
            est.nota(ws, fila, texto, "A", "I", 26,
                     est.GRAY_TEXT)

        # Datos de la grafica
        fila += 2
        est.etiqueta(ws, f"A{fila}", "D. Resultado según lo que aportes al PPR "
                     "(negativo = a favor)")
        cab = fila + 1
        est.encabezado(ws, cab, ("Paso", "Aportación PPR", "Art. 185", "Base",
                                 "Renglón", "ISR", "Resultado"))
        for n in range(11):
            f = cab + 1 + n
            self._fila_escenario(ws, f, n, f"=an_EspPPR*{n}/10", "=0",
                                 ahorro=False)
        est.bandas(ws, cab + 1, cab + 11, 1, 7)
        self._grafica_ppr(ws, cab, cab + 14)
        self.pie_rombo(ws, cab + 32)

    def _fila_escenario(self, ws, f, texto, ppr, s185, ahorro=True):
        for col, v, formato in (
                ("A", texto, None), ("B", ppr, est.DINERO),
                ("C", s185, est.DINERO),
                ("D", f"=MAX(0,an_Base-B{f}-C{f})", est.DINERO),
                ("E", f"=IF(D{f}<0.01,1,MATCH(D{f},an_LI,1))", "0"),
                ("F", f"=IF(D{f}<0.01,0,ROUND((D{f}-INDEX(an_LI,E{f}))*"
                      f"INDEX(an_PCT,E{f})+INDEX(an_CF,E{f}),2))", est.DINERO),
                ("G", f"=F{f}-an_Acred", est.DINERO)):
            est.celda(ws, f"{col}{f}", v, formato)
        if ahorro:
            est.celda(ws, f"H{f}", f"=an_ISR-F{f}", est.DINERO)
            est.celda(ws, f"I{f}", f'=IF(B{f}+C{f}=0,"",H{f}/(B{f}+C{f})*100)',
                      est.DINERO)

    def _mensaje_ppr(self):
        meta = "N(anin_Meta)"
        if self.datos.modo == "cerrado":
            tope185 = "MAX(0,MIN(an_p185-an_Ded185,an_Base))"
            return (
                '=IF(an_Neto<=0,"El año ya cerró: no hay nada que aportar.",'
                f'"El PPR de "&an_Ejercicio&" ya no se puede aportar. Antes de '
                'presentar la declaración todavía puedes depositar hasta "&'
                + _pesos(f"MIN(ROUNDUP(an_Nec,0),{tope185})")
                + '&" en una cuenta del artículo 185.")')
        return (
            f"=IF(AND(an_Neto<=0,{meta}<=an_Favor),"
            'IF(an_EspPPR<=0,"No necesitas aportar para quedar en ceros y ya '
            'usaste todo el tope del PPR.",'
            '"No necesitas aportar para quedar en ceros. Si quieres una '
            'devolución mayor, puedes aportar hasta "&' + _pesos("an_EspPPR")
            + '&" a tu PPR y tu saldo a favor subiría a "&'
            + _pesos("an_FavorMaxPPR") + '&"."),'
            f"IF({meta}>an_RetEfec,"
            '"Esa devolución no es posible: lo máximo que te pueden regresar es '
            'lo que te retuvieron.",'
            "IF(an_Nec<=an_EspPPR,"
            '"Aporta "&' + _pesos("an_RecPPR")
            + '&" a tu PPR, acreditado a más tardar el 31 de diciembre de "&'
            'an_Ejercicio&" (envía el SPEI antes del 28), y "&'
            f'IF({meta}<=0,"quedas en ceros.",'
            '"recibes una devolución de "&' + _pesos(meta) + '&"."),'
            "IF(an_Nec<=an_EspPPR+an_Esp185,"
            '"El tope legal del PPR no alcanza. Aporta el máximo, "&'
            + _pesos("an_EspPPR") + '&", y además "&' + _pesos("an_Rec185")
            + '&" en una cuenta o seguro del artículo 185. Para esto último '
            'tienes hasta que presentes tu declaración, en abril de "&'
            '(an_Ejercicio+1)&".",'
            '"Con los topes de ley no se llega. Aportando el máximo al PPR ("&'
            + _pesos("an_EspPPR") + '&") y al artículo 185 ("&'
            + _pesos("an_Esp185") + '&") el resultado sería "&'
            'IF(an_ResMax185>0,"a pagar ","a favor ")&'
            + _pesos("ABS(an_ResMax185)") + '&"."))))')

    def _grafica_ppr(self, ws, cab, fila_ancla):
        grafica = ScatterChart()
        x = Reference(ws, min_col=2, min_row=cab + 1, max_row=cab + 11)
        y = Reference(ws, min_col=7, min_row=cab + 1, max_row=cab + 11)
        serie = Series(y, x, title="Resultado")
        serie.marker.symbol = "none"
        serie.smooth = False
        serie.graphicalProperties.line.solidFill = est.BLUE
        serie.graphicalProperties.line.width = 28575
        grafica.series.append(serie)
        grafica.legend = None
        grafica.x_axis.title = "Aportación adicional al PPR"
        grafica.y_axis.title = "+ pagar / − favor"
        _ejes(grafica)
        grafica.x_axis.tickLblPos = "low"
        grafica.x_axis.number_format = "$#,##0"
        grafica.x_axis.scaling.min = 0
        for eje in (grafica.x_axis, grafica.y_axis):
            eje.title.overlay = False
        grafica.width, grafica.height = 22, 8
        ws.add_chart(grafica, f"A{fila_ancla}")

    # ======================================================================
    # Anual (la hoja del cliente)
    # ======================================================================
    def resumen(self):
        ws = self.hojas[RESUMEN]
        datos, anio = self.datos, self.datos.ejercicio
        self.preparar_hoja(ws, '="Tu declaración anual "&an_Ejercicio')
        est.anchos(ws, {c: 12.5 for c in "ABCDEFGHIJK"})
        ws.column_dimensions["C"].width = ws.column_dimensions["F"].width = 9
        ws.column_dimensions["I"].width = 9
        est.celda(ws, "A8", f"{datos.nombre} · {datos.rfc}", size=11, bold=True)
        est.celda(ws, "A9", "Ejercicio cerrado" if datos.modo == "cerrado"
                  else f"Proyección al 31 de diciembre de {anio}",
                  color=est.GRAY_TEXT)
        est.celda(ws, "H9", "Datos al:", color=est.GRAY_TEXT)
        est.celda(ws, "I9", datos.fecha_corte, est.FECHA, color=est.GRAY_TEXT)

        # Veredicto
        veredicto = (
            '=IF(an_SepPagado>0,"Falta el cálculo por separación (art. 95)",'
            'IF(ABS(an_Neto)<1,"Quedas en ceros: ni pagas ni te devuelven",'
            'IF(an_Neto>0,"Te sale a PAGAR "&' + _pesos("an_CargoPeso")
            + ',"Tienes SALDO A FAVOR de "&' + _pesos("an_FavorPeso") + ")))")
        c = est.celda(ws, "A10", veredicto, size=20, bold=True,
                      color=est.CREAM)
        c.alignment = Alignment(horizontal="center", vertical="center",
                                wrap_text=True)
        ws.merge_cells("A10:K12")
        for formula, color in (("an_Neto>=1", est.DEEP_RED),
                               ("an_Neto<1", est.GREEN)):
            ws.conditional_formatting.add("A10:K12", FormulaRule(
                formula=[formula], fill=est.PatternFill("solid", bgColor=color)))
        sin_capital = (f"COUNT('{CAPTURAS}'!B{self.int_rango[0]}:G{self.int_rango[1]})"
                       f"+COUNT('{CAPTURAS}'!B{self.div_rango[0]}:C{self.div_rango[1]})")
        est.celda(ws, "A13", f'=IF({sin_capital}=0,"Ojo: no hay intereses ni '
                  'dividendos capturados. Si los tuviste, este resultado puede '
                  'cambiar (hoja Anual Capturas).","")', color=est.DEEP_RED,
                  bold=True)
        ws.merge_cells("A13:K13")

        # Tarjetas
        tarjetas = (
            ("A", "B", "Ganaste", "=an_IngTotal",
             '="de eso, "&' + _pesos("an_Exento") + '&" no paga impuesto"'),
            ("D", "E", "Gastos facturados", "=an_GastoFact",
             '="sirven para tu declaración "&'
             + _pesos("an_DedPers+an_Ded185")),
            ("G", "H", "Impuesto del año", "=an_ISR",
             '="sobre una base de "&' + _pesos("an_Base")),
            ("J", "K", "Ya te retuvieron", "=an_Acred",
             '="incluye "&' + _pesos("SUM(an_EvISRusado)+SUM(an_ManISR)")
             + '&" de pagos que faltan"'),
        )
        linea = Side(style="medium", color=est.BLUE)
        for c1, c2, texto, valor, explica in tarjetas:
            for fila, v, formato, fuente in (
                    (14, texto, None, dict(size=10, bold=True, color=est.BLUE)),
                    (15, valor, est.DINERO_ENTERO, dict(size=16, bold=True)),
                    (16, explica, None, dict(size=8, color=est.GRAY_TEXT))):
                celda = est.celda(ws, f"{c1}{fila}", v, formato, **fuente)
                celda.alignment = Alignment(horizontal="center",
                                            vertical="top", wrap_text=True)
                ws.merge_cells(f"{c1}{fila}:{c2}{fila + (1 if fila == 16 else 0)}")
            for col in (c1, c2):
                ws[f"{col}14"].border = Border(top=linea)
        ws.row_dimensions[15].height = 24

        # Recomendacion
        c = est.celda(ws, "A19", "=an_MsjPPR", size=12, bold=True,
                      color=est.BLUE)
        c.alignment = Alignment(wrap_text=True, vertical="center",
                                horizontal="center")
        ws.merge_cells("A19:K21")
        for fila in (19, 20, 21):
            ws.row_dimensions[fila].height = 20
        est.nota(ws, 22, "El dinero del PPR es para tu retiro: si lo sacas antes "
                 "de los 65 años, paga impuesto.", alto=14,
                 color=est.GRAY_TEXT)
        est.nota(ws, 23, '="Además del PPR puedes depositar hasta "&'
                 + _pesos("an_Esp185") + '&" en una cuenta o seguro del art. '
                 '185, hasta antes de presentar tu declaración."', alto=14,
                 color="000000")
        fechas = (f"Fechas: PPR, a más tardar el 31 de diciembre de {anio}. "
                  f"Declaración anual y depósito del art. 185: abril de {anio + 1}.")
        est.nota(ws, 24, fechas, alto=14, color="000000")

        # Graficas
        est.etiqueta(ws, "A26", "Impuesto contra lo ya retenido")
        est.etiqueta(ws, "G26", "Tus sueldos por mes")
        self._grafica_isr(ws, "A27")
        self._grafica_meses(ws, "G27")

        # Como se llego
        est.etiqueta(ws, "A44", "Cómo se llegó al número")
        lineas = (
            ("Ingresos acumulables", "=an_Acum"),
            ("(−) Deducciones", "=an_DedPers+an_Ded185"),
            ("(=) Base gravable", "=an_Base"),
            ("ISR del año", "=an_ISR"),
            ("(−) Ya retenido y acreditable", "=an_Acred"),
            ("(=) A pagar (+) o a favor (−)", "=an_Neto"),
        )
        for i, (texto, formula) in enumerate(lineas):
            f = 45 + i
            est.celda(ws, f"A{f}", texto, bold=i == 5)
            est.celda(ws, f"E{f}", formula, est.DINERO, color=est.LINK_GREEN,
                      bold=i == 5)
        est.bandas(ws, 45, 50, 1, 6)

        # Botones
        botones = (("A", "B", "Cuánto aportar al PPR", PPR),
                   ("D", "E", "Ver el cálculo", CALCULO),
                   ("G", "H", "Ver mis deducciones", DEDUCCIONES),
                   ("J", "K", "Ver mis ingresos", INGRESOS))
        for c1, c2, texto, hoja in botones:
            c = ws[f"{c1}52"]
            c.value = texto
            c.font = est.font(10, True, est.CREAM)
            c.alignment = Alignment(horizontal="center", vertical="center",
                                    wrap_text=True)
            for col in (c1, c2):
                for fila in (52, 53):
                    ws[f"{col}{fila}"].fill = est.relleno(est.BLUE)
            est.enlace(c, hoja)
            ws.merge_cells(f"{c1}52:{c2}53")
        for fila in (52, 53):
            ws.row_dimensions[fila].height = 18

        # En que se basa
        est.etiqueta(ws, "A55", "En qué se basa")
        razonadas = sum(1 for r in anual_reglas.reglas_del(self.datos.ejercicio)
                        if r.estatus != anual_reglas.VERIFICADO)
        bases = (
            f'="Recibos de nómina timbrados en {anio}: "&COUNTIFS('
            f'tblAnRec[Cuenta],"Sí")&". Pagos estimados: {len(datos.eventos)}."',
            '="Deducciones por revisar: "&' + _pesos("an_PorRevisar")
            + '&" (no suman hasta que se contesten)."',
            '=IF(an_nRevisar>0,"Controles por revisar en Anual Cálculo: "'
            '&an_nRevisar,IF(an_nPendientes>0,"Quedan "&an_nPendientes&'
            '" renglones por decidir.","Controles: todo cuadra."))',
            f"Cifras y leyes: {self.par.origen}.",
        )
        for i, texto in enumerate(bases):
            est.nota(ws, 56 + i, texto, alto=14, color="000000")
        c = est.celda(ws, "A60", f"{razonadas} puntos son lectura razonada o "
                      "dato sin verificar, no criterio publicado. Ver "
                      "fundamentos.", color=est.BLUE, underline="single")
        est.enlace(c, FUNDAMENTOS)
        ws.merge_cells("A60:K60")
        est.nota(ws, 61, "Proyección con los datos disponibles; no es la "
                 "declaración presentada ni sustituye su revisión.", alto=14,
                 color=est.GRAY_TEXT)
        ws.print_area = "A1:K61"

    def _grafica_isr(self, ws, ancla):
        origen = self.hojas[CALCULO]
        f = self.grafica_fila
        grafica = BarChart()
        grafica.type = "bar"
        grafica.add_data(Reference(origen, min_col=5, min_row=f, max_row=f + 1),
                         titles_from_data=False)
        grafica.set_categories(Reference(origen, min_col=2, min_row=f,
                                         max_row=f + 1))
        serie = grafica.series[0]
        for indice, color in enumerate((est.BLUE, est.GREEN)):
            punto = DataPoint(idx=indice)
            punto.graphicalProperties.solidFill = color
            serie.dPt.append(punto)
        grafica.dataLabels = DataLabelList()
        grafica.dataLabels.showVal = True
        grafica.dataLabels.position = "inEnd"
        grafica.dataLabels.txPr = _texto_etiqueta("FFFFFF")
        for atributo in ("showSerName", "showCatName", "showLegendKey",
                         "showPercent"):
            setattr(grafica.dataLabels, atributo, False)
        grafica.dataLabels.numFmt = "$#,##0"
        grafica.legend = None
        grafica.gapWidth = 60
        _ejes(grafica)
        grafica.y_axis.majorGridlines = None
        grafica.y_axis.delete = True
        grafica.y_axis.scaling.min = 0
        grafica.x_axis.scaling.orientation = "maxMin"
        grafica.width, grafica.height = 10.5, 7
        ws.add_chart(grafica, ancla)

    def _grafica_meses(self, ws, ancla):
        origen = self.hojas[INGRESOS]
        f = self.meses_fila
        grafica = BarChart()
        grafica.type, grafica.grouping, grafica.overlap = "col", "stacked", 100
        datos = Reference(origen, min_col=2, max_col=4, min_row=f, max_row=f + 12)
        grafica.add_data(datos, titles_from_data=True)
        grafica.set_categories(Reference(origen, min_col=1, min_row=f + 1,
                                         max_row=f + 12))
        for serie, color in zip(grafica.series, (est.GREEN, est.TAN, est.BLUE)):
            serie.graphicalProperties.solidFill = color
        grafica.legend.position = "t"
        grafica.legend.overlay = False
        grafica.gapWidth = 40
        _ejes(grafica)
        grafica.y_axis.number_format = '$#,##0,"k"'
        grafica.width, grafica.height = 11.5, 7
        ws.add_chart(grafica, ancla)


def _ejes(grafica):
    """openpyxl 3.1: sin `delete = False` los ejes no se ven."""
    from openpyxl.chart.axis import ChartLines
    from openpyxl.chart.shapes import GraphicalProperties
    from openpyxl.drawing.line import LineProperties

    grafica.x_axis.delete = False
    grafica.y_axis.delete = False
    lineas = ChartLines()
    lineas.spPr = GraphicalProperties(ln=LineProperties(solidFill="D9D9D9"))
    grafica.x_axis.majorGridlines = None
    grafica.y_axis.majorGridlines = lineas
    grafica.y_axis.number_format = "$#,##0"


def _texto_etiqueta(color):
    """Letra de las etiquetas de datos de una grafica."""
    from openpyxl.chart.text import RichText
    from openpyxl.drawing.text import (CharacterProperties, Paragraph,
                                       ParagraphProperties)
    letra = CharacterProperties(sz=1000, b=True, solidFill=color)
    return RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=letra),
                                 endParaRPr=letra)])


def _como_fecha(valor):
    """Las capturas guardadas en JSON traen la fecha como texto ISO."""
    import datetime as _dt
    if isinstance(valor, str) and valor:
        try:
            return _dt.date.fromisoformat(valor[:10])
        except ValueError:
            return valor
    return valor or None
