# --- cfdi_app/reports/anual_parametros.py ---
"""Cifras de un ejercicio: unico punto de entrada para el resto del codigo.

Se leen en vivo de leyes-mx; si la carpeta no esta, o un dato no se puede
leer, ESE dato sale de la copia incluida (anual_snapshot) y queda marcado.
Ninguna cifra fiscal se escribe en este archivo.
"""
import datetime as _dt
from dataclasses import dataclass, field

from cfdi_app.reports import anual_fuentes, anual_reglas, anual_subsidio
from cfdi_app.reports.anual_fuentes import FuenteError

ORIGEN_VIVO = "leyes-mx"
ORIGEN_COPIA = "copia incluida en la app"
ORIGEN_MANUAL = "captura manual"
TEXTO_CAMBIO = "El texto cambió: revisar"
_DIAS_REPORTE_VIEJO = 15
_DIAS_INPC_VIEJO = 45

# clave del tope -> (regla o cifra manual, unidad)
_TOPES = {
    "pAgui": ("AGUI_DIAS", "días de UMA"),
    "pPTU": ("PV_PTU_DIAS", "días de UMA"),
    "pPV": ("PV_PTU_DIAS", "días de UMA"),
    "pPD": ("PD_UMA", "UMA por domingo"),
    "pSep": ("SEP_DIAS", "UMA por año de servicio"),
    "pFA": ("FA_VECES", "UMA anuales"),
    "p7": ("PS_VECES", "UMA anuales"),
    "pPSPiso": ("PS_PISO", "UMA anuales"),
    "pGlobPct": ("GLOB_PCT", "tasa"),
    "pGlobUMA": ("GLOB_UMA", "UMA anuales"),
    "pPPRpct": ("PPR_PCT", "tasa"),
    "pPPRuma": ("PPR_UMA", "UMA anuales"),
    "pFun": ("FUN_UMA", "UMA anuales"),
    "pDonPct": ("DON_PCT", "tasa"),
    "p185": ("A185_MAX", "pesos"),
    "pDivF": ("DIV_FACTOR", "factor"),
    "pDivT": ("TASA_PM", "tasa"),
    "pLentes": ("LENTES", "pesos"),
    "pPerdAnios": ("PERD_ANIOS", "ejercicios"),
    "pDeclara": ("DECLARA_400", "pesos"),
    "pInforma": ("INFORMA_500", "pesos"),
}


class ParametroNoPublicado(KeyError):
    """Falta una cifra del ejercicio: se detiene el calculo, no se inventa."""


@dataclass(frozen=True)
class Tramo:
    li: float
    ls: float
    cf: float
    pct: float          # 0.32


@dataclass(frozen=True)
class Valor:
    valor: float
    unidad: str
    regla: str          # clave en anual_reglas
    publicado: str
    url: str
    origen: str
    estatus: str


@dataclass(frozen=True)
class Nivel:
    clave: str          # "preescolar"...
    nombre: str
    tope: float


@dataclass(frozen=True)
class Parametros:
    ejercicio: int
    uma_diaria: float
    uma_anual: float
    tarifas: dict
    topes: dict
    niveles: tuple
    grupos_percepcion: dict
    origen: str
    avisos: tuple
    uma: dict = field(default_factory=dict)
    uma_previa: dict = None
    salario_minimo: dict = None
    inpc: dict = None
    recargos: dict = None
    tarifas_meta: dict = field(default_factory=dict)
    reglas: dict = field(default_factory=dict)
    textos: tuple = ()
    decretos: tuple = ()
    origenes: dict = field(default_factory=dict)  # "uma" -> origen
    subsidio: object = None     # anual_subsidio.Decreto del ejercicio

    def v(self, clave):
        return self.topes[clave].valor


def leer_ejercicio(raiz, ejercicio):
    """Los datos vivos de un año; None en cada dato que no se pudo leer."""
    datos, errores = {}, []
    lectores = (
        ("tarifas", anual_fuentes.leer_tarifas),
        ("uma", anual_fuentes.leer_uma),
        ("salario_minimo", anual_fuentes.leer_salario_minimo),
        ("inpc", anual_fuentes.leer_inpc),
    )
    for clave, lector in lectores:
        try:
            datos[clave] = lector(raiz, ejercicio)
        except FuenteError as error:
            datos[clave] = None
            errores.append(str(error))
    datos["recargos"] = anual_fuentes.leer_recargos(raiz, ejercicio)
    if datos["uma"] is not None:
        datos["uma"], datos["uma_previa"] = datos["uma"]
    else:
        datos["uma_previa"] = None
    return datos, errores


def leer_reglas(raiz):
    """{clave: hallazgo} de las reglas ancladas; {clave: error} las que no."""
    halladas, fallas, cache = {}, {}, {}
    for regla in anual_reglas.REGLAS:
        if not regla.ancla:
            continue
        try:
            halladas[regla.clave] = anual_fuentes.leer_regla(raiz, regla, cache)
        except FuenteError as error:
            fallas[regla.clave] = str(error)
    return halladas, fallas


def _snapshot():
    from cfdi_app.reports import anual_snapshot
    return anual_snapshot.DATOS


def _fmt_fecha(fecha):
    return fecha.strftime("%d/%m/%Y")


def obtener(ejercicio, raiz=None, hoy=None):
    """Parametros del `ejercicio`. KeyError con mensaje legible si no hay
    tarifa anual ni en leyes-mx ni en la copia incluida."""
    hoy = hoy or _dt.date.today()
    copia = _snapshot()
    anio_copia = copia["ejercicios"].get(ejercicio, {})
    carpeta = anual_fuentes.localizar(raiz)
    avisos, origenes = [], {}

    if carpeta:
        vivo, errores = leer_ejercicio(carpeta, ejercicio)
        reglas_vivas, fallas = leer_reglas(carpeta)
    else:
        vivo, errores, reglas_vivas, fallas = {}, [], {}, {}
        avisos.append("No se encontró la carpeta leyes-mx: se usa la copia "
                      f"incluida en la app ({copia['generado']}).")

    datos = {}
    for clave in ("tarifas", "uma", "uma_previa", "salario_minimo", "inpc",
                  "recargos"):
        if vivo.get(clave) is not None:
            datos[clave], origenes[clave] = vivo[clave], ORIGEN_VIVO
        else:
            datos[clave] = anio_copia.get(clave)
            origenes[clave] = ORIGEN_COPIA
    if not datos["tarifas"]:
        raise ParametroNoPublicado(
            f"Todavía no hay tarifa de ISR de {ejercicio}.")
    if not datos["uma"]:
        raise ParametroNoPublicado(
            f"Falta la UMA de {ejercicio} (INEGI la publica en enero y rige "
            f"desde febrero). Sin ella no se calcula {ejercicio}: no se usa la "
            "del año anterior.")
    if carpeta:
        for error in errores:
            avisos.append(f"{error}. Se usa la copia incluida para ese dato.")
        if (anio_copia.get("tarifas") and origenes["tarifas"] == ORIGEN_VIVO
                and [list(t) for t in datos["tarifas"]["anual"]["tramos"]]
                != [list(t) for t in anio_copia["tarifas"]["anual"]["tramos"]]):
            avisos.append(f"Cambió la tarifa anual de {ejercicio} respecto a "
                          "la copia incluida; se usa la de leyes-mx.")

    reglas = {}
    for regla in anual_reglas.reglas_del(ejercicio):
        guardada = copia["reglas"].get(regla.clave)
        if regla.clave in reglas_vivas:
            hallazgo = dict(reglas_vivas[regla.clave], origen=ORIGEN_VIVO,
                            estatus=regla.estatus)
            if guardada and guardada["valor"] != hallazgo["valor"]:
                avisos.append(f"Cambió {regla.tema}: antes {guardada['valor']}, "
                              f"ahora {hallazgo['valor']}.")
        elif regla.ancla:
            if not guardada:
                raise KeyError(f"Falta la regla {regla.cita} y no hay copia.")
            estatus = TEXTO_CAMBIO if regla.clave in fallas else regla.estatus
            hallazgo = dict(guardada, origen=ORIGEN_COPIA, estatus=estatus)
            if regla.clave in fallas:
                avisos.append(f"{fallas[regla.clave]}. Se usa el valor de la "
                              "copia incluida.")
        else:
            hallazgo = {"valor": None, "texto": "", "archivo": "", "linea": None,
                        "reforma": "", "origen": "", "estatus": regla.estatus}
        reglas[regla.clave] = hallazgo

    topes = {}
    for clave, (nombre_regla, unidad) in _TOPES.items():
        regla = anual_reglas.POR_CLAVE[nombre_regla]
        hallazgo = reglas[nombre_regla]
        topes[clave] = Valor(hallazgo["valor"], unidad, nombre_regla,
                             hallazgo["reforma"], regla.enlace,
                             hallazgo["origen"], hallazgo["estatus"])
    for manual in anual_reglas.MANUALES:
        if manual.ejercicios and ejercicio not in manual.ejercicios:
            continue
        clave = ("TasaRetInt" if manual.clave.startswith("TASA_RET_INT")
                 else manual.clave)
        topes[clave] = Valor(manual.valor, manual.unidad, manual.clave, "",
                             manual.url, ORIGEN_MANUAL, manual.estatus)
    niveles = tuple(
        Nivel(m.clave[4:].lower(), m.tema.split(": ")[1], m.valor)
        for m in anual_reglas.MANUALES if m.clave.startswith("COL_"))

    textos, decretos = [], []
    if carpeta:
        for relativa in (anual_reglas.ARCHIVO_LISR, anual_reglas.ARCHIVO_RLISR,
                         anual_reglas.ARCHIVO_CFF):
            cabeza = anual_fuentes.encabezado(carpeta, relativa)
            textos.append((relativa, cabeza.get("fecha", ""),
                           cabeza.get("descargado", ""),
                           anual_fuentes.huella(carpeta, relativa)[:12]))
        decretos = anual_fuentes.decretos_posteriores(carpeta, ejercicio)
        reporte = anual_fuentes.fecha_reporte(carpeta)
        if reporte and (hoy - reporte).days > _DIAS_REPORTE_VIEJO:
            avisos.append(f"leyes-mx no se actualiza desde {_fmt_fecha(reporte)}.")
        for clave, fecha in anual_fuentes.reformas_sin_consolidar(carpeta):
            avisos.append(f"El texto de {clave} es anterior a la reforma del "
                          f"{fecha}; revisar dof\\.")
        if decretos:
            avisos.append(f"Hay {len(decretos)} textos del DOF posteriores a la "
                          "última revisión; ver Anual Fundamentos.")
    else:
        textos = [tuple(t) for t in copia.get("textos", ())]

    inpc = datos["inpc"]
    if inpc and inpc.get("periodo_fin"):
        anio, mes = (int(x) for x in inpc["periodo_fin"].split("-"))
        fin_de_mes = _dt.date(anio + (mes == 12), mes % 12 + 1, 1)
        if anio == hoy.year and (hoy - fin_de_mes).days > _DIAS_INPC_VIEJO:
            avisos.append(f"El último INPC disponible es de {inpc['periodo_fin']}.")

    fecha = reporte if carpeta and reporte else None
    origen = (f"{ORIGEN_VIVO} {_fmt_fecha(fecha or hoy)}" if carpeta
              else f"{ORIGEN_COPIA}, {copia['generado']}")
    return Parametros(
        ejercicio=ejercicio,
        uma_diaria=datos["uma"]["diaria"], uma_anual=datos["uma"]["anual"],
        tarifas={p: tuple(Tramo(*t) for t in d["tramos"])
                 for p, d in datos["tarifas"].items()},
        topes=topes, niveles=niveles,
        grupos_percepcion=dict(anual_reglas.GRUPOS_PERCEPCION),
        origen=origen, avisos=tuple(avisos), uma=datos["uma"],
        uma_previa=datos["uma_previa"],
        salario_minimo=datos["salario_minimo"], inpc=inpc,
        recargos=datos["recargos"],
        tarifas_meta={p: (d.get("publicado", ""), d.get("url", ""))
                      for p, d in datos["tarifas"].items()},
        reglas=reglas, textos=tuple(textos), decretos=tuple(decretos),
        origenes=origenes,
        subsidio=anual_subsidio.DECRETOS.get(ejercicio))
