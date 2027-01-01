# --- cfdi_app/reports/anual_entradas.py ---
"""Capturas que sobreviven a regenerar el reporte.

El Excel es donde se capturan. Antes de sobreescribirlo, la app "cosecha" las
celdas capturadas y las guarda en
<Documentos>\\CFDI-Processor\\Anual\\{RFC}_{ejercicio}.json (fuera del repo).
"""
import datetime as _dt
import json
import logging
import os
from dataclasses import asdict, dataclass, field

from cfdi_app import paths

logger = logging.getLogger(__name__)

VERSION = 1
ESCALARES = ("an_Meta", "an_Plan", "an_Plan185", "an_AjRet", "an_OtrosIng",
             "an_PagProv", "an_AcumAnt", "an_Domingos", "an_AniosSep",
             "an_PersLentes", "an_NComp", "an_FactorPend", "an_OtrosExentos",
             "an_PlanPatronal", "an_SubsidioCap")
TABLAS = ("intereses", "perdidas", "dividendos", "otras")


def _tablas_vacias():
    return {nombre: [] for nombre in TABLAS}


@dataclass
class Entradas:
    rfc: str
    ejercicio: int
    escalares: dict = field(default_factory=dict)
    deducciones: dict = field(default_factory=dict)  # clave -> capturas
    eventos: dict = field(default_factory=dict)      # clave -> incluir, isr
    lineas: dict = field(default_factory=dict)       # "evento|llave"
    manuales: list = field(default_factory=list)
    tablas: dict = field(default_factory=_tablas_vacias)
    sat: dict = field(default_factory=dict)          # "Segun el SAT"
    huerfanas: dict = field(default_factory=dict)
    otros999: dict = field(default_factory=dict)     # llave -> decision
    ultimo_libro: str = ""
    actualizado: str = ""


def ruta(rfc, ejercicio):
    return os.path.join(paths.BASE_APP_DIR, "Anual",
                        f"{rfc.upper()}_{ejercicio}.json")


def cargar(rfc, ejercicio):
    """Entradas guardadas, o vacias si no hay (o el archivo no se lee)."""
    vacias = Entradas(rfc.upper(), ejercicio)
    try:
        with open(ruta(rfc, ejercicio), encoding="utf-8") as archivo:
            datos = json.load(archivo)
    except FileNotFoundError:
        return vacias
    except (OSError, ValueError):
        logger.warning("Capturas ilegibles: %s", ruta(rfc, ejercicio))
        return vacias
    for nombre in ("escalares", "deducciones", "eventos", "lineas", "manuales",
                   "sat", "huerfanas", "otros999", "ultimo_libro",
                   "actualizado"):
        if isinstance(datos.get(nombre), type(getattr(vacias, nombre))):
            setattr(vacias, nombre, datos[nombre])
    if isinstance(datos.get("tablas"), dict):
        vacias.tablas.update(datos["tablas"])
    return vacias


def guardar(entradas):
    """Escritura atomica (.tmp + os.replace), como settings.save."""
    destino = ruta(entradas.rfc, entradas.ejercicio)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    entradas.actualizado = _dt.datetime.now().isoformat(timespec="seconds")
    datos = dict(asdict(entradas), version=VERSION)
    temporal = destino + ".tmp"
    with open(temporal, "w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, ensure_ascii=False, indent=2, default=str)
    os.replace(temporal, destino)


# --- Cosecha: del libro de vuelta a la app ----------------------------------
# bloque con nombre -> (tabla en el JSON, {encabezado: campo})
_BLOQUES = {
    "anin_Intereses": ("intereses", {
        "Institución": "institucion", "Saldo promedio diario": "saldo",
        "Días": "dias", "Interés nominal": "nominal",
        "Interés real (constancia)": "real_const",
        "Pérdida (constancia)": "perdida_const", "ISR retenido": "isr"}),
    "anin_Perdidas": ("perdidas", {
        "Año": "anio", "Remanente": "remanente",
        "Factor de actualización": "factor", "¿Confirmada?": "confirmada"}),
    "anin_Dividendos": ("dividendos", {
        "Sociedad": "sociedad", "Dividendo": "dividendo",
        "ISR según constancia": "isr_const"}),
    "anin_Otras": ("otras", {
        "Descripción": "descripcion", "Rubro": "rubro", "Importe": "importe",
        "Nota": "nota"}),
    "anin_Manuales": ("manuales", {
        "Pago": "pago", "Fecha": "fecha", "Clave SAT": "clave",
        "Gravado": "gravado", "Exento": "exento", "ISR": "isr"}),
}


def _limpio(valor):
    if isinstance(valor, (_dt.date, _dt.datetime)):
        return valor.strftime("%Y-%m-%d")
    if isinstance(valor, str):
        return valor.strip()
    return valor


def _capturado(campos):
    """Solo lo que tiene algo escrito."""
    return {k: v for k, v in campos.items() if v not in (None, "")}


def _destino(libro, nombre):
    definido = libro.defined_names.get(nombre)
    if definido is None:
        return None
    for hoja, rango in definido.destinations:
        return libro[hoja][rango.replace("$", "")]
    return None


def _valor(libro, nombre):
    celda = _destino(libro, nombre)
    return None if celda is None else _limpio(celda.value)


def _filas(bloque):
    """Filas de un bloque cuyo primer renglon es el encabezado."""
    encabezados = [str(c.value or "") for c in bloque[0]]
    for fila in bloque[1:]:
        yield dict(zip(encabezados, (_limpio(c.value) for c in fila)))


def cosechar(ruta_libro, rfc, ejercicio):
    """Lo capturado en un libro anual de `rfc`/`ejercicio`, o None si no lo es.

    Las claves presentes en el libro pero vacias salen como {}: significa que
    la persona borro esa captura.
    """
    from openpyxl import load_workbook
    try:
        libro = load_workbook(ruta_libro, data_only=True)
    except Exception:  # archivo ajeno, dañado o sin permiso: no hay cosecha
        logger.warning("No se pudo leer %s", ruta_libro, exc_info=True)
        return None
    if (str(_valor(libro, "an_RFC") or "").upper() != rfc.upper()
            or _valor(libro, "an_Ejercicio") != ejercicio):
        return None
    hallado = {"escalares": {}, "sat": {}, "tablas": {}, "deducciones": {},
               "eventos": {}, "lineas": {}, "otros999": {}, "manuales": None}
    for clave in ESCALARES:
        if "anin_" + clave[3:] in libro.defined_names:
            hallado["escalares"][clave] = _valor(libro, "anin_" + clave[3:])
    for nombre in list(libro.defined_names):
        if nombre.startswith("anin_sat_"):
            hallado["sat"]["an_" + nombre[len("anin_sat_"):]] = _valor(libro, nombre)
    for nombre, (tabla, campos) in _BLOQUES.items():
        bloque = _destino(libro, nombre)
        if bloque is None:
            continue
        filas = [_capturado({campo: fila.get(enc)
                             for enc, campo in campos.items()})
                 for fila in _filas(bloque)]
        while filas and not filas[-1]:
            filas.pop()
        if tabla == "manuales":
            hallado["manuales"] = filas
        else:
            hallado["tablas"][tabla] = filas
    eventos = _destino(libro, "anin_Eventos")
    for fila in _filas(eventos) if eventos is not None else ():
        if fila.get("Clave"):
            hallado["eventos"][fila["Clave"]] = _capturado(
                {"incluir": fila.get("Incluir"), "isr": fila.get("ISR a usar")})
    lineas = _destino(libro, "anin_Lineas")
    for fila in _filas(lineas) if lineas is not None else ():
        if fila.get("Evento"):
            hallado["lineas"][f"{fila['Evento']}|{fila.get('Llave')}"] = _capturado(
                {"gravado": fila.get("Gravado a usar"),
                 "exento": fila.get("Exento a usar")})
    otros = _destino(libro, "anin_Otros999")
    for fila in _filas(otros) if otros is not None else ():
        if fila.get("Llave"):
            hallado["otros999"][fila["Llave"]] = _capturado(
                {"decision": fila.get("¿Acumulable?")})
    for hoja in libro.worksheets:
        if "tblAnDed" not in hoja.tables:
            continue
        for fila in _filas(hoja[hoja.tables["tblAnDed"].ref]):
            if fila.get("Clave"):
                hallado["deducciones"][str(fila["Clave"])] = _capturado({
                    "deducible": fila.get("¿Deducible?"),
                    "rubro": fila.get("Cambiar rubro"),
                    "importe": fila.get("Importe a considerar"),
                    "nota": fila.get("Nota")})
    return hallado


def fusionar(entradas, hallado):
    """El libro manda sobre lo que contiene; lo demas se conserva."""
    for nombre in ("escalares", "sat", "deducciones", "eventos", "lineas",
                   "otros999"):
        guardado = getattr(entradas, nombre)
        for clave, valor in hallado[nombre].items():
            if valor in (None, "", {}):
                guardado.pop(clave, None)
            else:
                guardado[clave] = valor
    entradas.tablas.update(hallado["tablas"])
    if hallado["manuales"] is not None:
        entradas.manuales = hallado["manuales"]
    return entradas


def reunir(rfc, ejercicio, destino=""):
    """Capturas vigentes: las guardadas mas las del libro anual mas reciente
    (el que se va a sobreescribir o el ultimo generado). No guarda."""
    entradas = cargar(rfc, ejercicio)
    libros = {os.path.abspath(p) for p in (destino, entradas.ultimo_libro)
              if p and os.path.isfile(p)}
    for libro in sorted(libros, key=os.path.getmtime, reverse=True):
        hallado = cosechar(libro, rfc, ejercicio)
        if hallado is not None:
            return fusionar(entradas, hallado)
    return entradas
