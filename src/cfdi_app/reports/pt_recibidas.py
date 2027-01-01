# --- cfdi_app/reports/pt_recibidas.py ---
"""Papel de Trabajo — RECIBIDAS (F2.8 etapa 1, ROADMAP §17.4).

Analisis de egresos por flujo de efectivo: clasifica cada CFDI RECIBIDO
(donde el cliente es el receptor) segun deducibilidad e IVA acreditable, y
arma el resumen mensual. Todo PURO y probable sin Excel.

Reglas y fundamentos (ROADMAP §17.2 + reglas del despacho de Ivan):
  R1  Pagos > $2,000 deben ser bancarizados para deducir . LISR 27-III (PM),
      147-IV (PF).
  R2  Combustible: bancarizado SIEMPRE, sin umbral . LISR 27-III parr. 2.
  R3  IVA acreditable solo cuando efectivamente pagado en el mes . LIVA 5-III.
  R6  Bancarizado por catalogo c_FormaPago: Si = 02,03,04,05,06,28,29;
      No = 01 y resto; 99 = indeterminado . docs/catalogos_filtrados.md.
  R7  PPD se considera pagado solo con su REP; el mes lo da FechaPago; la
      forma real es FormaDePagoP del REP . CFF/Anexo 20; RMF 2026 2.7.1.32
      (REP a mas tardar el 5o dia natural del mes siguiente al pago).
  R8  Combustible se identifica por concepto: ClaveProdServ familia 1510.
  XAXX  CFDI a RFC generico XAXX010101000 = NO deducible, IVA NO acreditable
        . CFF 29-A-IV, LISR 27-III, LIVA 5-II (regla dura del despacho).

Nota D22: el CFDI declara, solo el banco confirma. Este PT es proyeccion
estimada; la columna manual "Conciliado banco" (hoja detalle) es la respuesta
practica y la agrega el exporter, no esta capa.

Nota 2026-07-25 (feedback real, distincion clave): XAXX en una factura
EMITIDA por el sujeto es un ingreso (facilidad de "factura global" para
publico en general, PT-Emitidas etapa 2) - NUNCA se confunde con esto. Un
XAXX en una factura RECIBIDA (el sujeto es el que gasta) es harina de otro
costal: si viene del SAT, el propio SAT ya filtro por el RFC del sujeto y
un XAXX-receptor simplemente no aparece. Pero si el lote entra por
"Abrir XMLs sueltos..." con XML que llegaron por otra via (el proveedor se
lo mando directo, autofacturacion tipo CFE, o un contador que bajo TODO su
correo sin el filtro que aplica el SAT), SI puede aparecer un gasto
facturado por error a XAXX en vez de al RFC del sujeto - y ese gasto no
debe desaparecer en silencio del PT, debe verse marcado en rojo. Ver
separar_recibidas() para el rescate y su candado (emisor != sujeto) que
evita confundirlo con una global propia.
"""
from datetime import datetime

# --- Catalogos y umbrales (con fundamento) ---------------------------------

RFC_GENERICO = "XAXX010101000"          # publico en general (CFF 29-A-IV)
RFC_GENERICO_EXTRANJERO = "XEXX010101000"  # residente en el extranjero

# c_FormaPago consideradas bancarizadas (R6). 06 "Dinero electronico" entra
# por catalogo aunque LISR 27-III no lo nombre textual (nota de borde (a) del
# ROADMAP §17.2) - se documenta en la hoja Fundamentos.
FORMAS_BANCARIZADAS = frozenset({"02", "03", "04", "05", "06", "28", "29"})
FORMA_POR_DEFINIR = "99"                # legitimo en PPD, anomalia en PUE
FORMA_EFECTIVO = "01"

# Umbral de bancarizacion obligatoria (R1). Se compara contra el MONTO TOTAL
# pagado con IVA incluido (decision del dueno 2026-07-25, ROADMAP §17.7 p.4).
UMBRAL_BANCARIZACION = 2000.0

# Combustible por ClaveProdServ: familia 1510 (R8). Un concepto es combustible
# si su ClaveProdServ (8 digitos) empieza con esta familia (4 digitos).
FAMILIA_COMBUSTIBLE = "1510"

# F2.10 etapa 4 (D57): forma de pago efectiva de las CARGAS de un estado de
# cuenta de combustible de monedero = "05 - Monedero electronico" (bancarizada
# por catalogo, docs/catalogos_filtrados.md). La FormaPago del CFDI del emisor
# del monedero (p. ej. "03") es la de la COMISION, no la de la gasolina.
FORMA_MONEDERO = "05"

_FUENTE_RMF_3317 = ("RMF 2026, regla 3.3.1.7 (texto oficial proporcionado por "
                    "el dueño el 2026-10-28 desde la pagina del SAT; cotejar "
                    "con el DOF para dictamen)")

# Fundamentos de la etapa 4 (F2.10 diseño §8.1, D56). `cita` None = PENDIENTE
# DE VERIFICAR: ninguna cita se escribe de memoria (§13.1 / D32). Mientras
# ALGUNA cita sea None, las cifras del monedero se MUESTRAN pero NO se suman al
# IVA acreditable (semaforo ambar). Llenar la cita es el unico cambio que hace
# falta para pasar a verde.
#   (id, criterio, cita)
FUNDAMENTOS_ECC = [
    ("F1",
     "El combustible adquirido con monedero electrónico autorizado por el SAT "
     "se comprueba con el CFDI y el complemento de estado de cuenta de "
     "combustibles del emisor del monedero; las estaciones de servicio no "
     "emiten CFDI al cliente por esas operaciones.",
     _FUENTE_RMF_3317 + ", párr. 1: \"…podrán comprobar la erogación de las "
     "comisiones y otros cargos que cobre el emisor del monedero electrónico "
     "por sus servicios, así como el pago por la adquisición de combustibles, "
     "con el CFDI y el complemento de estado de cuenta de combustibles para "
     "monederos electrónicos autorizados por el SAT, respectivamente…, por lo "
     "que las estaciones de servicio no deberán emitir el CFDI a los clientes "
     "adquirentes de combustibles, por las operaciones que se realicen a "
     "través de monederos electrónicos autorizados por el SAT.\""),
    ("F2",
     "El pago con monedero electrónico cumple el requisito de pago bancarizado "
     "del combustible (LISR art. 27, fr. III, párr. 2).",
     None),  # La regla 3.3.1.6/3.3.1.7 se emite "para los efectos del 27-III
             # primer y segundo párrafos", pero NO dice textualmente que el
             # monedero sea medio de pago bancarizado: falta el texto de la ley.
    ("F3",
     "La deducción y el acreditamiento de los impuestos trasladados proceden "
     "hasta contar con el CFDI y el complemento, y hasta por el monto que "
     "ampare el complemento.",
     _FUENTE_RMF_3317 + ", párr. 2: \"La deducción por la adquisición de "
     "combustibles, así como el acreditamiento de los impuestos trasladados "
     "podrá realizarse hasta que el contribuyente adquirente del combustible, "
     "cuente con el CFDI y el complemento a que se refiere el párrafo anterior "
     "y hasta por el monto que ampare el citado complemento.\""),
    ("F4",
     "Requisito del permiso de la Ley de Hidrocarburos para deducir "
     "combustible (D32) y cómo se cumple con monedero.",
     None),  # El texto de la regla 3.3.1.7 no lo menciona.
]


def ecc_fundamentado():
    """True solo si TODOS los fundamentos F1-F4 tienen cita verificada."""
    return all(cita is not None for _, _, cita in FUNDAMENTOS_ECC)


# --- Estatus de deducibilidad (para el semaforo del detalle) ---------------
# El color lo aplica el exporter; aqui solo se nombra el estatus y su nivel.

ESTATUS_DEDUCIBLE = "Deducible"
ESTATUS_NO_DED_GENERICO = "No deducible: receptor genérico (XAXX)"
ESTATUS_NO_DED_COMBUSTIBLE = "No deducible: combustible en efectivo"
ESTATUS_NO_DED_EFECTIVO = "No deducible: efectivo > $2,000"
ESTATUS_PROVISIONADO = "Provisionado: PPD sin REP en el lote"
ESTATUS_INDETERMINADO = "Indeterminado: forma de pago 99"
# D59 (F2.11): un CFDI cancelado ante el SAT NUNCA suma al PT; sigue visible
# en el Detalle para que el contador lo vea.
ESTATUS_CANCELADO = "Cancelado, excluido"
# D62: CFDI con total 0 (p. ej. SubTotal 0.01 menos Descuento 0.01): no aporta
# a ninguna suma; se muestra en ambar para que el contador lo vea.
ESTATUS_SIN_IMPORTE = "Sin importe"
# D63: reexpedicion (TipoRelacion 04) cuyo CFDI original NO esta en el lote: el
# pago ya se acredito/dedujo en el mes del original, aqui se muestra pero no
# suma a NADA (ni IVA).
ESTATUS_REEXPEDICION = "Reexpedición de pago anterior"
TIPO_RELACION_REEXPEDICION = "04"
# Limite conocido: el parser solo captura el PRIMER CfdiRelacionado.
# D62: etiqueta (columna Metodo del Detalle) de un REP recibido cuya factura
# NO esta en el lote (p. ej. pago de noviembre de una factura de octubre).
ETIQUETA_REP_FUERA = "REP de factura fuera del lote"

# Valores de la columna "Estado SAT" (los escribe sat_status; se repiten aqui
# como texto para que esta capa pura no dependa de la red).
ESTADO_SAT_CANCELADO = "Cancelado"
_ESTADOS_SAT_SIN_VERIFICAR = ("", "error")

# D62: alerta de retencion de IVA (regla del dueno). Persona moral (RFC de 12)
# que recibe de una persona fisica (RFC de 13) un concepto sujeto a retencion
# y el CFDI no trae IVA retenido. Prefijos de ClaveProdServ (LIVA 1o.-A fr. II).
# 7214170 = renta de equipo sin operador (confirmado por el dueno).
CLAVES_RETENCION_IVA = (
    "7214170",
)
# PENDIENTE: el dueño debe dar las ClaveProdServ de las demas categorias de
# LIVA 1o.-A fr. II; NO se agregan codigos de memoria:
#   - servicios profesionales independientes (inciso a)
#   - autotransporte terrestre de bienes (inciso c)
#   - comisionistas (inciso d)
# 72102900 (servicio con operador, regimen 612) NO debe disparar la alerta.
_FRACCION_RETENCION = 2.0 / 3.0   # retencion = 2/3 del IVA trasladado

# Estatus de las CARGAS de un estado de cuenta de monedero (F2.10 etapa 4).
# Si la comision del CFDI es XAXX o PPD sin REP, las cargas heredan ese estatus.
ESTATUS_ECC_DEDUCIBLE = "Combustible monedero: deducible"
ESTATUS_ECC_PENDIENTE = (
    "Combustible monedero: pendiente de verificar fundamento")

# Estatus que el Detalle muestra pero que NO suman a nada (ni a la conciliacion).
ESTATUS_EXCLUIDOS = (ESTATUS_CANCELADO, ESTATUS_REEXPEDICION, ESTATUS_SIN_IMPORTE)

# Nivel de semaforo por estatus (el exporter traduce a color).
NIVEL_VERDE = "verde"
NIVEL_ROJO = "rojo"
NIVEL_AMBAR = "ambar"

ESTATUS_NIVEL = {
    ESTATUS_CANCELADO: NIVEL_ROJO,
    ESTATUS_SIN_IMPORTE: NIVEL_AMBAR,
    ESTATUS_REEXPEDICION: NIVEL_AMBAR,
    ESTATUS_DEDUCIBLE: NIVEL_VERDE,
    ESTATUS_NO_DED_GENERICO: NIVEL_ROJO,
    ESTATUS_NO_DED_COMBUSTIBLE: NIVEL_ROJO,
    ESTATUS_NO_DED_EFECTIVO: NIVEL_ROJO,
    ESTATUS_PROVISIONADO: NIVEL_AMBAR,
    ESTATUS_INDETERMINADO: NIVEL_AMBAR,
    ESTATUS_ECC_DEDUCIBLE: NIVEL_VERDE,
    ESTATUS_ECC_PENDIENTE: NIVEL_AMBAR,
}


# --- Helpers de extraccion (los parsers formatean "codigo - etiqueta") ------

def _codigo(valor):
    """De 'PUE - Pago en una...' o '01 - Efectivo' devuelve el codigo suelto
    ('PUE', '01'). None/'' -> None."""
    if not valor:
        return None
    return str(valor).split(" - ", 1)[0].strip() or None


def _mes_de(fecha_str):
    """(anio, mes) desde una fecha ya formateada por el parser. Facturas usan
    'DD/MM/YYYY'; los REP usan 'DD/MM/YYYY HH:MM:SS'. None si no se puede."""
    if not fecha_str:
        return None
    texto = str(fecha_str).strip().split(" ", 1)[0]  # descarta la hora si viene
    try:
        dt = datetime.strptime(texto, "%d/%m/%Y")
        return (dt.year, dt.month)
    except ValueError:
        return None


def _num(valor, default=0.0):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return default


def esta_cancelado(registro):
    """D59: True si el CFDI esta Cancelado ante el SAT (columna Estado SAT)."""
    estado = str((registro or {}).get("Estado SAT") or "").strip().lower()
    return estado == ESTADO_SAT_CANCELADO.lower()


def estatus_sin_verificar(records):
    """D59: cuantos CFDI (facturas, NC, REP) tienen Estado SAT vacio o Error,
    es decir, no se pudo saber si estan cancelados."""
    n = 0
    for r in records or []:
        estado = str(r.get("Estado SAT") or "").strip().lower()
        if estado in _ESTADOS_SAT_SIN_VERIFICAR:
            n += 1
    return n


def uuids_del_lote(parsed_data_list):
    """UUID (mayusculas) de todos los comprobantes tipo Invoice del lote."""
    return {str(d.get("UUID", "")).strip().upper()
            for d in parsed_data_list or []
            if d.get("CFDI_Type") == "Invoice" and d.get("UUID")}


def es_reexpedicion(cfdi):
    """D63 (compartido por PT-Recibidas y PT-Emitidas): CFDI con
    TipoRelacion 04 (sustitucion de los CFDI previos)."""
    return _codigo(cfdi.get("Tipo Relacion")) == TIPO_RELACION_REEXPEDICION


def reexpedicion_fuera_del_lote(cfdi, uuids_lote):
    """D63: reexpedicion cuyo UUID original NO esta en el lote. Si el original
    SI esta, el sustituto cuenta normal (el original deberia venir Cancelado y
    D59 lo saca). `uuids_lote` None = no se sabe -> False."""
    if uuids_lote is None or not es_reexpedicion(cfdi):
        return False
    original = str(cfdi.get("UUID Relacion") or "").strip().upper()
    return bool(original) and original not in uuids_lote


def _iva_factura(cfdi):
    """D62: IVA trasladado total = tasa 16% + tasa 8% (frontera)."""
    return _num(cfdi.get("IVA 16%")) + _num(cfdi.get("IVA 8%"))


def _suma_claves(registro, prefijo, sufijo):
    """Suma las columnas del REP `<prefijo>...<sufijo>` (p. ej. todas las
    'Ret IVA * Importe')."""
    return sum(_num(v) for k, v in registro.items()
               if k.startswith(prefijo) and k.endswith(sufijo))


def alerta_retencion_iva(factura, rfc_sujeto):
    """D62: texto de alerta si falta la retencion de IVA, o ''. Persona moral
    sujeto (RFC 12) + emisor persona fisica (RFC 13) + Retenido IVA == 0 +
    algun concepto en CLAVES_RETENCION_IVA. Esperado = 2/3 del IVA
    trasladado (16% -> 10.6667%, 8% -> 5.3333% de la base)."""
    emisor = str(factura.get("RFC Emisor") or "")
    if len(str(rfc_sujeto or "")) != 12 or len(emisor) != 13:
        return ""
    if abs(_num(factura.get("Retenido IVA"))) >= 0.005:
        return ""
    aplica = any(
        str(c.get("ClaveProdServ", "")).strip().startswith(CLAVES_RETENCION_IVA)
        for c in factura.get("ConceptosDetalle") or [])
    if not aplica:
        return ""
    esperado = _a_mxn(_iva_factura(factura) * _FRACCION_RETENCION,
                      factura.get("Tipo De Cambio", 1.0))
    if esperado < 0.005:
        return ""
    return f"Falta retención de IVA (esperada {esperado:,.2f})"


def _a_mxn(importe, tipo_cambio):
    """Normaliza a MXN (importe x tipo de cambio). El parser ya default-ea el
    tipo de cambio a 1.0 para MXN (ROADMAP §17.3)."""
    return _num(importe) * _num(tipo_cambio, 1.0)


def factor_a_mxn_pago(pago):
    """Factor para pasar a MXN un importe de un DoctoRelacionado de REP
    (Pagos 2.0). ImpPagado e IVA vienen en la MONEDA DEL DOCUMENTO (MonedaDR);
    EquivalenciaDR = unidades de MonedaDR por 1 unidad de MonedaP, y
    TipoCambioP = MXN por 1 unidad de MonedaP. Entonces
        MXN = importe / EquivalenciaDR * TipoCambioP.
    Pagos 2.0 NO tiene TipoCambioDR (el codigo anterior lo leia y por eso un
    documento en USD se tomaba como pesos: octubre 2026, 41 mil MXN de
    menos). Si falta EquivalenciaDR/TipoCambioP se asume 1 (documento y pago
    en la misma moneda). Compatibilidad: se acepta un TipoCambioDR legado."""
    equivalencia = _num(pago.get("EquivalenciaDR"), 0.0)
    if equivalencia > 0:
        tipo_cambio_p = _num(pago.get("TipoCambioP"), 1.0) or 1.0
        return tipo_cambio_p / equivalencia
    legado = _num(pago.get("TipoCambioDR"), 0.0)
    return legado if legado > 0 else 1.0


def es_bancarizada(forma_codigo):
    """R6: True si la forma de pago es bancarizada por catalogo."""
    return forma_codigo in FORMAS_BANCARIZADAS


def es_combustible(conceptos_detalle):
    """R8: True si ALGUN concepto es de la familia 1510 (combustible)."""
    for concepto in conceptos_detalle or []:
        clave = str(concepto.get("ClaveProdServ", "")).strip()
        if clave.startswith(FAMILIA_COMBUSTIBLE):
            return True
    return False


# --- Determinacion del sujeto del lote -------------------------------------

def _ecc_totales(factura, tc):
    """Sumas de las cargas del complemento EstadoDeCuentaCombustible, en MXN.
    Todo en cero si el CFDI no lo trae."""
    ecc = factura.get("EstadoCuentaCombustible") or {}
    cargas = ecc.get("Conceptos") or []
    importe = iva = litros = 0.0
    for c in cargas:
        importe += _num(c.get("Importe"))
        litros += _num(c.get("Cantidad"))
        iva += sum(_num(t.get("Importe")) for t in (c.get("Traslados") or [])
                   if t.get("Impuesto") in ("IVA", "002"))
    return {
        "ecc_cargas": len(cargas),
        "ecc_litros": round(litros, 2),
        "ecc_importe_mxn": _a_mxn(importe, tc),
        "ecc_iva_mxn": _a_mxn(iva, tc),
        "ecc_total_mxn": _a_mxn(importe + iva, tc),
    }


def _estatus_ecc(estatus_comision, cargas):
    """Estatus de las cargas. Heredan los bloqueos de la comision (receptor
    generico, PPD sin REP: el CFDI entero esta en esa situacion); si no, verde
    solo cuando F1-F4 estan verificados, ambar mientras falte alguno."""
    if not cargas:
        return ""
    if estatus_comision in (ESTATUS_NO_DED_GENERICO, ESTATUS_PROVISIONADO,
                            ESTATUS_CANCELADO, ESTATUS_SIN_IMPORTE,
                            ESTATUS_REEXPEDICION):
        return estatus_comision
    return ESTATUS_ECC_DEDUCIBLE if ecc_fundamentado() else ESTATUS_ECC_PENDIENTE


def _partes(cfdi):
    """RFCs (emisor y receptor) que intervienen en un CFDI, sin importar el
    tipo (factura/nomina/pago usan claves distintas)."""
    partes = set()
    for clave in ("RFC Emisor", "RFC Emisor CFDI"):
        rfc = cfdi.get(clave)
        if rfc:
            partes.add(rfc)
    for clave in ("RFC Receptor", "RFC Receptor CFDI"):
        rfc = cfdi.get(clave)
        if rfc:
            partes.add(rfc)
    return partes


def determinar_rfc_sujeto(parsed_data_list):
    """RFC que se esta analizando: el que aparece (como emisor o receptor) en
    TODOS los CFDI del lote. Una carga de boveda es SIEMPRE de un solo RFC
    (regla dura D21), asi que ese RFC existe. Si hubiera varios candidatos
    (lote ad-hoc mezclado), gana el que mas veces sea RECEPTOR - el sujeto de
    un analisis de RECIBIDAS es quien recibe. None si el lote esta vacio."""
    if not parsed_data_list:
        return None

    n = len(parsed_data_list)
    aparece_en = {}
    veces_receptor = {}
    for cfdi in parsed_data_list:
        for rfc in _partes(cfdi):
            aparece_en[rfc] = aparece_en.get(rfc, 0) + 1
        receptor = cfdi.get("RFC Receptor") or cfdi.get("RFC Receptor CFDI")
        if receptor:
            veces_receptor[receptor] = veces_receptor.get(receptor, 0) + 1

    presentes_en_todos = [rfc for rfc, veces in aparece_en.items() if veces == n]
    candidatos = presentes_en_todos or list(aparece_en.keys())
    # XAXX/XEXX (publico en general / extranjero) NUNCA es "el sujeto" del
    # analisis - es un RFC generico, no un contribuyente real. Sin este
    # candado, un lote con varios CFDI mal facturados a XAXX (el caso que
    # este mismo cambio empieza a rescatar en separar_recibidas) podria
    # ganarle al sujeto real si aparece como receptor mas veces que el.
    candidatos_validos = [r for r in candidatos
                          if r not in (RFC_GENERICO, RFC_GENERICO_EXTRANJERO)]
    candidatos = candidatos_validos or candidatos  # no dejar la lista vacia

    # Desempate estable: primero por veces-receptor, luego alfabetico.
    return max(candidatos, key=lambda r: (veces_receptor.get(r, 0), r))


# --- Indexado de pagos (REP) por factura PPD -------------------------------

def indexar_pagos_por_uuid(pagos_data):
    """{UUID de factura PPD -> lista de dicts de pago}. Cada REP trae, por
    DoctoRelacionado, el 'IdDocumento Relacionado' = UUID de la factura PPD que
    liquida (R7). Se normaliza a MXN y se guarda el mes del pago (FechaPago) y
    la forma de pago real del REP (FormaDePagoP)."""
    indice = {}
    for pago in pagos_data or []:
        if esta_cancelado(pago):
            continue  # D59: un REP cancelado no es un pago
        uuid_factura = str(pago.get("IdDocumento Relacionado", "")).strip().upper()
        if not uuid_factura:
            continue
        tc = factor_a_mxn_pago(pago)
        registro = {
            "mes": _mes_de(pago.get("FechaPago")),
            "imp_pagado_mxn": _a_mxn(pago.get("ImpPagado"), tc),
            "iva_mxn": _a_mxn(_num(pago.get("IVA 16 Importe"))
                              + _num(pago.get("IVA 8 Importe")), tc),
            "ret_iva_mxn": _a_mxn(_suma_claves(pago, "Ret IVA ", " Importe"), tc),
            "ret_isr_mxn": _a_mxn(_suma_claves(pago, "Ret ISR ", " Importe"), tc),
            "forma_codigo": _codigo(pago.get("FormaDePagoP")),
            "num_parcialidad": pago.get("NumParcialidad"),
            "imp_saldo_insoluto_mxn": _a_mxn(pago.get("ImpSaldoInsoluto"), tc),
        }
        indice.setdefault(uuid_factura, []).append(registro)
    return indice


# --- Clasificacion por CFDI recibido ---------------------------------------

def _forma_efectiva(metodo, forma_factura, pagos):
    """Forma de pago que REALMENTE aplica (R7): en PUE es la de la factura; en
    PPD es la del REP (la factura PPD no la declara). Devuelve
    (forma_codigo, tiene_rep)."""
    if metodo == "PPD":
        if pagos:
            return pagos[0].get("forma_codigo"), True
        return None, False
    return forma_factura, True  # PUE (o sin metodo): la de la factura


def clasificar_recibida(factura, indice_pagos, rfc_sujeto=None, uuids_lote=None):
    """Clasifica UNA factura recibida (tipo I). Devuelve un dict con los datos
    base + campos derivados + estatus + nivel de semaforo. No decide color
    (eso es del exporter)."""
    uuid = str(factura.get("UUID", "")).strip().upper()
    receptor = factura.get("RFC Receptor") or ""
    metodo = _codigo(factura.get("Metodo de Pago"))       # PUE / PPD
    forma_factura = _codigo(factura.get("FormaDePago"))    # 01..99
    tc = factura.get("Tipo De Cambio", 1.0)

    total_mxn = _a_mxn(factura.get("Total"), tc)
    iva_mxn = _a_mxn(_iva_factura(factura), tc)
    combustible = es_combustible(factura.get("ConceptosDetalle"))
    pagos = indice_pagos.get(uuid, []) if uuid else []
    forma_efectiva, tiene_rep = _forma_efectiva(metodo, forma_factura, pagos)

    estatus = _estatus(
        receptor=receptor, metodo=metodo, forma_efectiva=forma_efectiva,
        tiene_rep=tiene_rep, total_mxn=total_mxn, combustible=combustible,
        cancelado=esta_cancelado(factura),
        reexpedicion=reexpedicion_fuera_del_lote(factura, uuids_lote))

    ecc = _ecc_totales(factura, tc)
    ecc_estatus = _estatus_ecc(estatus, ecc["ecc_cargas"])
    ecc_nivel = ESTATUS_NIVEL[ecc_estatus] if ecc_estatus else ""
    mes_emision = _mes_de(factura.get("Fecha Emision"))
    mes_timbrado = _mes_de(factura.get("Fecha Timbrado"))

    return {
        "uuid": uuid,
        "mes": mes_emision,
        "fecha_emision": factura.get("Fecha Emision"),
        "rfc_emisor": factura.get("RFC Emisor"),
        "nombre_emisor": factura.get("Nombre Emisor"),
        "metodo": metodo,
        "forma_factura": forma_factura,
        "forma_efectiva": forma_efectiva,
        "es_combustible": combustible,
        "es_bancarizada": es_bancarizada(forma_efectiva),
        "tiene_rep": tiene_rep,
        "subtotal_mxn": _a_mxn(factura.get("SubTotal"), tc),
        "iva_mxn": iva_mxn,
        "total_mxn": total_mxn,
        "pagos": pagos,
        "estatus": estatus,
        "nivel": ESTATUS_NIVEL[estatus],
        # --- F2.10 etapa 4 (D58: solo claves NUEVAS; ninguna anterior cambia)
        "factura": factura.get("Factura") or "",
        **ecc,
        "ecc_estatus": ecc_estatus,
        "ecc_nivel": ecc_nivel,
        # El IVA del monedero solo cuenta como acreditable con fundamento
        # completo (D56); mientras tanto se muestra pero no se suma.
        "ecc_iva_acreditable_mxn": (
            ecc["ecc_iva_mxn"] if ecc_estatus == ESTATUS_ECC_DEDUCIBLE else 0.0),
        "mes_timbrado": mes_timbrado,
        # F3: "hasta que cuente con el CFDI y el complemento" - si el timbrado
        # cae en otro mes que la emision, el contador debe verlo.
        "ecc_timbrado_otro_mes": bool(
            ecc["ecc_cargas"] and mes_timbrado and mes_emision
            and mes_timbrado != mes_emision),
        "posible_duplicado_monedero": "",
        # --- F2.11 (D62): retenciones y alerta, claves NUEVAS al final
        "retenido_iva_mxn": _a_mxn(factura.get("Retenido IVA"), tc),
        "retenido_isr_mxn": _a_mxn(factura.get("Retenido ISR"), tc),
        "alerta_retencion_iva": alerta_retencion_iva(factura, rfc_sujeto),
        "es_rep_huerfano": False,
        # --- F2.11 (D63): visibilidad de reexpediciones, claves NUEVAS
        "tipo_relacion": _codigo(factura.get("Tipo Relacion")) or "",
        "uuid_original": str(factura.get("UUID Relacion") or "").strip().upper(),
        "es_reexpedicion": es_reexpedicion(factura),
    }


def _estatus(receptor, metodo, forma_efectiva, tiene_rep, total_mxn, combustible,
             cancelado=False, reexpedicion=False):
    """Maquina de decision, en orden de prioridad (mas duro/especifico gana).
    Cada rama cita su regla."""
    # D59: cancelado ante el SAT gana sobre todo lo demas.
    if cancelado:
        return ESTATUS_CANCELADO

    # D62: total cero -> no aporta a nada.
    if abs(total_mxn) < 0.005:
        return ESTATUS_SIN_IMPORTE

    # D63: reexpedicion de un pago anterior (original fuera del lote).
    if reexpedicion:
        return ESTATUS_REEXPEDICION

    # XAXX: receptor generico -> no deducible pase lo que pase (CFF 29-A-IV).
    if receptor in (RFC_GENERICO, RFC_GENERICO_EXTRANJERO):
        return ESTATUS_NO_DED_GENERICO

    # PPD sin REP en el lote: aun no es deducible/acreditable (R7). Ambar - no
    # es un error, es que falta el REP; jamas desaparece en silencio.
    if metodo == "PPD" and not tiene_rep:
        return ESTATUS_PROVISIONADO

    # Combustible pagado en efectivo: no deducible sin umbral (R2/R8).
    if combustible and forma_efectiva == FORMA_EFECTIVO:
        return ESTATUS_NO_DED_COMBUSTIBLE

    # Efectivo por arriba del umbral: no deducible (R1).
    if forma_efectiva == FORMA_EFECTIVO and total_mxn > UMBRAL_BANCARIZACION:
        return ESTATUS_NO_DED_EFECTIVO

    # Forma 99 en un pago que ya deberia tenerla definida: indeterminado.
    if forma_efectiva == FORMA_POR_DEFINIR:
        return ESTATUS_INDETERMINADO

    return ESTATUS_DEDUCIBLE


# --- Separacion del lote: facturas recibidas vs notas de credito ------------

# TipoRelacion que netea una NC contra la operacion original (D33): 01
# "Nota de credito de los documentos relacionados", 03 "Devolucion de
# mercancia...". El 07 (anticipos) se lista aparte, fuera del neteo.
TIPOS_RELACION_NETEO = frozenset({"01", "03"})


def _es_recibida(cfdi, rfc_sujeto):
    """True si el sujeto RECIBIO este CFDI (es un gasto suyo). Dos casos:

    1. El sujeto es el RECEPTOR directo (caso normal).
    2. El receptor es generico (XAXX/XEXX) pero el EMISOR no es el sujeto:
       un proveedor le facturo a "publico en general" por error y el sujeto
       de todos modos trae ese CFDI en su carpeta (se lo mando el proveedor,
       autofacturacion tipo CFE, o un contador que bajo TODO su correo sin
       el filtro que aplica el SAT al descargar). Estos NO deben desaparecer
       en silencio del PT: se rescatan aqui para que el clasificador los
       marque en rojo "no deducible: receptor generico" (2026-07-25,
       feedback real del dueño).

    El candado 'emisor != rfc_sujeto' evita que las PROPIAS facturas
    globales EMITIDAS por el sujeto (el se factura a XAXX a si mismo como
    emisor) se cuelen aqui como si fueran un gasto - esas son ingreso, van
    en PT-Emitidas (etapa 2), nunca en Recibidas."""
    if not rfc_sujeto:
        return False
    receptor = cfdi.get("RFC Receptor") or cfdi.get("RFC Receptor CFDI")
    if receptor == rfc_sujeto:
        return True
    emisor = cfdi.get("RFC Emisor") or cfdi.get("RFC Emisor CFDI")
    return receptor in (RFC_GENERICO, RFC_GENERICO_EXTRANJERO) and emisor != rfc_sujeto


def separar_recibidas(parsed_data_list, rfc_sujeto):
    """Parte el lote en (facturas_recibidas tipo I, notas_credito tipo E que
    netean). Solo CFDI donde el sujeto es receptor. Las NC con TipoRelacion
    fuera de 01/03 (p. ej. 07 anticipos) NO entran al neteo - se ignoran aqui
    y podrian listarse aparte en una etapa futura."""
    facturas, notas_credito = [], []
    for cfdi in parsed_data_list or []:
        if cfdi.get("CFDI_Type") != "Invoice" or not _es_recibida(cfdi, rfc_sujeto):
            continue
        tipo = cfdi.get("Tipo")
        if tipo == "NotaCredito":
            tipo_rel = str(cfdi.get("Tipo Relacion") or "").strip()
            uuid_rel = str(cfdi.get("UUID Relacion") or "").strip()
            if tipo_rel in TIPOS_RELACION_NETEO and uuid_rel:
                notas_credito.append(cfdi)
        else:  # "Factura" (tipo I) u otro ingreso ordinario
            facturas.append(cfdi)
    return facturas, notas_credito


def facturas_relacionadas(cfdi):
    """Los UUID que un CFDI dice relacionar, sin repetir y en mayusculas.

    CFDI 3.3 y registros viejos no traen la lista: se usa el primero."""
    lista = cfdi.get("UUIDs Relacionados") or [cfdi.get("UUID Relacion")]
    return [u for u in (str(x or "").strip().upper() for x in lista) if u]


def notas_sin_relacion(parsed_data_list, rfc_sujeto):
    """Las notas de credito recibidas que separar_recibidas NO netea (sin UUID
    relacionado o con otro tipo de relacion). No se restan solas, pero tampoco
    pueden desaparecer: el papel las muestra para que alguien las revise."""
    _, netean = separar_recibidas(parsed_data_list, rfc_sujeto)
    ya_incluidas = {id(nota) for nota in netean}
    return [cfdi for cfdi in parsed_data_list or []
            if cfdi.get("CFDI_Type") == "Invoice"
            and cfdi.get("Tipo") == "NotaCredito"
            and _es_recibida(cfdi, rfc_sujeto) and id(cfdi) not in ya_incluidas]


# --- Constructores del papel de trabajo ------------------------------------

def _rep_huerfanos(pagos_data, facturas, rfc_sujeto):
    """REP vigentes RECIBIDOS por el sujeto cuya factura NO esta entre las
    facturas del lote (D62)."""
    uuids = {str(f.get("UUID", "")).strip().upper() for f in facturas}
    salida = []
    for pago in pagos_data or []:
        if esta_cancelado(pago) or not _es_recibida(pago, rfc_sujeto):
            continue
        doc = str(pago.get("IdDocumento Relacionado", "")).strip().upper()
        if doc and doc in uuids:
            continue
        salida.append(pago)
    return salida


def _registro_rep_huerfano(pago):
    """Fila de Detalle para un REP de factura fuera del lote. Mismas claves
    que clasificar_recibida (el exporter las lee todas)."""
    tc = factor_a_mxn_pago(pago)
    pagado = _a_mxn(pago.get("ImpPagado"), tc)
    iva = _a_mxn(_num(pago.get("IVA 16 Importe"))
                 + _num(pago.get("IVA 8 Importe")), tc)
    forma = _codigo(pago.get("FormaDePagoP"))
    receptor = pago.get("RFC Receptor CFDI") or ""
    estatus = _estatus(receptor=receptor, metodo=None, forma_efectiva=forma,
                       tiene_rep=True, total_mxn=pagado, combustible=False)
    fecha = pago.get("FechaPago")
    return {
        # El parser de pagos guarda el UUID del REP en 'UUID CFDI'.
        "uuid": str(pago.get("UUID CFDI") or pago.get("UUID") or "").strip().upper(),
        "mes": _mes_de(fecha),
        "fecha_emision": fecha,
        "rfc_emisor": pago.get("RFC Emisor CFDI"),
        "nombre_emisor": pago.get("Nombre Emisor CFDI") or "",
        "metodo": ETIQUETA_REP_FUERA,
        "forma_factura": forma,
        "forma_efectiva": forma,
        "es_combustible": False,
        "es_bancarizada": es_bancarizada(forma),
        "tiene_rep": True,
        "subtotal_mxn": pagado - iva,
        "iva_mxn": iva,
        "total_mxn": pagado,
        "pagos": [],
        "estatus": estatus,
        "nivel": ESTATUS_NIVEL[estatus],
        "factura": "",
        "ecc_cargas": 0, "ecc_litros": 0.0, "ecc_importe_mxn": 0.0,
        "ecc_iva_mxn": 0.0, "ecc_total_mxn": 0.0,
        "ecc_estatus": "", "ecc_nivel": "", "ecc_iva_acreditable_mxn": 0.0,
        "mes_timbrado": None, "ecc_timbrado_otro_mes": False,
        "posible_duplicado_monedero": "",
        "retenido_iva_mxn": _a_mxn(_suma_claves(pago, "Ret IVA ", " Importe"), tc),
        "retenido_isr_mxn": _a_mxn(_suma_claves(pago, "Ret ISR ", " Importe"), tc),
        "alerta_retencion_iva": "",
        "es_rep_huerfano": True,
        "tipo_relacion": "", "uuid_original": "", "es_reexpedicion": False,
    }


def construir_detalle(parsed_data_list, rfc_sujeto=None, pagos_data=None):
    """Una fila clasificada por CADA factura recibida (tipo I) + una por cada
    REP recibido de una factura fuera del lote (D62). El rfc_sujeto y los
    pagos se infieren del lote si no se pasan (comodo para pruebas)."""
    if rfc_sujeto is None:
        rfc_sujeto = determinar_rfc_sujeto(parsed_data_list)
    if pagos_data is None:
        pagos_data = [d for d in (parsed_data_list or [])
                      if d.get("CFDI_Type") == "Pago"]
    indice = indexar_pagos_por_uuid(pagos_data)
    facturas, _ = separar_recibidas(parsed_data_list, rfc_sujeto)
    uuids_lote = uuids_del_lote(parsed_data_list)
    detalle = [clasificar_recibida(f, indice, rfc_sujeto, uuids_lote)
               for f in facturas]
    marcar_posibles_duplicados(detalle, facturas)
    detalle.extend(_registro_rep_huerfano(p)
                   for p in _rep_huerfanos(pagos_data, facturas, rfc_sujeto))
    return detalle


# --- Posible duplicado con un estado de cuenta de monedero (§8.3) ----------

TOLERANCIA_DUPLICADO = 0.05
VENTANA_DUPLICADO_DIAS = 31


def _fecha_carga(texto):
    try:
        return datetime.strptime(str(texto)[:10], "%Y-%m-%d")
    except ValueError:
        return None


def marcar_posibles_duplicados(detalle, facturas):
    """Advertencia, NO regla (§8.3): la regla 3.3.1.7 dice que las estaciones
    no deben emitir CFDI a quien compra con monedero. Si el detalle trae una
    factura de una estacion que aparece en las cargas de un estado de cuenta,
    por el mismo total (+-0.05) y emitida 0 a 31 dias despues de la carga, se
    marca con el folio del estado de cuenta. No cambia estatus ni resta nada:
    el contador decide."""
    cargas = []
    for f in facturas:
        tc = f.get("Tipo De Cambio", 1.0)
        for c in (f.get("EstadoCuentaCombustible") or {}).get("Conceptos") or []:
            fecha = _fecha_carga(c.get("Fecha"))
            iva = sum(_num(t.get("Importe")) for t in (c.get("Traslados") or [])
                      if t.get("Impuesto") in ("IVA", "002"))
            if fecha and c.get("Rfc"):
                cargas.append((c["Rfc"], fecha,
                               _a_mxn(_num(c.get("Importe")) + iva, tc),
                               f.get("Factura") or str(f.get("UUID") or "")))
    if not cargas:
        return
    for reg in detalle:
        emision = None
        texto = str(reg.get("fecha_emision") or "").strip().split(" ", 1)[0]
        try:
            emision = datetime.strptime(texto, "%d/%m/%Y")
        except ValueError:
            continue
        for rfc, fecha, total, folio in cargas:
            dias = (emision - fecha).days
            if (reg["rfc_emisor"] == rfc
                    and abs(reg["total_mxn"] - total) <= TOLERANCIA_DUPLICADO
                    and 0 <= dias <= VENTANA_DUPLICADO_DIAS):
                reg["posible_duplicado_monedero"] = folio
                break


def _mes_clave(anio_mes):
    return f"{anio_mes[0]:04d}-{anio_mes[1]:02d}" if anio_mes else "Sin fecha"


def _fila_resumen_vacia(mes_clave):
    return {
        "mes": mes_clave,
        "pue_bancarizado": 0.0,
        "pue_efectivo_deducible": 0.0,
        "pue_efectivo_no_deducible": 0.0,
        "combustible_no_deducible": 0.0,
        "ppd_facturado": 0.0,
        "ppd_pagado": 0.0,
        "ppd_provisionado": 0.0,
        "nc_recibidas": 0.0,
        "subtotal_neto": 0.0,
        "iva_neto": 0.0,
        "total_neto": 0.0,
        "iva_acreditable_estimado": 0.0,
        # F2.10 etapa 4 (D58): el monedero vive SOLO en estas claves nuevas.
        "combustible_monedero": 0.0,
        "iva_combustible_monedero": 0.0,
        "iva_monedero_acreditable": 0.0,
        # F2.11 (D62): columnas NUEVAS, al final.
        "rep_factura_otro_mes": 0.0,
        "retenido_iva": 0.0,
        "retenido_isr": 0.0,
    }


def construir_resumen_mensual(parsed_data_list, rfc_sujeto=None, pagos_data=None):
    """Una fila por mes/año (ROADMAP §17.4.1). Anclas temporales (D31):
    - PUE y PPD facturado -> mes de EMISION.
    - PPD pagado y su IVA acreditable -> mes de FechaPago del REP (flujo).
    - NC -> mes del evento (emision de la NC).
    Devuelve la lista ordenada por mes."""
    if rfc_sujeto is None:
        rfc_sujeto = determinar_rfc_sujeto(parsed_data_list)
    if pagos_data is None:
        pagos_data = [d for d in (parsed_data_list or [])
                      if d.get("CFDI_Type") == "Pago"]

    detalle = construir_detalle(parsed_data_list, rfc_sujeto, pagos_data)
    _, notas_credito = separar_recibidas(parsed_data_list, rfc_sujeto)

    filas = {}

    def fila(mes_clave):
        return filas.setdefault(mes_clave, _fila_resumen_vacia(mes_clave))

    for reg in detalle:
        if reg["estatus"] in (ESTATUS_CANCELADO, ESTATUS_SIN_IMPORTE,
                              ESTATUS_REEXPEDICION):
            continue  # D59/D62/D63: visible en el Detalle, fuera de toda suma
        if reg["es_rep_huerfano"]:
            # REP de factura fuera del lote: cuenta en el mes de FechaPago.
            f = fila(_mes_clave(reg["mes"]))
            f["ppd_pagado"] += reg["total_mxn"]
            f["rep_factura_otro_mes"] += reg["total_mxn"]
            f["retenido_iva"] += reg["retenido_iva_mxn"]
            f["retenido_isr"] += reg["retenido_isr_mxn"]
            if reg["estatus"] == ESTATUS_DEDUCIBLE:
                f["iva_acreditable_estimado"] += reg["iva_mxn"]
            continue
        mes_emision = _mes_clave(reg["mes"])
        f = fila(mes_emision)
        f["subtotal_neto"] += reg["subtotal_mxn"]
        f["total_neto"] += reg["total_mxn"]
        # Cargas del estado de cuenta de monedero: mes de emision del CFDI
        # (D51), en columnas propias.
        f["combustible_monedero"] += reg["ecc_total_mxn"]
        f["iva_combustible_monedero"] += reg["ecc_iva_mxn"]
        f["iva_monedero_acreditable"] += reg["ecc_iva_acreditable_mxn"]

        if reg["metodo"] == "PPD":
            f["ppd_facturado"] += reg["total_mxn"]
            pagado = sum(p["imp_pagado_mxn"] for p in reg["pagos"])
            f["ppd_provisionado"] += max(reg["total_mxn"] - pagado, 0.0)
            # Cada REP suma a SU mes (flujo), no al de emision.
            for p in reg["pagos"]:
                fp = fila(_mes_clave(p["mes"]))
                fp["ppd_pagado"] += p["imp_pagado_mxn"]
                fp["iva_acreditable_estimado"] += p["iva_mxn"]
                fp["retenido_iva"] += p["ret_iva_mxn"]
                fp["retenido_isr"] += p["ret_isr_mxn"]
        else:  # PUE (o sin metodo)
            f["iva_neto"] += reg["iva_mxn"]
            f["retenido_iva"] += reg["retenido_iva_mxn"]
            f["retenido_isr"] += reg["retenido_isr_mxn"]
            if reg["es_combustible"] and reg["forma_efectiva"] == FORMA_EFECTIVO:
                f["combustible_no_deducible"] += reg["total_mxn"]
            elif reg["es_bancarizada"]:
                f["pue_bancarizado"] += reg["total_mxn"]
            elif reg["forma_efectiva"] == FORMA_EFECTIVO:
                if reg["total_mxn"] > UMBRAL_BANCARIZACION:
                    f["pue_efectivo_no_deducible"] += reg["total_mxn"]
                else:
                    f["pue_efectivo_deducible"] += reg["total_mxn"]
            # IVA acreditable estimado del mes: solo de PUE deducibles (R3).
            if reg["estatus"] == ESTATUS_DEDUCIBLE:
                f["iva_acreditable_estimado"] += reg["iva_mxn"]

    # Notas de credito: netean en el mes del evento (D33/R5).
    for nc in notas_credito:
        if esta_cancelado(nc):
            continue  # D59: una NC cancelada no netea nada
        tc = nc.get("Tipo De Cambio", 1.0)
        f = fila(_mes_clave(_mes_de(nc.get("Fecha Emision"))))
        total_nc = _a_mxn(nc.get("Total"), tc)
        iva_nc = _a_mxn(_iva_factura(nc), tc)
        f["nc_recibidas"] += total_nc
        f["total_neto"] -= total_nc
        f["subtotal_neto"] -= _a_mxn(nc.get("SubTotal"), tc)
        f["iva_neto"] -= iva_nc
        f["iva_acreditable_estimado"] -= iva_nc  # restitucion del IVA (R5)

    return [filas[clave] for clave in sorted(filas)]
