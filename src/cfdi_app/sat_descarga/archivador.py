"""Guardar en la boveda los XML de un paquete del SAT.

Destino: ``{boveda}/{RFC}/{Emitidas|Recibidas}/{AAAA}/{MM}/{uuid}.xml`` por
fecha de EMISION (D67): asi estan archivados los CFDI reales del dueño y asi
filtra el SAT los periodos. Las carpetas se crean solo al guardar un archivo.

Nunca sobrescribe ni duplica: si el UUID ya existe en CUALQUIER mes de esa
direccion (suelto o dentro de un ZIP), se cuenta como existente y se deja igual.
"""
import io
import os
import re
import xml.etree.ElementTree as ET
import zipfile

_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.IGNORECASE)
_FECHA = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])-\d{2}")


class PaqueteDanado(Exception):
    pass


def indice_uuid(boveda, rfc, tipo):
    """UUID ya guardados, por NOMBRE de archivo (convencion de la boveda; leer
    el contenido de miles de XML en cada descarga seria lentisimo)."""
    vistos = set()
    for carpeta, _dirs, archivos in os.walk(os.path.join(boveda, rfc, tipo)):
        for nombre in archivos:
            minus = nombre.lower()
            if minus.endswith(".xml"):
                nombres = [nombre]
            elif minus.endswith(".zip"):
                try:
                    with zipfile.ZipFile(os.path.join(carpeta, nombre)) as z:
                        nombres = z.namelist()
                except (OSError, zipfile.BadZipFile):
                    continue
            else:
                continue
            vistos.update(m.group().lower() for m in map(_UUID.search, nombres) if m)
    return vistos


def _leer_cfdi(contenido):
    """(uuid, 'AAAA', 'MM', rfc_emisor, rfc_receptor); ValueError si no es CFDI."""
    try:
        raiz = ET.fromstring(contenido)
    except ET.ParseError:
        raise ValueError("XML ilegible") from None
    hijos = {}
    for nodo in raiz.iter():
        hijos.setdefault(nodo.tag.rsplit("}", 1)[-1], nodo)
    timbre = hijos.get("TimbreFiscalDigital")
    uuid = (timbre.get("UUID", "") if timbre is not None else "").strip().lower()
    fecha = _FECHA.match(raiz.get("Fecha", ""))
    if not _UUID.fullmatch(uuid) or not fecha:
        raise ValueError("sin timbre fiscal o sin fecha")

    def rfc(nombre):
        nodo = hijos.get(nombre)
        return (nodo.get("Rfc", "") if nodo is not None else "").strip().upper()
    return uuid, fecha.group(1), fecha.group(2), rfc("Emisor"), rfc("Receptor")


_AVISAR_CADA = 25  # XML entre un aviso de avance y el siguiente


def archivar_zip(datos_zip, boveda, rfc, tipo, indice, on_avance=None):
    """Guarda los XML del paquete. `indice` (de indice_uuid) se actualiza.
    `on_avance(hechos, total)` se llama cada tanto y al terminar.

    Devuelve {"guardados": n, "existentes": n, "problemas": [texto, ...]}. Un
    XML raro no detiene al resto; un error de disco SI se propaga (OSError)
    para que el paquete quede pendiente y se reintente completo."""
    resultado = {"guardados": 0, "existentes": 0, "problemas": []}
    try:
        paquete = zipfile.ZipFile(io.BytesIO(datos_zip))
    except zipfile.BadZipFile:
        raise PaqueteDanado("El paquete del SAT llegó dañado.") from None

    with paquete:
        xmls = [i for i in paquete.infolist()
                if not i.is_dir() and i.filename.lower().endswith(".xml")]
        for hechos, info in enumerate(xmls):
            if on_avance and hechos % _AVISAR_CADA == 0:
                on_avance(hechos, len(xmls))
            try:
                contenido = paquete.read(info)
                uuid, anio, mes, emisor, receptor = _leer_cfdi(contenido)
                if rfc != (emisor if tipo == "Emitidas" else receptor):
                    raise ValueError(f"no corresponde a {tipo} de {rfc}")
            except (ValueError, zipfile.BadZipFile) as exc:
                resultado["problemas"].append(
                    f"{os.path.basename(info.filename)}: {exc}")
                continue
            if uuid in indice:
                resultado["existentes"] += 1
                continue

            # El nombre sale del UUID validado, nunca del que traiga el ZIP.
            carpeta = os.path.join(boveda, rfc, tipo, anio, mes)
            os.makedirs(carpeta, exist_ok=True)
            destino = os.path.join(carpeta, f"{uuid}.xml")
            temporal = destino + ".tmp"
            with open(temporal, "wb") as f:
                f.write(contenido)
            try:
                os.rename(temporal, destino)  # en Windows falla si ya existe
                resultado["guardados"] += 1
            except FileExistsError:
                os.remove(temporal)
                resultado["existentes"] += 1
            indice.add(uuid)
        if on_avance and xmls:
            on_avance(len(xmls), len(xmls))
    return resultado
