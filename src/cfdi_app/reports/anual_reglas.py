# --- cfdi_app/reports/anual_reglas.py ---
"""Catalogo de reglas de la declaracion anual de personas fisicas.

Cada regla dice DE DONDE sale: ordenamiento, articulo, fraccion y una frase
"ancla" que debe aparecer UNA sola vez en el texto de ese articulo en
leyes-mx. La cifra NO se escribe aqui: se toma del grupo capturado por el
ancla (anual_fuentes). Asi, si la ley cambia la frase, el libro lo avisa en
vez de seguir usando un numero viejo.

Las UNICAS cifras escritas aqui son las de `MANUALES`, porque leyes-mx no
las ancla (decreto de colegiaturas y la tasa de retencion de cada LIF).
Lo que cambia con el año va por ejercicio: aqui y en anual_subsidio.
"""
from dataclasses import dataclass

# Fecha hasta la que una persona reviso los decretos de dof\ (ver
# anual_fuentes: los posteriores se listan en "Decretos posteriores").
REVISADO_HASTA = "2026-12-22"

VERIFICADO = "Verificado"
RAZONADA = "Lectura razonada"
SIN_VERIFICAR = "Sin verificar"

_URL_LISR = "https://www.diputados.gob.mx/LeyesBiblio/pdf/LISR.pdf"
_URL_RLISR = "https://www.diputados.gob.mx/LeyesBiblio/regley/Reg_LISR_060516.pdf"
_URL_CFF = "https://www.diputados.gob.mx/LeyesBiblio/pdf/CFF.pdf"
_URL_CPEUM = "https://www.diputados.gob.mx/LeyesBiblio/pdf/CPEUM.pdf"
_URL_UMA = "https://sidof.segob.gob.mx/notas/docFuente/5468187"
_URL_COL = "https://dof.gob.mx/nota_detalle_popup.php?codigo=5328028"
_URL_LIF = "https://dof.gob.mx/nota_detalle_popup.php?codigo=5772357"
_URL_LIF_2025 = ("https://dof.gob.mx/nota_detalle.php?codigo=5745785"
                 "&fecha=19/12/2024")
_URL_LIF_2027 = ("https://dof.gob.mx/nota_detalle.php?codigo=5803757"
                 "&fecha=13/11/2026")
_URL_DEDUC = "https://sat.gob.mx/minisitio/DeduccionesPersonales/index.html"

ARCHIVO_LISR = "leyes/LISR.md"
ARCHIVO_RLISR = "reglamentos/Reg_LISR.md"
ARCHIVO_CFF = "leyes/CFF.md"

_URL_POR_NORMA = {"LISR": _URL_LISR, "RLISR": _URL_RLISR, "CFF": _URL_CFF,
                  "CPEUM": _URL_CPEUM}


@dataclass(frozen=True)
class Regla:
    clave: str
    tema: str
    llano: str            # la regla en espanol llano (una frase)
    norma: str
    articulo: str
    fraccion: str = ""
    archivo: str = ""     # vacio = sin texto que anclar
    ancla: str = ""       # regex; grupo 1 = la cifra
    lectura: str = "texto"   # texto | numero | pct | palabra | uno | monto
    estatus: str = VERIFICADO
    nota: str = ""        # obligatoria si no es Verificado
    url: str = ""

    @property
    def enlace(self):
        return self.url or _URL_POR_NORMA.get(self.norma, "")

    @property
    def cita(self):
        """'LISR 151-V'."""
        base = f"{self.norma} {self.articulo}".strip()
        return f"{base}-{self.fraccion}" if self.fraccion else base


def _lisr(clave, tema, llano, articulo, fraccion="", ancla="", lectura="texto",
          **extra):
    return Regla(clave, tema, llano, "LISR", articulo, fraccion,
                 ARCHIVO_LISR if ancla else "", ancla, lectura, **extra)


def _rlisr(clave, tema, llano, articulo, ancla="", lectura="texto", **extra):
    return Regla(clave, tema, llano, "RLISR", articulo, "",
                 ARCHIVO_RLISR if ancla else "", ancla, lectura, **extra)


_AREA = r"salario mínimo general del área geográfica del"

REGLAS = (
    # --- Orden del calculo y obligacion ------------------------------------
    _lisr("ORDEN", "Orden del cálculo",
          "Al total de ingresos acumulables se le restan las deducciones "
          "personales y al resultado se le aplica la tarifa anual.", "152",
          ancla=r"Las personas físicas calcularán el impuesto del ejercicio sumando"),
    _lisr("ACREDITA", "Lo que se resta del impuesto",
          "Contra el impuesto anual se acreditan los pagos provisionales y "
          "las retenciones del año.", "152",
          ancla=r"El importe de los pagos provisionales efectuados durante el año de calendario"),
    _lisr("EFECTIVO", "Cuándo cuenta un ingreso",
          "El sueldo se acumula cuando se cobra, no cuando se trabaja.", "94",
          ancla=r"hasta el año de calendario en que sean cobrados"),
    _lisr("DECLARA_400", "Obligación de declarar",
          "Debe presentar declaración quien cobra sueldos por más de este "
          "importe en el año.", "98", "III",
          ancla=r"que excedan de \$([\d,]+\.\d\d)", lectura="monto"),
    _lisr("INFORMA_500", "Ingresos exentos que se informan",
          "Con ingresos totales arriba de este importe se declaran también "
          "los exentos (viáticos, venta de casa, herencias, premios).", "150",
          ancla=r"superiores a \$([\d,]+\.\d\d) deberán declarar la totalidad",
          lectura="monto"),
    Regla("REDONDEO", "Redondeo",
          "Para pagar, de 1 a 50 centavos se baja al peso y de 51 a 99 se "
          "sube.", "CFF", "20", "", ARCHIVO_CFF,
          r"cantidades que incluyan de 1 hasta 50 centavos"),

    # --- Exentos de nomina --------------------------------------------------
    _lisr("AGUI_DIAS", "Aguinaldo exento",
          "El aguinaldo está exento hasta este número de días de UMA al año.",
          "93", "XIV",
          ancla=_AREA + r" trabajador elevado a (\d+) días, cuando dichas gratificaciones",
          lectura="numero"),
    _lisr("PV_PTU_DIAS", "PTU y prima vacacional exentas",
          "La PTU y la prima vacacional están exentas hasta este número de "
          "días de UMA por cada una.", "93", "XIV",
          ancla=r"hasta por el equivalente a (\d+) días de " + _AREA
          + r" trabajador, por cada uno de los conceptos", lectura="numero"),
    _lisr("PD_UMA", "Prima dominical exenta",
          "La prima dominical está exenta hasta una UMA por domingo "
          "trabajado.", "93", "XIV",
          ancla=r"primas dominicales hasta por el equivalente de (un) " + _AREA
          + r" trabajador por cada domingo", lectura="palabra"),
    _lisr("SEP_DIAS", "Pagos por separación exentos",
          "Prima de antigüedad, retiro e indemnización están exentos hasta "
          "este número de UMA por año de servicio.", "93", "XIII",
          ancla=r"hasta por el equivalente a (noventa) veces el " + _AREA
          + r" contribuyente por cada año de servicio", lectura="palabra"),
    _lisr("PS_VECES", "Previsión social: cuándo se limita",
          "Si sueldo más previsión social exenta pasa de este número de UMA "
          "anuales, la exención de previsión social se limita.", "93",
          ancla=r"monto de la exención exceda de una cantidad equivalente a (siete) veces",
          lectura="palabra"),
    _lisr("PS_PISO", "Previsión social: exención limitada",
          "Limitada, la previsión social exenta es de una UMA anual.", "93",
          ancla=r"un monto hasta de (un) " + _AREA
          + r" contribuyente, elevado al año", lectura="palabra"),
    _lisr("FA_VECES", "Fondo y caja de ahorro",
          "Exentos si cumplen los requisitos; la aportación del patrón no "
          "puede pasar de este número de UMA anuales.", "27", "XI",
          ancla=r"exceda del monto equivalente de ([\d.]+) veces el salario mínimo general elevado al año",
          lectura="numero"),

    # --- Intereses y dividendos ---------------------------------------------
    _lisr("INTERES_REAL", "Interés real",
          "Solo se acumula el interés que excede a la inflación.", "134",
          ancla=r"Se considera interés real, el monto en el que los intereses excedan al ajuste por inflación"),
    _lisr("PERD_SUELDO", "Pérdida por intereses",
          "Una pérdida por intereses nunca se resta del sueldo.", "134",
          ancla=r"excepto de aquéllos a que se refieren los Capítulos I y II"),
    _lisr("PERD_ANIOS", "Pérdidas de años anteriores",
          "Lo no aplicado se puede usar en este número de ejercicios "
          "siguientes, actualizado.", "134",
          ancla=r"en los (cinco) ejercicios siguientes hasta agotarla",
          lectura="palabra"),
    _lisr("DIV_FACTOR", "Dividendos: cuánto se acumula",
          "El dividendo se acumula con el ISR que pagó la sociedad "
          "(dividendo por este factor).", "140",
          ancla=r"por el factor de (\d\.\d{4})", lectura="numero"),
    _lisr("TASA_PM", "Dividendos: cuánto se acredita",
          "Se acredita el ISR de la sociedad, calculado con la tasa de las "
          "personas morales.", "9",
          ancla=r"aplicando al resultado fiscal obtenido en el ejercicio la tasa del (\d+)%",
          lectura="pct"),

    # --- Deducciones personales ---------------------------------------------
    _lisr("MEDIO_PAGO", "Médicos: forma de pago",
          "Gastos médicos, dentales y hospitalarios: nunca en efectivo.",
          "151", "I",
          ancla=r"Los pagos por honorarios médicos, dentales"),
    _lisr("DISCAPACIDAD", "Incapacidad o discapacidad",
          "Con certificado oficial, estos gastos no tienen tope global.",
          "151", "I",
          ancla=r"Lo dispuesto en este párrafo no estará sujeto al límite establecido en el último párrafo"),
    _rlisr("MEDICINAS", "Medicinas",
           "Las medicinas solo se deducen dentro de la factura de un "
           "hospital; la farmacia no.", "264",
           ancla=r"medicinas que se incluyan en los documentos que expidan las instituciones hospitalarias"),
    _rlisr("LENTES", "Lentes graduados",
           "Lentes graduados hasta este importe por persona al año.", "264",
           ancla=r"lentes ópticos graduados para corregir defectos visuales, hasta por un monto de \$([\d,]+\.\d\d)",
           lectura="monto"),
    _lisr("FUN_UMA", "Funerales", "Funerales hasta una UMA anual.", "151", "II",
          ancla=r"gastos de funerales en la parte en que no excedan del salario mínimo general",
          lectura="uno"),
    _lisr("DON_PCT", "Donativos",
          "Donativos hasta este porcentaje de los ingresos acumulables del "
          "año anterior.", "151", "III",
          ancla=r"hasta por una cantidad que no exceda del (\d+)% de los ingresos acumulables que sirvan de base",
          lectura="pct"),
    _lisr("HIPOTECA", "Intereses hipotecarios",
          "Se deducen los intereses reales del crédito de casa habitación.",
          "151", "IV",
          ancla=r"Los intereses reales efectivamente pagados en el ejercicio por créditos hipotecarios"),
    _lisr("PPR_PCT", "Plan personal de retiro: porcentaje",
          "Aportaciones a retiro hasta este porcentaje de los ingresos "
          "acumulables del año.", "151", "V",
          ancla=r"será de hasta el (\d+)% de los ingresos acumulables del contribuyente en el ejercicio",
          lectura="pct"),
    _lisr("PPR_UMA", "Plan personal de retiro: máximo",
          "Sin exceder este número de UMA anuales. Está fuera del tope "
          "global.", "151", "V",
          ancla=r"sin que dichas aportaciones excedan del equivalente a (cinco) salarios mínimos generales",
          lectura="palabra"),
    _lisr("PPR_PLAZO", "Plan personal de retiro: fecha límite",
          "Cuenta solo lo aportado dentro del año; no hay opción de aplicar "
          "depósitos del año siguiente.", "151", "V",
          ancla=r"será de hasta el \d+% de los ingresos acumulables del contribuyente en el ejercicio"),
    _lisr("GMM", "Seguro de gastos médicos",
          "Las primas de seguro de gastos médicos son deducibles.", "151",
          "VI", ancla=r"Las primas por seguros de gastos médicos"),
    _lisr("GLOB_UMA", "Tope global: en UMA",
          "La suma de deducciones personales no puede pasar de este número "
          "de UMA anuales…", "151",
          ancla=r"cantidad que resulte menor entre (cinco) veces el valor anual de la Unidad de Medida",
          lectura="palabra"),
    _lisr("GLOB_PCT", "Tope global: porcentaje",
          "…ni de este porcentaje del total de ingresos, incluidos los "
          "exentos; rige el menor. Los donativos entran al tope.", "151",
          ancla=r"o del (\d+)% del total de los ingresos del contribuyente, incluyendo aquéllos",
          lectura="pct"),
    _lisr("A185_MAX", "Cuentas del artículo 185",
          "Depósitos en cuentas o seguros de retiro del art. 185 hasta este "
          "importe, además del PPR.", "185", "I",
          ancla=r"del equivalente a \$([\d,]+\.\d\d), considerando todos los conceptos",
          lectura="monto"),
    _lisr("A185_PLAZO", "Artículo 185: fecha límite",
          "El depósito puede hacerse hasta antes de presentar la declaración "
          "del año.", "185",
          ancla=r"cuando se efectúen antes de que se presente la declaración respectiva"),
    _lisr("A185_RETIRO", "Artículo 185: al retirar",
          "Lo retirado (aportación y rendimientos) se acumula y paga "
          "impuesto.", "185",
          ancla=r"estará obligado a acumular a sus ingresos, los retiros que efectúe"),

    # --- Lecturas razonadas (no hay frase de ley que lo diga) ---------------
    Regla("J_UMA_ANUAL", "UMA de los topes anuales",
          "Los topes en veces UMA usan la UMA vigente desde febrero del "
          "propio ejercicio.", "CPEUM", "Transitorio 3º (DOF 27-01-2016)",
          estatus=RAZONADA,
          nota="Donde la ley dice salario mínimo se lee UMA; qué UMA anual "
               "usar es práctica del SAT en 2025, sin texto para 2026."),
    Regla("J_UMA_FECHA", "UMA de los exentos",
          "Los exentos de nómina se miden con la UMA vigente desde febrero.",
          "Ley de la UMA", "3 y 5", estatus=RAZONADA, url=_URL_UMA,
          nota="Para pagos de enero aplicaría la UMA del año anterior."),
    Regla("J_EXENTO_CFDI", "Punto de partida de los exentos",
          "Se parte del importe exento del recibo y solo se corrige el "
          "exceso.", "LISR", "93", estatus=RAZONADA, url=_URL_LISR,
          nota="El SAT precarga la declaración con los recibos; si el patrón "
               "eximió de menos, lo correcto es que sustituya el recibo."),
    Regla("J_PS_CLAVES", "Qué es previsión social",
          "Ayuda de habitación, transporte y similares (claves 014, 047, "
          "048) se tratan como previsión social.", "LISR", "93", "VIII",
          estatus=RAZONADA, url=_URL_LISR, nota="Por analogía."),
    Regla("J_PPR_BASE", "Base del 10 % del PPR",
          "El interés real y el dividendo acumulado cuentan para el 10 %.",
          "LISR", "151", "V", estatus=RAZONADA, url=_URL_LISR,
          nota="Sin criterio publicado. Quien no aporte más que el 10 % de "
               "su sueldo gravado no corre riesgo en este punto."),
    Regla("J_PERDIDA", "Contra qué se aplica la pérdida",
          "La pérdida arrastrada solo se resta de intereses y dividendos.",
          "LISR", "134", estatus=RAZONADA, url=_URL_LISR,
          nota="La ley conserva el mismo límite al arrastrarla; sin criterio "
               "publicado."),
    Regla("J_GMM_PAGO", "Seguro médico: forma de pago",
          "La prima de gastos médicos se pide pagada por medio bancario.",
          "LISR", "151", "VI", estatus=RAZONADA, url=_URL_DEDUC,
          nota="La ley no lo dice para la fracción VI; el SAT sí lo pide."),
    Regla("J_GMM_CONCEPTO", "Seguro médico: solo la prima",
          "Los recargos y derechos de póliza no son prima; el IVA sigue a su "
          "concepto.", "LISR", "151", "VI", estatus=RAZONADA, url=_URL_DEDUC,
          nota="La ley habla de primas; no menciona recargos, derechos ni IVA."),
    Regla("J_NC", "Notas de crédito",
          "Lo que se recupera de un gasto no se deduce.", "LISR", "151",
          estatus=RAZONADA, url=_URL_LISR,
          nota="La ley lo dice para las fracciones I y II; en las demás se "
               "aplica igual por analogía."),
    Regla("J_999", "Otros pagos clave 999",
          "Nada se acumula solo: depende de qué sea cada pago.", "LISR", "94",
          estatus=RAZONADA, url=_URL_LISR,
          nota="LISR 94 y 90 hablan de salarios e ingresos de cualquier tipo; "
               "la guía de nómina dice que la clave 999 no es sueldo."),
    Regla("J_SUBSIDIO", "Subsidio para el empleo en la anual",
          "Lo que dicen los comprobantes se acredita sin exceder el impuesto.",
          "Decreto", "DOF 01-05-2024", estatus=VERIFICADO,
          url="https://dof.gob.mx/nota_detalle.php?codigo=5725287&fecha=01/05/2024"),
    Regla("J_185_DECL", "Artículo 185: un solo límite por declaración",
          "No se suman dos años de depósitos en una misma declaración.",
          "LISR", "185", "I", estatus=RAZONADA, url=_URL_LISR,
          nota="La ley limita por año de calendario y no es clara."),

    # --- Sin verificar ------------------------------------------------------
    Regla("V_PPR_CORTE", "Fecha de corte de cada institución",
          "Cada institución fija hasta cuándo recibe aportaciones del año.",
          "Contrato", "PPR", estatus=SIN_VERIFICAR,
          nota="Preguntar a la institución y pedir constancia de la fecha de "
               "aplicación."),
    Regla("V_COL_DIC", "Topes de colegiaturas",
          "No se encontró decreto que cambie los topes, sin confirmarlo.",
          "Decreto", "DOF 26-12-2013", estatus=SIN_VERIFICAR, url=_URL_COL,
          nota="Revisar antes de presentar."),
)


@dataclass(frozen=True)
class Manual:
    """Cifra sin texto en leyes-mx. `ejercicios` None = aplica a todos."""
    clave: str
    tema: str
    llano: str
    valor: float
    unidad: str
    norma: str
    articulo: str
    url: str
    ejercicios: tuple = ()
    estatus: str = VERIFICADO
    nota: str = "Captura manual: leyes-mx no tiene este texto."

    @property
    def cita(self):
        return f"{self.norma} {self.articulo}".strip()


def _colegiatura(clave, nivel, valor):
    return Manual(clave, f"Colegiatura: {nivel}",
                  f"Tope anual por alumno de {nivel}.", valor, "pesos",
                  "Decreto 26-12-2013", "1.10", _URL_COL)


def _retencion(ejercicio, tasa, articulo, url):
    """Cada Ley de Ingresos fija su propia tasa: una cifra por ejercicio."""
    return Manual(f"TASA_RET_INT_{ejercicio}", "Retención sobre intereses",
                  "Tasa anual de retención sobre el capital que genera "
                  "intereses.", tasa, "tasa", f"LIF {ejercicio}", articulo,
                  url, ejercicios=(ejercicio,))


MANUALES = (
    _colegiatura("COL_PREESCOLAR", "preescolar", 14200.00),
    _colegiatura("COL_PRIMARIA", "primaria", 12900.00),
    _colegiatura("COL_SECUNDARIA", "secundaria", 19900.00),
    _colegiatura("COL_TECNICO", "profesional técnico", 17100.00),
    _colegiatura("COL_BACHILLERATO", "bachillerato", 24500.00),
    _retencion(2025, 0.005, "21", _URL_LIF_2025),
    _retencion(2026, 0.009, "24", _URL_LIF),
    _retencion(2027, 0.0068, "24", _URL_LIF_2027),
)

# Claves SAT de TipoPercepcion -> grupo de exencion.
GRUPOS_PERCEPCION = {
    "002": "AG", "003": "PTU", "021": "PV", "020": "PD",
    "022": "SEP", "023": "SEP", "025": "SEP",
    "005": "FA", "006": "FA",
    "010": "PRE", "049": "PRE",
    "014": "PS", "015": "PS", "029": "PS", "030": "PS", "031": "PS",
    "032": "PS", "033": "PS", "034": "PS", "035": "PS", "036": "PS",
    "047": "PS", "048": "PS",
    "004": "LIB", "011": "LIB", "012": "LIB", "026": "LIB", "027": "LIB",
    "050": "LIB",
}

NOMBRES_GRUPO = {
    "AG": "Aguinaldo", "PTU": "PTU", "PV": "Prima vacacional",
    "PD": "Prima dominical", "SEP": "Pagos por separación",
    "FA": "Fondo y caja de ahorro", "PRE": "Puntualidad y asistencia",
    "PS": "Previsión social (vales y similares)",
    "LIB": "Exentos sin tope (reembolsos, seguros)", "OT": "Otros conceptos",
}

# --- Reglas que cambian con el ejercicio ------------------------------------
# El impuesto se calcula con las reglas del ejercicio; la PRESENTACION (en
# abril del año siguiente) sigue la miscelanea de ese año siguiente.
MISCELANEAS = {
    2026: "https://dof.gob.mx/nota_detalle.php?codigo=5777217&fecha=28/12/2025",
    2027: "https://dof.gob.mx/nota_detalle.php?codigo=5809324&fecha=29/12/2026",
}


def regla_tramite(ejercicio):
    """Con que miscelanea se presenta la declaracion de `ejercicio`."""
    anio = ejercicio + 1
    url = MISCELANEAS.get(anio)
    if url is None:
        return Regla("RMF_TRAMITE", "Reglas para presentar la declaración",
                     f"La miscelánea {anio} aún no se publica.", "RMF",
                     str(anio), estatus=SIN_VERIFICAR, url=_URL_DEDUC,
                     nota="Revisar devolución automática, parcialidades y PPR "
                          "antes de presentar.")
    return Regla("RMF_TRAMITE", "Reglas para presentar la declaración",
                 f"El impuesto se calcula con las reglas de {ejercicio}; la "
                 f"presentación sigue la RMF {anio}.", "RMF", str(anio),
                 url=url,
                 nota="Saldos a favor: regla 2.3.2. Pago en parcialidades: "
                      "regla 3.17.3.")


def reglas_del(ejercicio):
    """Las reglas fijas mas las que dependen del ejercicio."""
    return REGLAS + (regla_tramite(ejercicio),)


POR_CLAVE = {r.clave: r for r in REGLAS}
MANUAL_POR_CLAVE = {m.clave: m for m in MANUALES}


def cita(clave):
    """Cita corta de una regla o cifra manual ('LISR 151-V')."""
    regla = POR_CLAVE.get(clave) or MANUAL_POR_CLAVE[clave]
    return regla.cita


def estatus(clave):
    regla = POR_CLAVE.get(clave) or MANUAL_POR_CLAVE[clave]
    return regla.estatus
