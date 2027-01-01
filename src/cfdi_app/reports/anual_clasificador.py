# --- cfdi_app/reports/anual_clasificador.py ---
"""Propuesta de deducibilidad personal (art. 151 LISR) por CFDI. Puro.

Solo PROPONE: "Sí" se suma, "No" no, y "Revisar" no suma hasta que la persona
contadora conteste en el libro. La primera regla que coincide gana. La cita
legal de cada motivo sale de anual_reglas, no se escribe aqui.

No reutiliza `pt_recibidas.clasificar_recibida`: esas reglas son de gastos de
negocio (admiten efectivo hasta un monto; las personales no).
"""
import datetime as _dt
import re
import unicodedata
from dataclasses import dataclass

from cfdi_app.reports import anual_gmm, anual_reglas
from cfdi_app.reports.pt_recibidas import _a_mxn, _codigo, _num, esta_cancelado

USOS_PERSONALES = tuple(f"D{n:02d}" for n in range(1, 11))
RUBRO_POR_USO = {"D01": "MED", "D02": "DIS", "D03": "FUN", "D04": "DON",
                 "D05": "HIP", "D06": "PPR", "D07": "GMM", "D08": "TRA",
                 "D09": "E185", "D10": "COL"}
_FORMAS_BANCARIAS = ("02", "03", "04", "28", "29")
_RUBROS_SIN_EFECTIVO = ("MED", "LEN", "DIS", "TRA", "COL")
_CLAVE_AMBULANCIA = "92101902"
_TEXTO_PPR = re.compile(r"PLAN PERSONAL DE RETIRO|PLAN DE RETIRO|\bPPR\b")
_TEXTO_GMM = re.compile(r"GASTOS MEDICOS")
_FARMACIA = re.compile(r"FARMACI|PHARMA|BOTICA")
_VIDA = re.compile(r"(SEGURO|PRIMA) DE VIDA")
_ESCOLAR = re.compile(r"ESCOLAR|CREDENCIAL|ACCIDENTE")


@dataclass
class FilaDeduccion:
    clave: str              # estable: UUID, UUID|CURP o NOM|llave
    uuid: str
    fecha: object           # date o None
    emisor: str
    concepto: str
    uso: str
    forma_pago: str
    pagado: float
    rubro: str
    propuesta: str          # "Sí" | "No" | "Revisar"
    motivo: str
    fuente: str = "factura"     # factura | nomina
    pagado_tipo: str = "pue"    # pue | ppd | nc | constante | nomina
    cancelado: bool = False
    curp: str = ""
    llave: str = ""
    aviso: str = ""
    fraccion: float = 1.0       # parte de lo pagado que si se puede deducir
    gmm: object = None          # anual_gmm.Desglose, solo seguro medico
    relacionado: str = ""       # nota de credito: UUID de la factura que corrige


@dataclass
class Contexto:
    ejercicio: int
    pagos: dict             # indexar_pagos_por_uuid
    sustituidos: dict       # UUID original -> UUID que lo sustituye


def normalizar(texto):
    """Mayusculas, sin acentos y con espacios simples."""
    sin = unicodedata.normalize("NFKD", str(texto or ""))
    sin = "".join(c for c in sin if not unicodedata.combining(c))
    return " ".join(sin.upper().split())


def _fecha(texto):
    crudo = str(texto or "").strip()
    for formato, largo in (("%d/%m/%Y", 10), ("%Y-%m-%d", 10)):
        try:
            return _dt.datetime.strptime(crudo[:largo], formato).date()
        except ValueError:
            continue
    return None


def _claves(cfdi):
    return [str(c.get("ClaveProdServ", "")).strip()
            for c in cfdi.get("ConceptosDetalle") or ()]


def texto_de(cfdi):
    partes = [cfdi.get("Conceptos") or ""]
    partes += [c.get("Descripcion", "")
               for c in cfdi.get("ConceptosDetalle") or ()]
    return normalizar(" ".join(partes))


def es_candidato(cfdi):
    """Entra a la tabla: uso D01-D10, o gasto de salud/retiro con otro uso."""
    if _codigo(cfdi.get("UsoCFDI")) in USOS_PERSONALES:
        return True
    claves = _claves(cfdi)
    if any(c.startswith("85") or c == _CLAVE_AMBULANCIA for c in claves):
        return True
    texto = texto_de(cfdi)
    return bool(_TEXTO_GMM.search(texto) or _TEXTO_PPR.search(texto))


def _es_lente(clave, texto):
    return clave.startswith("421429") or ("LENTE" in texto and "GRADUAD" in texto)


def _con_cita(motivo, regla):
    return f"{motivo} ({anual_reglas.cita(regla)})"


def _proponer(cfdi, forma, pagos_anio, ctx, iedu):
    """(rubro, propuesta, motivo). `iedu` = complemento del alumno o None."""
    uso = _codigo(cfdi.get("UsoCFDI")) or ""
    metodo = _codigo(cfdi.get("Metodo de Pago"))
    texto = texto_de(cfdi)
    claves = _claves(cfdi)
    emisor = normalizar(cfdi.get("Nombre Emisor"))
    uuid = str(cfdi.get("UUID", "")).strip().upper()
    lentes = [_es_lente(c, texto) for c in claves] or [_es_lente("", texto)]

    rubro = RUBRO_POR_USO.get(uso, "")
    if not rubro:
        if _TEXTO_GMM.search(texto):
            rubro = "GMM"
        elif _TEXTO_PPR.search(texto):
            rubro = "PPR"
        else:
            rubro = "MED"
    if rubro == "MED" and any(lentes):
        rubro = "LEN"
    if rubro == "E185" and _TEXTO_PPR.search(texto):
        rubro = "PPR"

    if uuid in ctx.sustituidos:
        return rubro, "No", "Sustituido por otro CFDI"
    if metodo == "PPD" and not pagos_anio:
        return rubro, "Revisar", _con_cita("Falta el complemento de pago",
                                           "EFECTIVO")
    if uso not in USOS_PERSONALES:
        return rubro, "No", (f"Es un gasto de salud o retiro, pero el CFDI "
                             f"trae uso {uso or 'vacío'}. Pide que lo sustituyan")
    if _VIDA.search(texto):
        return "NO", "No", _con_cita("El seguro de vida no es deducible", "GMM")
    if rubro in _RUBROS_SIN_EFECTIVO and forma == "01":
        return rubro, "No", _con_cita("Pagado en efectivo", "MEDIO_PAGO")
    if rubro == "GMM":
        if forma == "01":
            return rubro, "Revisar", _con_cita("El SAT pide pago bancarizado",
                                               "J_GMM_PAGO")
        if re.search(r"DEDUCIBLE|COASEGURO", texto):
            return rubro, "No", _con_cita(
                "El deducible y el coaseguro no se deducen, solo la prima",
                "GMM")
    if rubro in _RUBROS_SIN_EFECTIVO + ("GMM",) and forma not in _FORMAS_BANCARIAS:
        return rubro, "Revisar", _con_cita("Confirma cómo se pagó", "MEDIO_PAGO")

    if uso == "D01":
        if _FARMACIA.search(emisor) or (
                claves and all(c.startswith("51") for c in claves)):
            return "NO", "No", _con_cita(
                "Medicinas de farmacia: solo se deducen dentro de la factura "
                "del hospital", "MEDICINAS")
        if rubro == "LEN":
            if all(lentes):
                return rubro, "Sí", _con_cita(
                    "Lentes graduados, con tope por persona", "LENTES")
            return rubro, "Revisar", _con_cita(
                "Lentes junto con otros conceptos; sepáralos", "LENTES")
        if any(c.startswith("85") for c in claves):
            return rubro, "Sí", _con_cita("Honorarios o servicios médicos",
                                          "MEDIO_PAGO")
        return rubro, "Revisar", _con_cita(
            "No se reconoce como servicio médico por su clave", "MEDIO_PAGO")
    if uso == "D02":
        return rubro, "Revisar", _con_cita(
            "Requiere certificado de incapacidad", "DISCAPACIDAD")
    if uso == "D03":
        return rubro, "Sí", _con_cita("Funerales, con tope de una UMA anual",
                                      "FUN_UMA")
    if uso == "D04":
        return rubro, "Revisar", _con_cita(
            "Confirma que sea donataria autorizada", "DON_PCT")
    if uso == "D05":
        return rubro, "Revisar", _con_cita(
            "Usa el interés real de la constancia", "HIPOTECA")
    if rubro == "PPR":
        motivo = "Aportación a plan personal de retiro"
        if uso == "D09":
            motivo += ("; trae uso D09 (art. 185): confirma con la constancia "
                       "que el plan es del 151-V")
        return rubro, "Sí", _con_cita(motivo, "PPR_PCT")
    if rubro == "E185":
        return rubro, "Sí", _con_cita("Cuenta o seguro del art. 185",
                                      "A185_MAX")
    if uso == "D07":
        if _ESCOLAR.search(texto):
            return "NO", "No", _con_cita(
                "Seguro escolar, credencial o accidentes: no es de gastos "
                "médicos", "GMM")
        if _TEXTO_GMM.search(texto) or "SALUD" in texto:
            desglose = anual_gmm.desglosar(cfdi, normalizar)
            if not desglose.seguro:
                return rubro, "Revisar", _con_cita(
                    desglose.motivo_revisar, "J_GMM_CONCEPTO")
            if desglose.excluido:
                return rubro, "Sí", _con_cita(
                    "Solo la prima con su IVA; se excluyen recargos y derechos",
                    "J_GMM_CONCEPTO")
            return rubro, "Sí", _con_cita("Prima de gastos médicos", "GMM")
        return rubro, "Revisar", _con_cita(
            "Confirma que sea un seguro de gastos médicos", "GMM")
    if uso == "D08":
        return rubro, "Revisar", _con_cita(
            "Solo si el transporte escolar es obligatorio", "GLOB_UMA")
    # D10: colegiaturas (decreto, fuera de la LISR).
    if "INSCRIPCI" in texto:
        return "NO", "No", _con_cita("La inscripción no se deduce", "V_COL_DIC")
    if not iedu:
        return "NO", "No", _con_cita(
            "No trae el complemento de colegiaturas (nivel, CURP y RVOE). La "
            "universidad no se deduce", "V_COL_DIC")
    if not (iedu.get("autRVOE") and iedu.get("CURP")):
        return "COL", "Revisar", _con_cita("Falta el RVOE o la CURP",
                                           "V_COL_DIC")
    return "COL", "Sí", _con_cita("Colegiatura con tope por nivel", "V_COL_DIC")


def alumnos_de(cfdi):
    """{CURP: (nombre, nivel, importe)} del complemento IEDU por concepto."""
    salida = {}
    for concepto in cfdi.get("ConceptosDetalle") or ():
        iedu = concepto.get("Complemento") or {}
        if iedu.get("tipo") != "iedu":
            continue
        curp = iedu.get("CURP", "")
        importe = _num(concepto.get("Importe")) - _num(concepto.get("Descuento"))
        _n, _v, previo = salida.get(curp, ("", "", 0.0))
        salida[curp] = (iedu.get("nombreAlumno", ""),
                        iedu.get("nivelEducativo", ""), previo + importe)
    return salida


def _iedu_de(cfdi, curp=None):
    for concepto in cfdi.get("ConceptosDetalle") or ():
        iedu = concepto.get("Complemento") or {}
        if iedu.get("tipo") == "iedu" and (curp is None or iedu.get("CURP") == curp):
            return iedu
    return None


def clasificar(cfdi, ctx, es_nota_credito=False):
    """Las filas de tblAnDed de UN CFDI (una por alumno si hay varios)."""
    uuid = str(cfdi.get("UUID", "")).strip().upper()
    metodo = _codigo(cfdi.get("Metodo de Pago"))
    pagos = ctx.pagos.get(uuid, [])
    pagos_anio = [p for p in pagos
                  if p.get("mes") and p["mes"][0] == ctx.ejercicio]
    if metodo == "PPD":
        forma = pagos_anio[0].get("forma_codigo") if pagos_anio else None
    else:
        forma = _codigo(cfdi.get("FormaDePago"))
    total = _a_mxn(cfdi.get("Total"), cfdi.get("Tipo De Cambio", 1.0))
    tipo, pagado, aviso = "pue", total, ""
    if es_nota_credito:
        tipo, pagado = "nc", -total
    elif metodo == "PPD":
        pagado = min(total, sum(p["imp_pagado_mxn"] for p in pagos_anio))
        moneda = str(cfdi.get("Moneda") or "MXN").upper()
        tipo = "ppd" if moneda in ("MXN", "") else "constante"
        if tipo == "constante":
            aviso = f"CFDI {uuid[:8]} en {moneda}: el pagado va como valor fijo."

    base = dict(
        uuid=uuid, fecha=_fecha(cfdi.get("Fecha Emision")),
        emisor=cfdi.get("Nombre Emisor") or cfdi.get("RFC Emisor") or "",
        concepto=(cfdi.get("Conceptos") or "")[:80],
        uso=cfdi.get("UsoCFDI") or "", forma_pago=forma or "",
        cancelado=esta_cancelado(cfdi), aviso=aviso)

    alumnos = alumnos_de(cfdi)
    if len(alumnos) > 1 and not es_nota_credito:
        filas = []
        for curp, (_nombre, _nivel, importe) in alumnos.items():
            rubro, propuesta, motivo = _proponer(cfdi, forma, pagos_anio, ctx,
                                                 _iedu_de(cfdi, curp))
            filas.append(FilaDeduccion(
                clave=f"{uuid}|{curp}", pagado=importe, rubro=rubro,
                propuesta=propuesta, motivo=motivo, curp=curp,
                pagado_tipo="constante", **base))
        return filas
    curp = next(iter(alumnos), "")
    rubro, propuesta, motivo = _proponer(cfdi, forma, pagos_anio, ctx,
                                         _iedu_de(cfdi))
    if es_nota_credito:
        motivo = "Nota de crédito: resta. " + motivo
    desglose, fraccion = None, 1.0
    if rubro == "GMM" and not es_nota_credito:
        desglose = anual_gmm.desglosar(cfdi, normalizar)
        fraccion = desglose.fraccion
    return [FilaDeduccion(clave=uuid, pagado=pagado, rubro=rubro,
                          propuesta=propuesta, motivo=motivo, curp=curp,
                          pagado_tipo=tipo, gmm=desglose, fraccion=fraccion,
                          **base)]


def clasificar_nota_suelta(cfdi, ctx, motivo):
    """Nota de credito que no se puede restar sola: queda "Revisar"."""
    uuid = str(cfdi.get("UUID", "")).strip().upper()
    rubro = RUBRO_POR_USO.get(_codigo(cfdi.get("UsoCFDI")) or "", "MED")
    total = _a_mxn(cfdi.get("Total"), cfdi.get("Tipo De Cambio", 1.0))
    return FilaDeduccion(
        clave=uuid, uuid=uuid, fecha=_fecha(cfdi.get("Fecha Emision")),
        emisor=cfdi.get("Nombre Emisor") or cfdi.get("RFC Emisor") or "",
        concepto=(cfdi.get("Conceptos") or "")[:80],
        uso=cfdi.get("UsoCFDI") or "",
        forma_pago=_codigo(cfdi.get("FormaDePago")) or "", pagado=-total,
        rubro=rubro, propuesta="Revisar",
        motivo=_con_cita(motivo, "J_NC"), pagado_tipo="nc",
        cancelado=esta_cancelado(cfdi))


def clasificar_nomina(llave, concepto, clave_sat, importe, patron, fecha):
    """Fila para un descuento de nomina que puede ser deducible, o None."""
    texto = normalizar(concepto)
    if clave_sat == "007":          # pension alimenticia
        return None
    if _TEXTO_GMM.search(texto):
        rubro, motivo = "GMM", _con_cita(
            "Descontado en nómina. Falta el CFDI de la aseguradora a tu nombre",
            "GMM")
    elif "PENSION" in texto or "RETIRO" in texto:
        rubro, motivo = "PPR", _con_cita(
            "Descontado en nómina. Solo si es aportación voluntaria a un plan "
            "que cumple el art. 151-V y tienes el comprobante", "PPR_PCT")
    else:
        return None
    return FilaDeduccion(
        clave=f"NOM|{llave}", uuid="", fecha=fecha, emisor=patron,
        concepto=concepto[:80], uso="Nómina", forma_pago="", pagado=importe,
        rubro=rubro, propuesta="Revisar", motivo=motivo, fuente="nomina",
        pagado_tipo="nomina", llave=llave)
