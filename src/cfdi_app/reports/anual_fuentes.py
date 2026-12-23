# --- cfdi_app/reports/anual_fuentes.py ---
"""Lee cifras y texto de ley del repositorio leyes-mx. SIEMPRE solo lectura.

No decide nada: devuelve lo que dice el archivo, o lanza FuenteError. Quien
decide usar la copia incluida (anual_snapshot) es anual_parametros.
"""
import bisect
import csv
import datetime as _dt
import hashlib
import json
import os
import re
import unicodedata

from cfdi_app import paths
from cfdi_app.reports import anual_reglas

VARIABLE_ENTORNO = "CFDI_LEYES_MX"
_PERIODICIDADES = ("anual", "semanal", "decenal", "catorcenal", "quincenal",
                   "mensual")
_PALABRAS = {"un": 1.0, "uno": 1.0, "cinco": 5.0, "siete": 7.0,
             "noventa": 90.0}
_SUPERIOR_ABIERTO = 1e12


class FuenteError(Exception):
    """No se pudo leer un dato de leyes-mx."""


# --- Ubicar la carpeta -----------------------------------------------------
def ruta_config():
    return os.path.join(paths.BASE_APP_DIR, "Anual", "config.json")


def es_valida(carpeta):
    return bool(carpeta) and all(
        os.path.isfile(os.path.join(carpeta, *partes))
        for partes in (("series", "isr_tarifas.csv"), ("leyes", "LISR.md")))


def _carpeta_configurada():
    try:
        with open(ruta_config(), encoding="utf-8") as archivo:
            return str(json.load(archivo).get("leyes_mx") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def guardar_carpeta(carpeta):
    """Recuerda la carpeta elegida por el usuario en Anual\\config.json."""
    os.makedirs(os.path.dirname(ruta_config()), exist_ok=True)
    temporal = ruta_config() + ".tmp"
    with open(temporal, "w", encoding="utf-8") as archivo:
        json.dump({"leyes_mx": carpeta}, archivo, ensure_ascii=False, indent=2)
    os.replace(temporal, ruta_config())


def localizar(raiz=None):
    """Carpeta de leyes-mx o None. Un `raiz` explicito o la variable de
    entorno mandan SOLOS (si no sirven no se busca en otro lado)."""
    explicita = raiz if raiz is not None else os.environ.get(VARIABLE_ENTORNO)
    if explicita is not None:
        return explicita if es_valida(explicita) else None
    configurada = _carpeta_configurada()
    if es_valida(configurada):
        return configurada
    # .../<repo>/src/cfdi_app/reports/este_archivo -> carpeta hermana del repo.
    repo = os.path.abspath(__file__)
    for _ in range(4):
        repo = os.path.dirname(repo)
    hermana = os.path.join(os.path.dirname(repo), "leyes-mx")
    return hermana if es_valida(hermana) else None


# --- Series CSV --------------------------------------------------------------
def _ruta(raiz, relativa):
    return os.path.join(raiz, *relativa.split("/"))


def _filas(raiz, relativa):
    try:
        with open(_ruta(raiz, relativa), encoding="utf-8-sig",
                  newline="") as archivo:
            return list(csv.DictReader(archivo))
    except (OSError, csv.Error, UnicodeDecodeError) as error:
        raise FuenteError(f"No se pudo leer {relativa}: {error}") from error


def leer_tarifas(raiz, ejercicio):
    """{periodicidad: {"tramos": [(li, ls, cf, pct)], "publicado", "url"}}."""
    salida = {}
    for fila in _filas(raiz, "series/isr_tarifas.csv"):
        try:
            if int(fila["ejercicio"]) != ejercicio:
                continue
            periodo = fila["periodicidad"]
            if periodo not in _PERIODICIDADES:
                continue
            superior = (fila["limite_superior"] or "").strip()
            tramo = (float(fila["limite_inferior"]),
                     float(superior) if superior else _SUPERIOR_ABIERTO,
                     float(fila["cuota_fija"]),
                     round(float(fila["pct_excedente"]) / 100.0, 6))
            datos = salida.setdefault(periodo, {
                "tramos": [], "publicado": fila.get("publicado_dof", ""),
                "url": fila.get("fuente", "")})
            datos["tramos"].append(tramo)
        except (KeyError, ValueError) as error:
            raise FuenteError(f"Fila invalida en isr_tarifas.csv: {error}") from error
    if "anual" not in salida:
        raise FuenteError(f"isr_tarifas.csv no trae la tarifa anual {ejercicio}")
    for datos in salida.values():
        datos["tramos"].sort()
    return salida


def _fila_uma(fila):
    return {"desde": fila["vigente_desde"], "diaria": float(fila["diaria"]),
            "anual": float(fila["anual"]),
            "publicado": fila.get("publicado_dof", ""),
            "url": fila.get("fuente", "")}


def leer_uma(raiz, ejercicio):
    """(vigente el 1 de febrero, la anterior o None)."""
    corte = f"{ejercicio}-02-01"
    filas = sorted(_filas(raiz, "series/uma.csv"),
                   key=lambda f: f.get("vigente_desde", ""))
    try:
        for indice, fila in enumerate(filas):
            hasta = (fila.get("vigente_hasta") or "").strip()
            if fila["vigente_desde"] <= corte and (not hasta or hasta >= corte):
                if not fila["vigente_desde"].startswith(str(ejercicio)):
                    break
                previa = _fila_uma(filas[indice - 1]) if indice else None
                return _fila_uma(fila), previa
    except (KeyError, ValueError) as error:
        raise FuenteError(f"Fila invalida en uma.csv: {error}") from error
    raise FuenteError(f"uma.csv no trae la UMA de {ejercicio}")


def leer_salario_minimo(raiz, ejercicio):
    for fila in _filas(raiz, "series/salarios_minimos.csv"):
        if fila.get("vigente_desde", "").startswith(str(ejercicio)):
            try:
                return {"diario": float(fila["general_diario"]),
                        "publicado": fila.get("publicado_dof", ""),
                        "url": fila.get("fuente", "")}
            except (KeyError, ValueError) as error:
                raise FuenteError(f"salarios_minimos.csv: {error}") from error
    raise FuenteError(f"Sin salario minimo de {ejercicio}")


def leer_inpc(raiz, ejercicio):
    """INPC de diciembre del año anterior y ultimo mes disponible del año."""
    indice = {}
    for relativa in ("series/inpc_mensual_historico.csv",
                     "series/inpc_mensual.csv"):
        if not os.path.isfile(_ruta(raiz, relativa)):
            continue
        for fila in _filas(raiz, relativa):
            try:
                indice[fila["periodo"]] = (
                    float(fila["indice"]),
                    fila.get("publicado_dof") or fila.get("consultado", ""),
                    fila.get("fuente", ""))
            except (KeyError, ValueError):
                continue
    inicio = f"{ejercicio - 1}-12"
    del_anio = sorted(p for p in indice if p.startswith(f"{ejercicio}-"))
    if inicio not in indice or not del_anio:
        raise FuenteError(f"Sin INPC para estimar {ejercicio}")
    fin = del_anio[-1]
    return {"periodo_inicio": inicio, "inicio": indice[inicio][0],
            "periodo_fin": fin, "fin": indice[fin][0],
            "publicado": indice[fin][1], "url": indice[fin][2]}


def leer_recargos(raiz, ejercicio):
    """Recargo mensual por mora de anual/AAAA/indicadores.yaml, o None.
    Lector de lineas a proposito: no se agrega la dependencia PyYAML."""
    ruta = os.path.join(raiz, "anual", str(ejercicio), "indicadores.yaml")
    try:
        with open(ruta, encoding="utf-8") as archivo:
            texto = archivo.read()
    except OSError:
        return None
    bloque = re.search(
        r"mora_mensual:\s*\n\s+valor:\s*([\d.]+)(?:\n\s+[^\n]*)*?\n\s+"
        r"fundamento:\s*([^\n]+)", texto)
    if not bloque:
        return None
    return {"valor": float(bloque.group(1)) / 100.0,
            "fundamento": bloque.group(2).strip()}


# --- Texto de ley ----------------------------------------------------------
def _lineas(raiz, relativa):
    try:
        with open(_ruta(raiz, relativa), encoding="utf-8") as archivo:
            return archivo.read().split("\n")
    except (OSError, UnicodeDecodeError) as error:
        raise FuenteError(f"No se pudo leer {relativa}: {error}") from error


def _bloque_articulo(lineas, norma, articulo):
    """(indice_inicial, indice_final) del articulo dentro del archivo."""
    numero = re.escape(articulo)
    if norma == "RLISR":
        inicio_re = re.compile(rf"^\*\*Artículo {numero}\.\*\*")
        fin_re = re.compile(r"^(\*\*Artículo \d|#+ |\*\*(CAPÍTULO|TÍTULO|SECCIÓN))")
    else:
        inicio_re = re.compile(rf"^#+ Artículo {numero}\.")
        fin_re = re.compile(r"^#+ ")
    inicio = next((i for i, linea in enumerate(lineas)
                   if inicio_re.match(linea)), None)
    if inicio is None:
        raise FuenteError(f"No se encontro el articulo {articulo} de {norma}")
    fin = next((i for i in range(inicio + 1, len(lineas))
                if fin_re.match(lineas[i])), len(lineas))
    return inicio, fin


def _valor(lectura, capturado):
    if lectura == "texto":
        return None
    if lectura == "uno":
        return 1.0
    if lectura == "palabra":
        return _PALABRAS[capturado.lower()]
    numero = float(capturado.replace(",", ""))
    return numero / 100.0 if lectura == "pct" else numero


def _oracion(texto, inicio, fin, maximo=300):
    """La frase de la ley alrededor de la coincidencia, sin marcas markdown."""
    izquierda = max(texto.rfind(". ", 0, inicio) + 2, 0)
    if inicio - izquierda > maximo // 2:
        izquierda = inicio - maximo // 2
        izquierda = texto.find(" ", izquierda) + 1
    derecha = texto.find(". ", fin)
    derecha = len(texto) if derecha < 0 else derecha + 1
    frase = texto[izquierda:derecha].replace("**", "").strip()
    if len(frase) > maximo:
        frase = frase[:maximo].rsplit(" ", 1)[0] + "…"
    return frase


def leer_regla(raiz, regla, cache=None):
    """{"valor", "texto", "archivo", "linea", "reforma"} de una regla con
    ancla. Exige EXACTAMENTE una coincidencia dentro del articulo."""
    cache = {} if cache is None else cache
    lineas = cache.get(regla.archivo)
    if lineas is None:
        lineas = cache[regla.archivo] = _lineas(raiz, regla.archivo)
    # CFF 20 usa el mismo formato de encabezado que la LISR.
    inicio, fin = _bloque_articulo(lineas, regla.norma, regla.articulo
                                   if regla.norma != "CFF" else regla.articulo)
    partes, desplazamientos, numeros, acumulado = [], [], [], 0
    for numero in range(inicio, fin):
        limpia = " ".join(lineas[numero].split())
        if not limpia:
            continue
        partes.append(limpia)
        desplazamientos.append(acumulado)
        numeros.append(numero + 1)
        acumulado += len(limpia) + 1
    texto = " ".join(partes)
    coincidencias = list(re.finditer(regla.ancla, texto))
    if len(coincidencias) != 1:
        raise FuenteError(
            f"{regla.cita}: el ancla aparece {len(coincidencias)} veces")
    hallazgo = coincidencias[0]
    try:
        valor = _valor(regla.lectura,
                       hallazgo.group(1) if hallazgo.groups() else "")
    except (KeyError, ValueError, IndexError) as error:
        raise FuenteError(f"{regla.cita}: cifra ilegible ({error})") from error
    linea = numeros[bisect.bisect_right(desplazamientos, hallazgo.start()) - 1]
    return {"valor": valor,
            "texto": _oracion(texto, hallazgo.start(), hallazgo.end()),
            "archivo": regla.archivo, "linea": linea,
            "reforma": encabezado(raiz, regla.archivo).get("fecha", "")}


def encabezado(raiz, relativa):
    """Fecha de ultima reforma/publicacion y fecha de descarga del archivo."""
    try:
        with open(_ruta(raiz, relativa), encoding="utf-8") as archivo:
            cabeza = archivo.read(1500)
    except (OSError, UnicodeDecodeError):
        return {}
    datos = dict(re.findall(r"^(\w+):\s*(.+?)\s*$", cabeza, re.M))
    return {"fecha": datos.get("ultima_reforma_dof")
            or datos.get("publicado_dof", ""),
            "descargado": datos.get("descargado", "")}


def huella(raiz, relativa):
    """SHA-256 del archivo (sin distinguir CRLF/LF)."""
    try:
        with open(_ruta(raiz, relativa), "rb") as archivo:
            return hashlib.sha256(
                archivo.read().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return ""


# --- Vigencia de la carpeta -------------------------------------------------
def fecha_reporte(raiz):
    """Fecha de docs/ultimo-reporte.md o None."""
    try:
        with open(os.path.join(raiz, "docs", "ultimo-reporte.md"),
                  encoding="utf-8") as archivo:
            hallazgo = re.search(r"\d{4}-\d{2}-\d{2}", archivo.readline())
    except (OSError, UnicodeDecodeError):
        return None
    return _dt.date.fromisoformat(hallazgo.group()) if hallazgo else None


def reformas_sin_consolidar(raiz, claves=("LISR", "Reg_LISR", "CFF")):
    """[(clave, fecha)] de las reformas que el actualizador marca pendientes."""
    try:
        with open(os.path.join(raiz, "docs", "ultimo-reporte.md"),
                  encoding="utf-8") as archivo:
            texto = archivo.read()
    except (OSError, UnicodeDecodeError):
        return []
    seccion = re.search(r"## Reformas anunciadas sin consolidar(.*?)(\n## |\Z)",
                        texto, re.S)
    if not seccion:
        return []
    halladas = re.findall(r"^- (\w+) \(fuente anuncia ([\d-]+)\)",
                          seccion.group(1), re.M)
    return [(clave, fecha) for clave, fecha in halladas if clave in claves]


_TEMAS_DECRETO = ("impuesto-sobre-la-renta", "miscelanea-fiscal",
                  "unidad-de-medida", "estimulo")


def decretos_posteriores(raiz, ejercicio,
                         revisado=anual_reglas.REVISADO_HASTA):
    """Rutas relativas de textos del DOF fechados despues de `revisado` cuyo
    nombre toca el tema. Listarlos no es juzgarlos: los lee una persona."""
    salida = []
    for anio in (ejercicio, ejercicio + 1):
        carpeta = os.path.join(raiz, "dof", str(anio))
        try:
            nombres = os.listdir(carpeta)
        except OSError:
            continue
        for nombre in sorted(nombres):
            sin_acentos = unicodedata.normalize("NFKD", nombre.lower())
            if nombre[:10] > revisado and any(
                    tema in sin_acentos for tema in _TEMAS_DECRETO):
                salida.append(f"dof/{anio}/{nombre}")
    return salida
