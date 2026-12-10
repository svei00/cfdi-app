# --- cfdi_app/reports/pt_emitidas.py ---
"""Papel de Trabajo — EMITIDAS (F2.11 Fase 3, D61). Capa PURA (sin Excel).

Ingreso por FLUJO DE EFECTIVO de lo que el sujeto EMITIO:
  - PUE vigente -> cobrado en el mes de emision (se presume pagado en una
    sola exhibicion; LIVA art. 1o.-B, ver hoja Fundamentos).
  - PPD -> cobrado en el mes de FechaPago de cada REP emitido por el sujeto
    (ImpPagado, normalizado a MXN). Un REP cuya factura NO esta en el lote
    igual cuenta en su mes (se muestra como `REP de factura fuera del lote`).
  - NC emitidas (tipo E, TipoRelacion 01/03) restan en el mes de su emision.
  - Cancelados ante el SAT (D59) nunca suman; siguen visibles en el Detalle.
  - La nomina NO es ingreso: se ignora.

Saldo insoluto: por cada factura PPD vigente del lote, Total menos la suma de
sus REP (minimo 0), reportado en el mes de emision de la factura.

Fuera de alcance (a proposito): facturas globales ancladas por
InformacionGlobal y la hoja por cliente.
"""
from cfdi_app.reports import pt_recibidas as base

ESTATUS_COBRADO = "Cobrado"
ESTATUS_PARCIAL = "Cobro parcial"
ESTATUS_POR_COBRAR = "Por cobrar"
ESTATUS_CANCELADO = base.ESTATUS_CANCELADO
ESTATUS_REP_FUERA = "REP de factura fuera del lote"
ESTATUS_SIN_IMPORTE = base.ESTATUS_SIN_IMPORTE   # D62: total 0, no suma nada
ESTATUS_REEXPEDICION = base.ESTATUS_REEXPEDICION  # D63

NIVEL = {
    ESTATUS_COBRADO: base.NIVEL_VERDE,
    ESTATUS_PARCIAL: base.NIVEL_AMBAR,
    ESTATUS_POR_COBRAR: base.NIVEL_AMBAR,
    ESTATUS_CANCELADO: base.NIVEL_ROJO,
    ESTATUS_REP_FUERA: base.NIVEL_AMBAR,
    ESTATUS_SIN_IMPORTE: base.NIVEL_AMBAR,
    ESTATUS_REEXPEDICION: base.NIVEL_AMBAR,
}

_TOL = 0.005


def _num(v):
    return base._num(v)


def _es_emitida(cfdi, rfc_sujeto):
    return bool(rfc_sujeto) and cfdi.get("RFC Emisor") == rfc_sujeto


def separar_emitidas(parsed_data_list, rfc_sujeto):
    """(facturas, notas_credito, reps) del sujeto como EMISOR. Las NC solo
    entran con TipoRelacion 01/03 y UUID relacionado (igual que Recibidas)."""
    facturas, notas, reps = [], [], []
    for c in parsed_data_list or []:
        tipo_cfdi = c.get("CFDI_Type")
        if tipo_cfdi == "Invoice" and _es_emitida(c, rfc_sujeto):
            tipo = c.get("Tipo")
            if tipo == "Factura":
                facturas.append(c)
            elif tipo == "NotaCredito":
                rel = str(c.get("Tipo Relacion") or "").strip()
                if rel in base.TIPOS_RELACION_NETEO and str(
                        c.get("UUID Relacion") or "").strip():
                    notas.append(c)
        elif tipo_cfdi == "Pago" and c.get("RFC Emisor CFDI") == rfc_sujeto:
            reps.append(c)
    return facturas, notas, reps


def registros_a_verificar(parsed_data_list, rfc_sujeto):
    """Registros del sujeto cuyo Estado SAT importa (para el banner)."""
    f, n, r = separar_emitidas(parsed_data_list, rfc_sujeto)
    return f + n + r


def _iva_inv(c, tc):
    return base._a_mxn(_num(c.get("IVA 16%")) + _num(c.get("IVA 8%")), tc)


def _base_inv(c, tc):
    return base._a_mxn(_num(c.get("SubTotal")) - _num(c.get("Descuento")), tc)


def _registro_rep(p):
    """Un REP (fila por DoctoRelacionado) normalizado a MXN. Base = suma de las
    bases del DR cuando vienen; si no, ImpPagado - IVA."""
    f = base.factor_a_mxn_pago(p)
    pagado = _num(p.get("ImpPagado")) * f
    iva = (_num(p.get("IVA 16 Importe")) + _num(p.get("IVA 8 Importe"))) * f
    bases = sum(_num(p.get(k)) for k in (
        "IVA 16 Base", "IVA 8 Base", "IVA Cero Base", "IVA Excento Base")) * f
    return {
        "uuid_rep": str(p.get("UUID CFDI") or p.get("UUID") or "").strip().upper(),
        "uuid_factura": str(p.get("IdDocumento Relacionado", "")).strip().upper(),
        "mes": base._mes_de(p.get("FechaPago")),
        "fecha": p.get("FechaPago"),
        "pagado_mxn": pagado,
        "iva_mxn": iva,
        "base_mxn": bases if bases > _TOL else pagado - iva,
        "nombre": p.get("Nombre Receptor CFDI") or "",
        "rfc": p.get("RFC Receptor CFDI") or "",
    }


def _reps_vigentes(reps):
    return [_registro_rep(p) for p in reps if not base.esta_cancelado(p)]


def construir_detalle(parsed_data_list, rfc_sujeto):
    """Una fila por factura emitida + una por REP huerfano."""
    facturas, _, reps = separar_emitidas(parsed_data_list, rfc_sujeto)
    reps_v = _reps_vigentes(reps)
    por_factura = {}
    for r in reps_v:
        por_factura.setdefault(r["uuid_factura"], []).append(r)
    uuids_lote = {str(f.get("UUID", "")).strip().upper() for f in facturas}
    uuids_todos = base.uuids_del_lote(parsed_data_list)

    detalle = []
    for f in facturas:
        uuid = str(f.get("UUID", "")).strip().upper()
        tc = f.get("Tipo De Cambio", 1.0)
        metodo = base._codigo(f.get("Metodo de Pago"))
        total = base._a_mxn(f.get("Total"), tc)
        iva = _iva_inv(f, tc)
        if base.esta_cancelado(f):
            estatus, cobrado, iva_cob = ESTATUS_CANCELADO, 0.0, 0.0
            saldo = 0.0
        elif abs(total) < _TOL:
            estatus, cobrado, iva_cob = ESTATUS_SIN_IMPORTE, 0.0, 0.0
            saldo = 0.0
        elif base.reexpedicion_fuera_del_lote(f, uuids_todos):
            estatus, cobrado, iva_cob = ESTATUS_REEXPEDICION, 0.0, 0.0
            saldo = 0.0
        elif metodo == "PPD":
            propios = por_factura.get(uuid, [])
            cobrado = sum(r["pagado_mxn"] for r in propios)
            iva_cob = sum(r["iva_mxn"] for r in propios)
            saldo = max(total - cobrado, 0.0)
            if saldo <= _TOL and cobrado > _TOL:
                estatus = ESTATUS_COBRADO
            elif cobrado > _TOL:
                estatus = ESTATUS_PARCIAL
            else:
                estatus = ESTATUS_POR_COBRAR
        else:  # PUE (o sin metodo): presumido cobrado
            estatus, cobrado, iva_cob, saldo = ESTATUS_COBRADO, total, iva, 0.0
        detalle.append({
            "mes": base._mes_de(f.get("Fecha Emision")), "uuid": uuid,
            "fecha": f.get("Fecha Emision"),
            "rfc_receptor": f.get("RFC Receptor"),
            "nombre_receptor": f.get("Nombre Receptor"),
            "metodo": metodo, "total_mxn": total, "cobrado_mxn": cobrado,
            "iva_cobrado_mxn": iva_cob, "saldo_mxn": saldo,
            "estatus": estatus, "nivel": NIVEL[estatus],
            "tipo_relacion": base._codigo(f.get("Tipo Relacion")) or "",
            "uuid_original": str(f.get("UUID Relacion") or "").strip().upper(),
            "es_reexpedicion": base.es_reexpedicion(f),
        })

    for r in reps_v:
        if r["uuid_factura"] in uuids_lote or abs(r["pagado_mxn"]) < _TOL:
            continue
        detalle.append({
            "mes": r["mes"], "uuid": r["uuid_rep"], "fecha": r["fecha"],
            "rfc_receptor": r["rfc"], "nombre_receptor": r["nombre"],
            "metodo": "REP", "total_mxn": r["pagado_mxn"],
            "cobrado_mxn": r["pagado_mxn"], "iva_cobrado_mxn": r["iva_mxn"],
            "saldo_mxn": 0.0, "estatus": ESTATUS_REP_FUERA,
            "nivel": NIVEL[ESTATUS_REP_FUERA],
            "tipo_relacion": "", "uuid_original": "", "es_reexpedicion": False,
        })
    return detalle


def _fila_vacia(mes):
    return {"mes": mes, "pue_cobrado": 0.0, "ppd_facturado": 0.0,
            "ppd_cobrado": 0.0, "nc_emitidas": 0.0,
            "ingreso_sin_iva": 0.0, "iva_trasladado_cobrado": 0.0,
            "total_cobrado": 0.0, "saldo_insoluto": 0.0}


def construir_resumen_mensual(parsed_data_list, rfc_sujeto):
    """Una fila por mes, ordenada. Ver el docstring del modulo para las anclas."""
    facturas, notas, reps = separar_emitidas(parsed_data_list, rfc_sujeto)
    reps_v = _reps_vigentes(reps)
    por_factura = {}
    for r in reps_v:
        por_factura.setdefault(r["uuid_factura"], []).append(r)
    uuids_todos = base.uuids_del_lote(parsed_data_list)
    ppd_lote = {str(f.get("UUID", "")).strip().upper() for f in facturas
                if base._codigo(f.get("Metodo de Pago")) == "PPD"}
    uuids_lote = {str(f.get("UUID", "")).strip().upper() for f in facturas}

    filas = {}

    def fila(mes):
        k = base._mes_clave(mes)
        return filas.setdefault(k, _fila_vacia(k))

    for f in facturas:
        if base.esta_cancelado(f):
            continue
        uuid = str(f.get("UUID", "")).strip().upper()
        tc = f.get("Tipo De Cambio", 1.0)
        total = base._a_mxn(f.get("Total"), tc)
        if abs(total) < _TOL:
            continue  # D62: sin importe
        if base.reexpedicion_fuera_del_lote(f, uuids_todos):
            continue  # D63: reexpedicion de un pago anterior
        fm = fila(base._mes_de(f.get("Fecha Emision")))
        if base._codigo(f.get("Metodo de Pago")) == "PPD":
            fm["ppd_facturado"] += total
            cobrado = sum(r["pagado_mxn"] for r in por_factura.get(uuid, []))
            fm["saldo_insoluto"] += max(total - cobrado, 0.0)
        else:
            fm["pue_cobrado"] += total
            fm["ingreso_sin_iva"] += _base_inv(f, tc)
            fm["iva_trasladado_cobrado"] += _iva_inv(f, tc)
            fm["total_cobrado"] += total

    for r in reps_v:
        if abs(r["pagado_mxn"]) < _TOL:
            continue  # D62: sin importe
        # Un REP sobre una factura PUE del lote no es un cobro nuevo.
        if r["uuid_factura"] in uuids_lote and r["uuid_factura"] not in ppd_lote:
            continue
        fm = fila(r["mes"])
        fm["ppd_cobrado"] += r["pagado_mxn"]
        fm["ingreso_sin_iva"] += r["base_mxn"]
        fm["iva_trasladado_cobrado"] += r["iva_mxn"]
        fm["total_cobrado"] += r["pagado_mxn"]

    for nc in notas:
        if base.esta_cancelado(nc):
            continue
        tc = nc.get("Tipo De Cambio", 1.0)
        total = base._a_mxn(nc.get("Total"), tc)
        if abs(total) < _TOL:
            continue
        fm = fila(base._mes_de(nc.get("Fecha Emision")))
        fm["nc_emitidas"] += total
        fm["ingreso_sin_iva"] -= _base_inv(nc, tc)
        fm["iva_trasladado_cobrado"] -= _iva_inv(nc, tc)
        fm["total_cobrado"] -= total

    return [filas[k] for k in sorted(filas)]
