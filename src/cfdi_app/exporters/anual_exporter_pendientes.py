"""Bloques del libro anual para lo que necesita decision o desglose.

Cada funcion recibe el _Escritor de anual_exporter y escribe un bloque con
formulas, para que el libro siga calculando solo cuando alguien contesta.
"""
import datetime as _dt

from openpyxl.styles import Alignment

from cfdi_app.exporters import estilo_marca as est
from cfdi_app.reports import anual_otros999, anual_subsidio

ENC_999 = ("Patrón", "Concepto", "Importe", "Propuesta", "¿Acumulable?",
           "Cuánto empeora tu saldo si se acumula", "Llave", "Por qué")
ENC_GMM = ("Factura", "Aseguradora", "Total facturado",
           "Deducible por concepto", "Pagado", "Se puede deducir", "Excluido",
           "Motivo")
ENC_NC = ("Nota de crédito", "Emisor", "Importe", "Rubro",
          "Cuánto empeora tu saldo si la restas")
ENC_DESTINO = ("UUID", "Emisor", "Total", "Destino", "Motivo")


def isr_de(base):
    """Formula de la tarifa anual aplicada a la expresion `base`."""
    renglon = f"MATCH({base},an_LI,1)"
    return (f"IF({base}<0.01,0,ROUND(({base}-INDEX(an_LI,{renglon}))*"
            f"INDEX(an_PCT,{renglon})+INDEX(an_CF,{renglon}),2))")


# --- Anual Capturas ---------------------------------------------------------
def bloque_999(escritor, ws, fila):
    """Otros pagos clave 999: la persona elige. Devuelve la ultima fila."""
    est.etiqueta(ws, f"A{fila}", "Otros pagos de nómina clave 999 (nada se "
                 "acumula hasta que elijas)")
    est.encabezado(ws, fila + 1, ENC_999)
    inicio = fila + 2
    otros = escritor.datos.otros999
    for i, otro in enumerate(otros or [None]):
        f = inicio + i
        if otro is None:
            est.celda(ws, f"A{f}", "Sin otros pagos 999.")
            est.celda(ws, f"C{f}", 0, est.DINERO)
            continue
        # El importe que resulta de acumular (o de dejar de hacerlo).
        delta = f'IF(E{f}="{anual_otros999.ACUMULABLE}",-C{f},C{f})'
        tope = (f"MIN(an_pGlobPct*(an_IngTotal+{delta}),"
                "an_pGlobUMA*an_UMAa)")
        deducciones = (f"(MIN(an_SumaGlobal,{tope})+an_DedPers-"
                       "MIN(an_SumaGlobal,an_TopeGlobal))")
        base = f"MAX(0,an_Acum+{delta}-{deducciones}-an_Ded185)"
        for col, valor, formato in (
                ("A", otro.patron, None), ("B", otro.concepto, None),
                ("C", otro.importe, est.DINERO), ("D", otro.propuesta, None),
                ("F", f"=ABS({isr_de(base)}-an_ISR)", est.DINERO),
                ("G", otro.llave, None), ("H", otro.motivo, None)):
            est.celda(ws, f"{col}{f}", valor, formato)
        est.entrada(ws, f"E{f}", anual_otros999.decision_de(
            escritor.entradas, otro.llave) or None)
        ws[f"G{f}"].font = est.font(7, color=est.GRAY_TEXT)
    fin = inicio + max(1, len(otros)) - 1
    escritor.lista(ws, f'"{anual_otros999.ACUMULABLE},'
                   f'{anual_otros999.NO_ACUMULABLE}"', [f"E{inicio}:E{fin}"])
    est.bandas(ws, inicio, fin, 1, 8)
    escritor.nombrar("anin_Otros999", ws, "A", fila + 1, "H", fin)
    escritor.nombrar("an_999Prop", ws, "D", inicio, "D", fin)
    escritor.nombrar("an_999Dec", ws, "E", inicio, "E", fin)
    escritor.nombrar("an_999Imp", ws, "C", inicio, "C", fin)
    escritor.fundamento(ws, f"I{inicio}", "J_999")
    return fin


# --- Anual Deducciones ------------------------------------------------------
def bloque_gmm(escritor, ws, filas_tabla, inicio):
    """Seguro medico por concepto. Devuelve {fila de la tabla: celda con lo
    que se puede deducir} para que "Se deduce" la use."""
    polizas = [(f, d) for f, d in filas_tabla if d.gmm is not None]
    if not polizas:
        return {}
    est.etiqueta(ws, f"V{inicio}", "D. Seguro de gastos médicos por concepto")
    est.encabezado(ws, inicio + 1, ENC_GMM, 22)
    celdas, fila = {}, inicio + 1
    for f, d in polizas:
        fila += 1
        motivo = (d.gmm.motivo_revisar
                  or ("Se excluyen recargos y derechos, con su IVA"
                      if d.gmm.excluido else "Todo es prima"))
        for col, valor, formato in (
                ("V", d.uuid[:8], None), ("W", d.emisor, None),
                ("X", d.gmm.total, est.DINERO),
                ("Y", d.gmm.deducible, est.DINERO),
                ("Z", f"=F{f}", est.DINERO),
                ("AA", f"=IF(N(X{fila})=0,Z{fila},"
                       f"ROUND(Z{fila}*Y{fila}/X{fila},2))", est.DINERO),
                ("AB", f"=Z{fila}-AA{fila}", est.DINERO),
                ("AC", motivo, None)):
            est.celda(ws, f"{col}{fila}", valor, formato)
        ws[f"AC{fila}"].alignment = Alignment(wrap_text=True, vertical="top")
        celdas[f] = f"AA{fila}"
    est.bandas(ws, inicio + 2, fila, 22, 29, "V")
    escritor.fundamento(ws, f"AD{inicio + 2}", "J_GMM_CONCEPTO")
    return celdas


def bloque_notas(escritor, ws, filas_tabla, inicio):
    """Notas de credito que no se restan solas, con su efecto en el saldo."""
    sueltas = [(f, d) for f, d in filas_tabla
               if d.pagado_tipo == "nc" and not d.relacionado]
    if not sueltas:
        return
    est.etiqueta(ws, f"V{inicio}", "E. Notas de crédito que no se restan "
                 "solas (ver el motivo en Anual Deducciones)")
    est.encabezado(ws, inicio + 1, ENC_NC, 22)
    primero, ultimo = escritor.rubro_rango
    codigos = f"$V${primero}:$V${ultimo}"
    fila = inicio + 1
    for f, d in sueltas:
        fila += 1
        fila_rubro = f"MATCH(Y{fila},{codigos},0)"
        importe = (f"MIN(X{fila},INDEX($Z${primero}:$Z${ultimo},"
                   f"{fila_rubro}))")
        en_tope = f'INDEX($AA${primero}:$AA${ultimo},{fila_rubro})="Sí"'
        baja = (f"IF({en_tope},MIN(an_SumaGlobal,an_TopeGlobal)-"
                f"MIN(MAX(0,an_SumaGlobal-{importe}),an_TopeGlobal),{importe})")
        base = f"MAX(0,an_Base+{baja})"
        for col, valor, formato in (
                ("V", d.uuid[:8], None), ("W", d.emisor, None),
                ("X", f"=ABS(F{f})", est.DINERO), ("Y", f"=N{f}", None),
                ("Z", f'=IF(J{f}<>"","Ya decidido",'
                      f"ROUND({isr_de(base)}-an_ISR,2))", est.DINERO)):
            est.celda(ws, f"{col}{fila}", valor, formato)
    est.bandas(ws, inicio + 2, fila, 22, 26, "V")
    escritor.fundamento(ws, f"AA{inicio + 2}", "J_NC")


def formula_nota_ligada(f, nota, filas_tabla):
    """"Se deduce" de una nota de credito: resta hasta lo que queda de su
    factura despues de las notas anteriores. Nunca deja un negativo."""
    anteriores = []
    for fila, d in filas_tabla:
        misma = (d.curp == nota.curp
                 and (d.uuid == nota.relacionado and d.pagado_tipo != "nc"))
        nota_previa = (d.relacionado == nota.relacionado
                       and d.curp == nota.curp and fila < f)
        if misma or nota_previa:
            anteriores.append(f"O{fila}")
    disponible = "+".join(anteriores) or "0"
    return (f'=IF(P{f}="Cancelado",0,IF(L{f}<>"",L{f},IF(J{f}="No",0,'
            f"-MIN(ABS(F{f}),MAX(0,{disponible})))))")


# --- Anual Parametros -------------------------------------------------------
def bloque_subsidio(escritor, ws, fila):
    """Subsidio del ejercicio por fecha de vigencia. Solo referencia: el
    calculo anual usa lo que dicen los CFDI. Devuelve la ultima fila."""
    par, anio = escritor.par, escritor.datos.ejercicio
    decreto = par.subsidio
    previa = (par.uma_previa or {}).get("diaria")
    est.celda(ws, f"A{fila}", "Subsidio para el empleo (Decreto, DOF "
              f"{decreto.publicado}, art. Segundo). Verificado")
    for texto, fecha, uma in (
            ("Enero (con la UMA anterior)", _dt.date(anio, 1, 1), previa),
            ("Febrero a diciembre", _dt.date(anio, 2, 1), par.uma_diaria)):
        fila += 1
        monto = anual_subsidio.subsidio_mensual(fecha, uma)
        pct = anual_subsidio.porcentaje(fecha)
        est.celda(ws, f"A{fila}", f"{texto}: {pct:.2%} de la UMA mensual")
        est.celda(ws, f"B{fila}", "Falta la UMA" if monto is None else monto,
                  est.DINERO)
    fila += 1
    est.celda(ws, f"A{fila}", "Ingreso mensual máximo con derecho a subsidio")
    est.celda(ws, f"B{fila}", decreto.ingreso_tope, est.DINERO)
    est.celda(ws, f"C{fila}", decreto.url)
    return fila


# --- Anual Datos ------------------------------------------------------------
def bloque_destinos(escritor, ws, inicio):
    """Que paso con cada factura de Invoices (control de integridad)."""
    est.etiqueta(ws, f"A{inicio}", "Destino de cada comprobante de Invoices")
    destinos = escritor.datos.destinos or [("", "", 0, "Sin facturas")]
    for i, (uuid, emisor, total, motivo) in enumerate(destinos):
        f = inicio + 2 + i
        if motivo:
            destino, por_que = "Excluido", motivo
        else:
            pendiente = (f"SUMPRODUCT((tblAnDed[UUID]=A{f})*"
                         '(tblAnDed[Propuesta]="Revisar")*'
                         '(tblAnDed[¿Deducible?]="")*'
                         '(tblAnDed[Importe a considerar]="")*'
                         '(tblAnDed[Estado SAT]<>"Cancelado"))')
            destino = (f'=IF({pendiente}>0,"Revisar",IF(SUMIFS('
                       f"tblAnDed[Se deduce],tblAnDed[UUID],A{f})<>0,"
                       '"Deducido","Excluido"))')
            por_que = (f"=INDEX(tblAnDed[Por qué],"
                       f"MATCH(A{f},tblAnDed[UUID],0))")
        for col, valor, formato in (
                ("A", uuid, None), ("B", emisor, None),
                ("C", total, est.DINERO), ("D", destino, None),
                ("E", por_que, None)):
            est.celda(ws, f"{col}{f}", valor, formato)
    escritor._tabla(ws, "tblAnDestino", inicio + 1, 1, ENC_DESTINO,
                    len(destinos))


def control_integridad(escritor):
    """(texto, valor, esperado, tolerancia) o None si no hay hoja Invoices."""
    letra = escritor.columnas("Invoices").get("UUID")
    if not letra:
        return None
    ultima = max(2, escritor.wb["Invoices"].max_row)
    rango = f"Invoices!${letra}$2:${letra}${ultima}"
    return ("CFDI de Invoices sin destino (ni deducido, ni excluido, ni por "
            "revisar)",
            f'=SUMPRODUCT((COUNTIF(tblAnDestino[UUID],{rango})=0)*'
            f'({rango}<>""))', 0, 0)
