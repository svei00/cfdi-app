# --- cfdi_app/reports/anual_motor.py ---
"""Motor de referencia del calculo anual: la MISMA cadena que las hojas.

Es puro (no lee ni escribe archivos). Lo usan las pruebas, que comparan cada
resultado contra lo que Excel calcula, y el panel para el renglon de
resultado. El libro NO depende de estos numeros: lleva formulas.
"""
from dataclasses import dataclass, field, replace
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal

from cfdi_app.reports import anual_otros999

RUBROS = (
    # codigo, descripcion, entra al tope global, regla que lo fundamenta
    ("MED", "Médicos, dentales y hospitalarios", True, "MEDIO_PAGO"),
    ("LEN", "Lentes graduados", True, "LENTES"),
    ("DIS", "Incapacidad o discapacidad", False, "DISCAPACIDAD"),
    ("FUN", "Funerales", True, "FUN_UMA"),
    ("DON", "Donativos", True, "DON_PCT"),
    ("HIP", "Intereses reales hipotecarios", True, "HIPOTECA"),
    ("GMM", "Seguro de gastos médicos", True, "GMM"),
    ("TRA", "Transporte escolar obligatorio", True, "GLOB_UMA"),
    ("ILS", "Impuesto local sobre salarios", True, "GLOB_UMA"),
    ("PPR", "Plan personal de retiro (151-V)", False, "PPR_PCT"),
    ("COL", "Colegiaturas", False, "V_COL_DIC"),
    ("E185", "Cuenta o seguro del art. 185", False, "A185_MAX"),
    ("NO", "No deducible", False, "ORDEN"),
)
CODIGOS_RUBRO = tuple(r[0] for r in RUBROS)


def _decimal(valor):
    # 15 cifras significativas: la misma precision con la que Excel redondea.
    return Decimal(format(float(valor), ".15g"))


def redondear(valor, decimales=2, modo=ROUND_HALF_UP):
    """ROUND de Excel (mitad hacia afuera), no el redondeo bancario."""
    return float(_decimal(valor).quantize(Decimal(1).scaleb(-decimales), modo))


def redondear_arriba(valor, decimales=0):
    return redondear(valor, decimales, ROUND_UP)


def redondear_abajo(valor, decimales=2):
    return redondear(valor, decimales, ROUND_DOWN)


def peso_fiscal(importe):
    """CFF 20: de 1 a 50 centavos baja, de 51 a 99 sube (sobre el absoluto)."""
    x = redondear(abs(importe), 2)
    entero = int(x)
    peso = entero if redondear(x - entero, 2) <= 0.5 else entero + 1
    return float(peso if importe >= 0 else -peso)


def num(valor, defecto=0.0):
    """N() de Excel para capturas: vacio o texto = 0."""
    if valor is None or valor == "":
        return defecto
    try:
        return float(valor)
    except (TypeError, ValueError):
        return defecto


def renglon(valor, columna):
    """MATCH(valor, columna, 1) en base 0: ultimo renglon <= valor."""
    k = 0
    for indice, limite in enumerate(columna):
        if limite <= valor:
            k = indice
        else:
            break
    return k


def isr_tarifa(base, tramos):
    if base < 0.01:
        return 0.0
    t = tramos[renglon(base, [x.li for x in tramos])]
    return redondear((base - t.li) * t.pct + t.cf, 2)


def base_para_isr(isr_objetivo, tramos):
    """Base gravable que produce como maximo `isr_objetivo` (inversa)."""
    if isr_objetivo <= 0:
        return 0.0
    t = tramos[renglon(isr_objetivo, [x.cf for x in tramos])]
    return redondear_abajo(min(t.ls, t.li + (isr_objetivo - t.cf) / t.pct), 2)


@dataclass
class Resultado:
    nombres: dict = field(default_factory=dict)   # "an_Base" -> valor
    exentos: list = field(default_factory=list)   # por grupo
    eventos: dict = field(default_factory=dict)   # clave -> dict
    lineas: dict = field(default_factory=dict)    # "evento|llave" -> (g, e)
    deducciones: dict = field(default_factory=dict)  # clave -> (rubro, importe)
    rubros: dict = field(default_factory=dict)    # codigo -> (suma, permitido)
    alumnos: dict = field(default_factory=dict)
    escenarios: list = field(default_factory=list)
    intereses: list = field(default_factory=list)

    def __getitem__(self, nombre):
        return self.nombres[nombre]


# --- Pagos pendientes ------------------------------------------------------
def estimar_linea(linea, datos, factor, n_comp, campo):
    """Promedio de la misma clave en los ultimos `n_comp` pagos del grupo."""
    contados = [r for r in datos.recibos
                if r.cuenta and r.grupo_pago == linea.grupo_pago]
    if not contados:
        return 0.0
    recientes = {r.uuid for r in contados if r.orden <= n_comp}
    total = sum(getattr(x, campo) for x in datos.lineas
                if x.uuid in recientes and x.llave == linea.llave)
    return redondear(factor * total / min(n_comp, len(contados)), 2)


def _eventos(datos, entradas, res):
    par = datos.parametros
    factor = num(entradas.escalares.get("an_FactorPend"), 1.0)
    n_comp = int(num(entradas.escalares.get("an_NComp"), 3))
    for evento in datos.eventos:
        capturado = entradas.eventos.get(evento.clave, {})
        incluido = capturado.get("incluir") != "No"
        gravado = exento = 0.0
        for linea in datos.lineas_pendientes:
            if linea.evento != evento.clave:
                continue
            clave = f"{linea.evento}|{linea.llave}"
            ajuste = entradas.lineas.get(clave, {})
            usados = []
            for campo, fijo in (("gravado", linea.gravado_fijo),
                                ("exento", linea.exento_fijo)):
                estimado = fijo if fijo is not None else estimar_linea(
                    linea, datos, factor, n_comp, campo)
                valor = ajuste.get(campo)
                usado = 0.0 if not incluido else (
                    estimado if valor in (None, "") else num(valor))
                usados.append(usado)
            res.lineas[clave] = tuple(usados)
            gravado += usados[0]
            exento += usados[1]
        if evento.tipo == "O":
            tramos = par.tarifas.get(evento.periodicidad) or par.tarifas["mensual"]
        else:
            tramos = par.tarifas["mensual"]
        if gravado <= 0:
            tarifa = 0.0
        elif evento.tipo == "O":
            tarifa = isr_tarifa(gravado, tramos)
        else:
            tasa = tramos[renglon(evento.salario_mensual,
                                  [t.li for t in tramos])].pct
            tarifa = redondear(gravado * tasa, 2)
        ajuste_isr = capturado.get("isr")
        usado = 0.0 if not incluido else (
            tarifa if ajuste_isr in (None, "") else num(ajuste_isr))
        res.eventos[evento.clave] = {
            "gravado": gravado, "exento": exento, "tarifa": tarifa,
            "isr": usado, "incluido": incluido}


def pagos_manuales(datos, entradas):
    """Pagos que la persona agrega a mano, con su grupo de exencion."""
    grupos = datos.parametros.grupos_percepcion
    return [{"grupo": grupos.get(str(fila.get("clave") or ""), "OT"),
             "gravado": num(fila.get("gravado")),
             "exento": num(fila.get("exento")), "isr": num(fila.get("isr"))}
            for fila in entradas.manuales]


# --- Exentos ---------------------------------------------------------------
def _exentos(datos, entradas, res):
    par = datos.parametros
    umad, umaa = par.uma_diaria, par.uma_anual
    contados = {r.uuid for r in datos.recibos if r.cuenta}
    grupos = {}
    for linea in datos.lineas:
        if linea.tipo != "P" or linea.uuid not in contados:
            continue
        g = grupos.setdefault(linea.grupo, [0.0, 0.0])
        g[0] += linea.gravado + linea.exento
        g[1] += linea.exento
    for linea in datos.lineas_pendientes:
        gravado, exento = res.lineas[f"{linea.evento}|{linea.llave}"]
        g = grupos.setdefault(linea.grupo, [0.0, 0.0])
        g[0] += gravado + exento
        g[1] += exento
    manuales = pagos_manuales(datos, entradas)
    for manual in manuales:
        g = grupos.setdefault(manual["grupo"], [0.0, 0.0])
        g[0] += manual["gravado"] + manual["exento"]
        g[1] += manual["exento"]
    gravado_total = (
        sum(r.gravado for r in datos.recibos if r.cuenta)
        + sum(g for g, _ in res.lineas.values())
        + sum(m["gravado"] for m in manuales))
    total_permitido = 0.0
    for grupo, (pagado, exento) in grupos.items():
        tope = None
        if grupo == "AG":
            tope = par.v("pAgui") * umad
        elif grupo == "PTU":
            tope = par.v("pPTU") * umad
        elif grupo == "PV":
            tope = par.v("pPV") * umad
        elif grupo == "PD":
            domingos = entradas.escalares.get("an_Domingos")
            tope = (exento if domingos in (None, "")
                    else num(domingos) * par.v("pPD") * umad)
        elif grupo == "SEP":
            anios = entradas.escalares.get("an_AniosSep")
            tope = (exento if anios in (None, "")
                    else par.v("pSep") * umad * num(anios))
        elif grupo == "FA":
            tope = par.v("pFA") * umaa
        elif grupo == "PRE":
            tope = 0.0
        elif grupo == "PS":
            limite = par.v("p7") * umaa
            tope = (exento if gravado_total + exento <= limite
                    else max(par.v("pPSPiso") * umaa, limite - gravado_total))
        else:
            tope = exento
        permitido = min(exento, tope)
        total_permitido += permitido
        res.exentos.append({"grupo": grupo, "pagado": pagado,
                            "exento": exento, "tope": tope,
                            "permitido": permitido,
                            "gravado_extra": exento - permitido})
    return total_permitido


# --- Intereses y dividendos ------------------------------------------------
def factor_inpc(parametros):
    inpc = parametros.inpc
    return inpc["fin"] / inpc["inicio"] - 1 if inpc else 0.0


def _capital(datos, entradas, res):
    ejercicio = datos.ejercicio
    real_total = perdida_total = isr_interes = 0.0
    factor = factor_inpc(datos.parametros)
    for fila in entradas.tablas.get("intereses", ()):
        saldo, dias = num(fila.get("saldo")), num(fila.get("dias"), 365.0)
        calculado = num(fila.get("nominal")) - saldo * factor * dias / 365.0
        constancia = any(fila.get(c) not in (None, "")
                         for c in ("real_const", "perdida_const"))
        real = (num(fila.get("real_const")) if constancia
                else max(0.0, calculado))
        perdida = (num(fila.get("perdida_const")) if constancia
                   else max(0.0, -calculado))
        real_total += real
        perdida_total += perdida
        isr_interes += num(fila.get("isr"))
        res.intereses.append({"real": real, "perdida": perdida,
                              "constancia": constancia})
    for fila in entradas.tablas.get("perdidas", ()):
        anio = int(num(fila.get("anio")))
        vigente = anio and ejercicio - anio <= datos.parametros.v("pPerdAnios")
        if fila.get("confirmada") == "Sí" and vigente:
            perdida_total += num(fila.get("remanente")) * num(
                fila.get("factor"), 1.0)
    dividendo_acum = acreditable = dividendo = 0.0
    par = datos.parametros
    for fila in entradas.tablas.get("dividendos", ()):
        importe = num(fila.get("dividendo"))
        constancia = fila.get("isr_const")
        isr = (num(constancia) if constancia not in (None, "")
               else redondear(importe * par.v("pDivF") * par.v("pDivT"), 2))
        dividendo_acum += importe + isr
        acreditable += isr
        dividendo += importe
    res.nombres.update(
        an_RealTot=real_total, an_PerdTot=perdida_total,
        an_IntAcum=max(0.0, real_total - perdida_total),
        an_DivAcum=dividendo_acum, an_AcrDiv=acreditable,
        an_PerdDiv=min(dividendo_acum, max(0.0, perdida_total - real_total)),
        an_RetInt=isr_interes, an_Dividendo=dividendo,
        an_PerdRem=max(0.0, perdida_total - real_total - dividendo_acum))


# --- Deducciones -----------------------------------------------------------
def se_deduce(fila, capturado):
    """(rubro, importe que entra) de una fila de tblAnDed."""
    rubro = capturado.get("rubro") or fila.rubro
    importe = capturado.get("importe")
    respuesta = capturado.get("deducible") or ""
    if fila.cancelado:
        return rubro, 0.0
    if importe not in (None, ""):
        return rubro, num(importe)
    # En seguro medico solo cuenta la parte que es prima.
    deducible = fila.pagado
    if fila.fraccion != 1.0:
        deducible = redondear(fila.pagado * fila.fraccion, 2)
    if respuesta == "Sí":
        return rubro, deducible
    if respuesta == "No":
        return rubro, 0.0
    return rubro, deducible if fila.propuesta == "Sí" else 0.0


def _importes_deducidos(datos, entradas):
    """{indice de fila: (rubro, importe)}. Una nota de credito ligada resta
    de su factura solo hasta lo que de ella se deduce: nunca queda en negativo."""
    salida, disponible = {}, {}
    ligadas = []
    for i, fila in enumerate(datos.deducciones):
        capturado = entradas.deducciones.get(fila.clave, {})
        if fila.relacionado:
            ligadas.append((i, fila, capturado))
            continue
        salida[i] = se_deduce(fila, capturado)
        if fila.uuid and fila.pagado_tipo != "nc":
            llave = (fila.uuid, fila.curp)
            disponible[llave] = disponible.get(llave, 0.0) + salida[i][1]
    for i, nota, capturado in ligadas:
        rubro = capturado.get("rubro") or nota.rubro
        importe = capturado.get("importe")
        llave = (nota.relacionado, nota.curp)
        if nota.cancelado:
            valor = 0.0
        elif importe not in (None, ""):
            valor = num(importe)
        elif capturado.get("deducible") == "No":
            valor = 0.0
        else:
            valor = -min(abs(nota.pagado), max(0.0, disponible.get(llave, 0.0)))
        disponible[llave] = disponible.get(llave, 0.0) + valor
        salida[i] = (rubro, valor)
    return salida


def _deducciones(datos, entradas, res):
    par, n = datos.parametros, res.nombres
    sumas = {codigo: 0.0 for codigo in CODIGOS_RUBRO}
    por_revisar = gasto = 0.0
    alumnos = {}
    deducidos = _importes_deducidos(datos, entradas)
    for i, fila in enumerate(datos.deducciones):
        capturado = entradas.deducciones.get(fila.clave, {})
        rubro, importe = deducidos[i]
        res.deducciones[fila.clave] = (rubro, importe)
        if fila.fuente == "factura" and not fila.cancelado:
            gasto += fila.pagado
        if (fila.propuesta == "Revisar" and not capturado.get("deducible")
                and capturado.get("importe") in (None, "")
                and not fila.cancelado):
            por_revisar += abs(fila.pagado)
        if rubro == "COL" and fila.curp:
            alumnos[fila.curp] = alumnos.get(fila.curp, 0.0) + importe
        elif rubro in sumas:
            sumas[rubro] += importe
    for fila in entradas.tablas.get("otras", ()):
        rubro = fila.get("rubro")
        if rubro in sumas:
            sumas[rubro] += num(fila.get("importe"))
    topes_nivel = {nivel.clave: nivel.tope for nivel in par.niveles}
    col_alumnos = 0.0
    for alumno in datos.alumnos:
        pagado = alumnos.pop(alumno.curp, 0.0)
        tope = max((topes_nivel.get(x, 0.0) for x in alumno.niveles), default=0.0)
        permitido = min(pagado, tope)
        res.alumnos[alumno.curp] = (pagado, tope, permitido)
        col_alumnos += permitido

    ppr_tope = min(par.v("pPPRpct") * n["an_Acum"],
                   par.v("pPPRuma") * par.uma_anual)
    lentes = entradas.escalares.get("an_PersLentes")
    topes = {
        "LEN": par.v("pLentes") * num(lentes, 1.0),
        "FUN": par.v("pFun") * par.uma_anual,
        "DON": par.v("pDonPct") * num(entradas.escalares.get("an_AcumAnt")),
        "PPR": ppr_tope,
        "E185": par.v("p185"),
        "NO": 0.0,
    }
    glob = 0.0
    for codigo, _desc, en_tope, _regla in RUBROS:
        suma = sumas[codigo]
        permitido = min(suma, topes[codigo]) if codigo in topes else suma
        permitido = max(0.0, permitido)
        if codigo == "COL":
            suma = sumas["COL"] + sum(a[0] for a in res.alumnos.values())
            permitido = sumas["COL"] + col_alumnos
        res.rubros[codigo] = (suma, permitido)
        if en_tope:
            glob += permitido
    tope_global = min(par.v("pGlobPct") * n["an_IngTotal"],
                      par.v("pGlobUMA") * par.uma_anual)
    n.update(
        an_SumaGlobal=glob, an_TopeGlobal=tope_global,
        an_DedPPR=res.rubros["PPR"][1], an_Ded185=res.rubros["E185"][1],
        an_DedPers=(min(glob, tope_global) + res.rubros["DIS"][1]
                    + res.rubros["PPR"][1] + res.rubros["COL"][1]),
        an_GastoFact=gasto, an_PorRevisar=por_revisar,
        an_TopePPR=ppr_tope)


# --- PPR -------------------------------------------------------------------
def _pasos_ppr(res, tramos, meta):
    n = res.nombres
    meta_ok = min(meta, n["an_RetEfec"])
    isr_obj = max(0.0, n["an_Acred"] - meta_ok)
    base_obj = base_para_isr(isr_obj, tramos)
    nec = max(0.0, n["an_Base"] - base_obj)
    ppr = min(redondear_arriba(nec), n["an_EspPPR"])
    s185 = min(redondear_arriba(max(0.0, nec - ppr)), n["an_Esp185"])
    return {"meta_ok": meta_ok, "isr_obj": isr_obj, "base_obj": base_obj,
            "nec": nec, "ppr": ppr, "s185": s185,
            "falta": max(0.0, nec - ppr - s185)}


def _ppr(datos, entradas, res):
    n, par = res.nombres, datos.parametros
    tramos = par.tarifas["anual"]
    n["an_EspPPR"] = max(0.0, min(n["an_TopePPR"] - n["an_DedPPR"], n["an_Base"]))
    n["an_Esp185"] = max(0.0, min(par.v("p185") - n["an_Ded185"],
                                  n["an_Base"] - n["an_EspPPR"]))
    n["an_TopePPRsue"] = min(par.v("pPPRpct") * n["an_SueldoAcum"],
                             par.v("pPPRuma") * par.uma_anual)
    meta = _pasos_ppr(res, tramos, num(entradas.escalares.get("an_Meta")))
    cero = _pasos_ppr(res, tramos, 0.0)
    n.update(an_MetaOk=meta["meta_ok"], an_ISRObj=meta["isr_obj"],
             an_BaseObj=meta["base_obj"], an_Nec=meta["nec"],
             an_RecPPR=meta["ppr"], an_Rec185=meta["s185"],
             an_Falta=meta["falta"])
    plan = min(num(entradas.escalares.get("an_Plan")), n["an_EspPPR"])
    plan185 = min(num(entradas.escalares.get("an_Plan185")), n["an_Esp185"])
    for nombre, ppr, s185 in (
            ("Sin aportar más", 0.0, 0.0),
            ("Para quedar en ceros", cero["ppr"], cero["s185"]),
            ("Para mi meta", meta["ppr"], meta["s185"]),
            ("Máximo PPR", n["an_EspPPR"], 0.0),
            ("Máximo PPR + art. 185", n["an_EspPPR"], n["an_Esp185"]),
            ("Lo que pienso aportar", plan, plan185)):
        base = max(0.0, n["an_Base"] - ppr - s185)
        isr = isr_tarifa(base, tramos)
        res.escenarios.append({
            "nombre": nombre, "ppr": ppr, "s185": s185, "base": base,
            "isr": isr, "resultado": isr - n["an_Acred"],
            "ahorro": n["an_ISR"] - isr})
    n["an_FavorMaxPPR"] = min(max(0.0, -res.escenarios[3]["resultado"]),
                              n["an_RetEfec"])


# --- Cadena completa -------------------------------------------------------
def efecto_en_saldo(datos, entradas, **cambios):
    """Cuanto cambia an_Neto si se aplican `cambios` a una copia de las capturas.

    `cambios` son diccionarios que se mezclan: deducciones={...}, otros999={...}
    """
    copia = replace(entradas, **{
        nombre: {**getattr(entradas, nombre), **valor}
        for nombre, valor in cambios.items()})
    return redondear(calcular(datos, copia)["an_Neto"]
                     - calcular(datos, entradas)["an_Neto"], 2)


def calcular(datos, entradas):
    res = Resultado()
    n = res.nombres
    par = datos.parametros
    _eventos(datos, entradas, res)
    contados = [r for r in datos.recibos if r.cuenta]
    manuales = pagos_manuales(datos, entradas)
    # El total timbrado sale de los renglones, igual que en la hoja.
    uuids = {r.uuid for r in contados}
    sueldos_timbrado = sum(x.gravado + x.exento for x in datos.lineas
                           if x.tipo == "P" and x.uuid in uuids)
    pendiente = sum(g + e for g, e in res.lineas.values())
    n["an_Sueldos"] = (sueldos_timbrado + pendiente
                       + sum(m["gravado"] + m["exento"] for m in manuales))
    n["an_Exento"] = _exentos(datos, entradas, res)
    n["an_SueldoAcum"] = n["an_Sueldos"] - n["an_Exento"]
    _capital(datos, entradas, res)
    n["an_Otros999"] = anual_otros999.total_acumulable(datos, entradas)
    n["an_OtrosIng"] = (num(entradas.escalares.get("an_OtrosIng"))
                        + n["an_Otros999"])
    n["an_Acum"] = (n["an_SueldoAcum"] + n["an_IntAcum"] + n["an_DivAcum"]
                    - n["an_PerdDiv"] + n["an_OtrosIng"])
    n["an_IngTotal"] = (n["an_Sueldos"] + n["an_IntAcum"] + n["an_DivAcum"]
                        + n["an_OtrosIng"])
    _deducciones(datos, entradas, res)
    n["an_Base"] = max(0.0, n["an_Acum"] - n["an_DedPers"] - n["an_Ded185"])
    n["an_ISR"] = isr_tarifa(n["an_Base"], par.tarifas["anual"])
    n["an_RetSue"] = (sum(r.isr for r in contados)
                      + num(entradas.escalares.get("an_AjRet"))
                      + sum(e["isr"] for e in res.eventos.values())
                      + sum(m["isr"] for m in manuales))
    n["an_PagProv"] = num(entradas.escalares.get("an_PagProv"))
    # Subsidio (decreto 01-05-2024, art. Tercero): se acredita contra el
    # impuesto del ejercicio sin excederlo. La captura sustituye a los CFDI.
    capturado = entradas.escalares.get("an_SubsidioCap")
    subsidio = (datos.subsidio_causado if capturado in (None, "")
                else num(capturado))
    n["an_Subsidio"] = min(subsidio, n["an_ISR"])
    n["an_Acred"] = (n["an_RetSue"] + n["an_RetInt"] + n["an_PagProv"]
                     + n["an_AcrDiv"] + n["an_Subsidio"])
    n["an_Neto"] = n["an_ISR"] - n["an_Acred"]
    n["an_RetEfec"] = n["an_RetSue"] + n["an_RetInt"] + n["an_PagProv"]
    n["an_Cargo"] = max(0.0, n["an_Neto"])
    n["an_Favor"] = min(max(0.0, -n["an_Neto"]), n["an_RetEfec"])
    _ppr(datos, entradas, res)
    return res
