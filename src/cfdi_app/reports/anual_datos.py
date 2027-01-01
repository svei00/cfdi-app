# --- cfdi_app/reports/anual_datos.py ---
"""Dicts del parser -> datos normalizados de la declaracion anual. Puro.

Aqui se decide QUE cuenta (sin duplicados, cancelados ni sustituidos) y que
pagos faltan por llegar; el calculo vive en anual_motor y en las hojas.
"""
import calendar
import datetime as _dt
from dataclasses import dataclass, field

from cfdi_app.reports import (anual_clasificador, anual_otros999,
                              anual_parametros)
from cfdi_app.reports.anual_clasificador import normalizar
from cfdi_app.reports.pt_recibidas import (
    _codigo, _num, es_reexpedicion, esta_cancelado, facturas_relacionadas,
    indexar_pagos_por_uuid, notas_sin_relacion, separar_recibidas,
    uuids_del_lote,
)

# Periodicidad de pago (catalogo SAT) -> tarifa de retencion.
_PERIODICIDAD = {"02": "semanal", "03": "catorcenal", "04": "quincenal",
                 "05": "mensual", "10": "decenal"}
_NO_PROMEDIAR = ("002", "003", "021", "022", "023", "025")
_DIAS_PATRON_ACTIVO = 45
_DIAS_MES = 30.4
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre")


@dataclass
class Recibo:
    uuid: str
    fecha_pago: _dt.date
    rfc_patron: str
    patron: str
    tipo: str               # O ordinaria, E extraordinaria
    inicio: object
    fin: object
    periodicidad: str       # codigo SAT
    dias: float
    gravado: float
    exento: float
    isr: float
    estado_sat: str
    exclusion: str = ""
    grupo_pago: str = ""
    orden: int = 0          # 1 = el mas reciente de su grupo

    @property
    def cuenta(self):
        return (self.estado_sat.strip().lower() != "cancelado"
                and not self.exclusion)

    @property
    def mes(self):
        return self.fecha_pago.month


@dataclass
class Linea:
    uuid: str
    tipo: str               # P percepcion, D deduccion, O otro pago
    clave: str              # TipoPercepcion / TipoDeduccion / TipoOtroPago
    concepto: str
    llave: str
    gravado: float = 0.0
    exento: float = 0.0
    importe: float = 0.0
    grupo: str = ""         # grupo de exencion (percepciones)


@dataclass
class Evento:
    clave: str
    fecha: _dt.date
    pago: str
    rfc_patron: str
    patron: str
    grupo_pago: str
    tipo: str               # O | E
    periodicidad: str       # nombre de la tarifa
    salario_mensual: float
    anterior: object = None
    manual: bool = False


@dataclass
class LineaPendiente:
    evento: str
    llave: str
    clave: str
    concepto: str
    grupo: str
    grupo_pago: str
    gravado_fijo: object = None     # None = se estima por promedio
    exento_fijo: object = None


@dataclass
class Alumno:
    curp: str
    nombre: str
    niveles: set = field(default_factory=set)


@dataclass
class DatosAnual:
    rfc: str
    nombre: str
    ejercicio: int
    fecha_corte: _dt.date
    modo: str               # proyeccion | cerrado
    parametros: object
    recibos: list = field(default_factory=list)
    lineas: list = field(default_factory=list)
    deducciones: list = field(default_factory=list)
    alumnos: list = field(default_factory=list)
    eventos: list = field(default_factory=list)
    lineas_pendientes: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    repetidos: int = 0
    sin_estado_sat: int = 0
    faltantes: int = 0      # periodos anteriores al ultimo recibo sin CFDI
    otros999: list = field(default_factory=list)  # anual_otros999.OtroPago999
    subsidio_causado: float = 0.0   # atributo SubsidioCausado de los recibos
    destinos: list = field(default_factory=list)  # que paso con cada factura


# --- Utilidades ------------------------------------------------------------
def fecha_iso(texto):
    try:
        return _dt.date.fromisoformat(str(texto or "").strip()[:10])
    except ValueError:
        return None


def llave_de(tipo, clave, concepto):
    """'P038|SPEND DRIVEN BONUS'. Sin comodines, porque va a SUMIFS."""
    limpio = normalizar(concepto).translate(str.maketrans("", "", "*?~\""))
    return f"{tipo}{clave}|{limpio[:80].strip()}"


def _uuid(registro):
    return str(registro.get("UUID", "")).strip().upper()


def _es_nomina_de(registro, rfc):
    return (registro.get("CFDI_Type") == "Nomina"
            and str(registro.get("RFC Receptor") or "").upper() == rfc)


def _fin_de_mes(anio, mes):
    return _dt.date(anio, mes, calendar.monthrange(anio, mes)[1])


def siguiente_periodo(fin, periodicidad):
    """Ultimo dia del periodo de pago que sigue a `fin`, o None."""
    if periodicidad == "04":
        if fin.day <= 15:
            return _fin_de_mes(fin.year, fin.month)
        siguiente = fin + _dt.timedelta(days=1)
        return siguiente.replace(day=15)
    if periodicidad == "05":
        return _fin_de_mes((fin + _dt.timedelta(days=1)).year,
                           (fin + _dt.timedelta(days=1)).month)
    if periodicidad == "10":
        if fin.day <= 10:
            return fin.replace(day=20)
        if fin.day <= 20:
            return _fin_de_mes(fin.year, fin.month)
        return (fin + _dt.timedelta(days=1)).replace(day=10)
    if periodicidad in ("02", "03"):
        return fin + _dt.timedelta(days=7 if periodicidad == "02" else 14)
    return None


def _periodo_cubierto(fin_recibo, esperado, periodicidad):
    """Un recibo cubre el periodo si su fin cae en la misma quincena/decena/mes."""
    if periodicidad in ("02", "03"):
        margen = 3 if periodicidad == "02" else 6
        return abs((fin_recibo - esperado).days) <= margen
    if (fin_recibo.year, fin_recibo.month) != (esperado.year, esperado.month):
        return False
    if periodicidad == "04":
        return (fin_recibo.day <= 15) == (esperado.day <= 15)
    if periodicidad == "10":
        return min((fin_recibo.day - 1) // 10, 2) == min((esperado.day - 1) // 10, 2)
    return True


def nombre_periodo(fin, periodicidad):
    mes = MESES[fin.month - 1]
    if periodicidad == "04":
        return f"Quincena {1 if fin.day <= 15 else 2} de {mes}"
    if periodicidad == "05":
        return f"Sueldo de {mes}"
    return f"Periodo al {fin.day} de {mes}"


# --- Validacion del lote ---------------------------------------------------
def validar_lote(parsed, rfc, ejercicio):
    """Razon por la que no se puede hacer la anual, o None."""
    rfc = str(rfc or "").upper()
    if len(rfc) != 13:
        return "La declaración anual es para personas físicas (RFC de 13)."
    del_anio = [d for d in parsed or ()
                if _es_nomina_de(d, rfc)
                and (fecha_iso(d.get("Fecha Pago")) or _dt.date.min).year == ejercicio]
    if not del_anio:
        return (f"No hay recibos de nómina de {ejercicio} para {rfc} en la "
                "bóveda.")
    if any(str(d.get("Version") or "").startswith("3.") for d in del_anio):
        return (f"Los recibos de {ejercicio} son CFDI 3.3 y no traen el "
                "detalle necesario.")
    return None


# --- Recibos y renglones ---------------------------------------------------
def _sustituciones(registros):
    """{UUID original -> UUID del sustituto} cuando ambos estan en el lote."""
    por_uuid = {_uuid(d): d for d in registros if _uuid(d)}
    salida = {}
    for registro in registros:
        if not es_reexpedicion(registro) or esta_cancelado(registro):
            continue
        original = str(registro.get("UUID Relacion") or "").strip().upper()
        if original in por_uuid and original != _uuid(registro):
            salida[original] = _uuid(registro)
    return salida


def _recibos_y_lineas(datos, parsed, sustituidos, grupos):
    vistos, ajenas = set(), 0
    for registro in parsed:
        if registro.get("CFDI_Type") != "Nomina":
            continue
        if not _es_nomina_de(registro, datos.rfc):
            ajenas += 1
            continue
        uuid = _uuid(registro)
        fecha = fecha_iso(registro.get("Fecha Pago"))
        if uuid in vistos:
            datos.repetidos += 1
            continue
        vistos.add(uuid)
        if fecha is None:
            datos.avisos.append(f"Recibo {uuid[:8]} sin fecha de pago: no cuenta.")
            continue
        exclusion = ""
        if fecha.year != datos.ejercicio:
            exclusion = "Se pagó en otro ejercicio"
        elif uuid in sustituidos:
            exclusion = f"Sustituido por {sustituidos[uuid][:8]}"
        elif es_reexpedicion(registro):
            original = str(registro.get("UUID Relacion") or "").strip().upper()
            if original not in sustituidos:
                datos.avisos.append(
                    f"El recibo {uuid[:8]} sustituye a uno que no está en la "
                    "bóveda; se cuenta.")
        rfc_patron = str(registro.get("RFC Emisor") or "").upper()
        datos.recibos.append(Recibo(
            uuid=uuid, fecha_pago=fecha, rfc_patron=rfc_patron,
            patron=registro.get("Nombre Emisor") or rfc_patron,
            tipo="E" if registro.get("Tipo Nomina") == "E" else "O",
            inicio=fecha_iso(registro.get("Fecha Inicial Pago")),
            fin=fecha_iso(registro.get("Fecha Final Pago")) or fecha,
            periodicidad=str(registro.get("Periodicidad Pago") or "").strip(),
            dias=_num(registro.get("Num Dias Pagados")),
            gravado=_num(registro.get("TotalGravado")),
            exento=_num(registro.get("TotalExcento")),
            isr=_num(registro.get("ImpuestosRetenidos")),
            estado_sat=str(registro.get("Estado SAT") or ""),
            exclusion=exclusion))
        for p in registro.get("PercepcionesDetalle") or ():
            clave = p.get("TipoPercepcion", "")
            gravado = _num(p.get("ImporteGravado"))
            exento = _num(p.get("ImporteExento"))
            datos.lineas.append(Linea(
                uuid, "P", clave, p.get("Concepto", ""),
                llave_de("P", clave, p.get("Concepto")), gravado, exento,
                gravado + exento, grupos.get(clave, "OT")))
        if datos.recibos[-1].cuenta:
            datos.subsidio_causado = round(datos.subsidio_causado + sum(
                _num(x.get("SubsidioCausado"))
                for x in registro.get("OtrosPagosDetalle") or ()), 2)
        for tipo, origen, campo in (("D", "DeduccionesDetalle", "TipoDeduccion"),
                                    ("O", "OtrosPagosDetalle", "TipoOtroPago")):
            for x in registro.get(origen) or ():
                clave = x.get(campo, "")
                datos.lineas.append(Linea(
                    uuid, tipo, clave, x.get("Concepto", ""),
                    llave_de(tipo, clave, x.get("Concepto")),
                    importe=_num(x.get("Importe"))))
    if ajenas:
        datos.avisos.append(f"{ajenas} recibos de nómina son de otro "
                            "receptor y no se incluyen.")


def _agrupar(datos):
    """Asigna grupo_pago y orden (1 = mas reciente) a cada recibo."""
    claves_por_uuid = {}
    for linea in datos.lineas:
        if linea.tipo == "P":
            claves_por_uuid.setdefault(linea.uuid, set()).add(linea.clave)
    for r in datos.recibos:
        if r.tipo == "E":
            claves = "-".join(sorted(claves_por_uuid.get(r.uuid, ())))
            r.grupo_pago = f"{r.rfc_patron}|E|{claves}"
        elif r.periodicidad == "04":
            r.grupo_pago = f"{r.rfc_patron}|O|{1 if r.fin.day <= 15 else 2}"
        else:
            r.grupo_pago = f"{r.rfc_patron}|O"
    for r in datos.recibos:
        if r.cuenta:
            r.orden = 1 + sum(
                1 for o in datos.recibos
                if o.cuenta and o.grupo_pago == r.grupo_pago
                and o.fecha_pago > r.fecha_pago)


# --- Pagos pendientes ------------------------------------------------------
def _salario_diario(recibos, lineas):
    """Sueldo (clave 001) entre dias pagados, de los ultimos 6 recibos."""
    con_sueldo = []
    for r in sorted(recibos, key=lambda x: x.fecha_pago, reverse=True):
        sueldo = sum(x.gravado + x.exento for x in lineas
                     if x.uuid == r.uuid and x.tipo == "P" and x.clave == "001")
        if sueldo and r.dias:
            con_sueldo.append((sueldo, r.dias))
    ultimos = con_sueldo[:6]
    dias = sum(d for _s, d in ultimos)
    return sum(s for s, _d in ultimos) / dias if dias else 0.0


def _anterior(previos, rfc, evento_fin, periodicidad, ejercicio):
    """Gravado del mismo pago del año anterior (solo referencia)."""
    try:
        objetivo = evento_fin.replace(year=ejercicio - 1)
    except ValueError:
        return None
    halladas = [
        _num(d.get("TotalGravado")) for d in previos
        if str(d.get("RFC Emisor") or "").upper() == rfc
        and d.get("Tipo Nomina") != "E" and not esta_cancelado(d)
        and fecha_iso(d.get("Fecha Final Pago"))
        and _periodo_cubierto(fecha_iso(d.get("Fecha Final Pago")), objetivo,
                              periodicidad)]
    return sum(halladas) if halladas else None


def _lineas_tipicas(datos, grupo_pago, excluir=()):
    """Claves presentes en 2 de los ultimos 3 recibos contados del grupo."""
    recientes = [r for r in datos.recibos
                 if r.cuenta and r.grupo_pago == grupo_pago and r.orden <= 3]
    uuids = {r.uuid for r in recientes}
    minimo = min(2, len(uuids))
    vistas = {}
    for linea in datos.lineas:
        if linea.uuid in uuids and linea.tipo == "P" and linea.clave not in excluir:
            vistas.setdefault(linea.llave, (linea, set()))[1].add(linea.uuid)
    return [linea for linea, en in vistas.values() if len(en) >= minimo]


def _agregar_evento(datos, evento, tipicas):
    datos.eventos.append(evento)
    for linea in tipicas:
        datos.lineas_pendientes.append(LineaPendiente(
            evento=evento.clave, llave=linea.llave, clave=linea.clave,
            concepto=linea.concepto, grupo=linea.grupo,
            grupo_pago=evento.grupo_pago))


def _pendientes_de_patron(datos, rfc, previos):
    ejercicio, corte = datos.ejercicio, datos.fecha_corte
    contados = [r for r in datos.recibos if r.cuenta and r.rfc_patron == rfc]
    con_sueldo = {x.uuid for x in datos.lineas
                  if x.tipo == "P" and x.clave == "001"}
    ordinarios = sorted(
        (r for r in contados if r.tipo == "O" and r.uuid in con_sueldo),
        key=lambda r: r.fin)
    if len(ordinarios) < 2:
        return
    patron, periodicidad = ordinarios[-1].patron, ordinarios[-1].periodicidad
    ultimo_fin = ordinarios[-1].fin
    tarifa = _PERIODICIDAD.get(periodicidad)
    diario = _salario_diario(ordinarios, datos.lineas)

    # Huecos ANTES del ultimo recibo: se avisan, nunca se estiman.
    if tarifa:
        esperado = siguiente_periodo(ordinarios[0].fin, periodicidad)
        while esperado and esperado < ultimo_fin:
            if (esperado.year == ejercicio
                    and not _periodo_cubierto(ultimo_fin, esperado, periodicidad)
                    and not any(_periodo_cubierto(r.fin, esperado, periodicidad)
                                for r in ordinarios)):
                datos.faltantes += 1
                datos.avisos.append(
                    f"Falta el recibo: {nombre_periodo(esperado, periodicidad).lower()} "
                    f"({patron}); descárgalo.")
            esperado = siguiente_periodo(esperado, periodicidad)

    if datos.modo == "cerrado" or (corte - ultimo_fin).days > _DIAS_PATRON_ACTIVO:
        # Aqui ya no se estima nada, asi que al menos se avisa.
        _avisar_final_sin_recibos(datos, patron, periodicidad, ultimo_fin)
        return
    if not tarifa:
        datos.avisos.append(
            f"Periodicidad {periodicidad} de {patron}: sin proyección automática.")
        return

    # 1) Periodos ordinarios que faltan hasta el 31 de diciembre.
    esperado = siguiente_periodo(ultimo_fin, periodicidad)
    while esperado and esperado <= _dt.date(ejercicio, 12, 31):
        grupo = (f"{rfc}|O|{1 if esperado.day <= 15 else 2}"
                 if periodicidad == "04" else f"{rfc}|O")
        base = grupo if any(r.grupo_pago == grupo for r in contados) else (
            ordinarios[-1].grupo_pago)
        evento = Evento(
            clave=f"{rfc}|{esperado.isoformat()}|O", fecha=esperado,
            pago=nombre_periodo(esperado, periodicidad), rfc_patron=rfc,
            patron=patron, grupo_pago=base, tipo="O", periodicidad=tarifa,
            salario_mensual=diario * _DIAS_MES,
            anterior=_anterior(previos, rfc, esperado, periodicidad, ejercicio))
        _agregar_evento(datos, evento,
                        _lineas_tipicas(datos, base, _NO_PROMEDIAR))
        esperado = siguiente_periodo(esperado, periodicidad)

    # 2) Pagos extraordinarios de los 3 meses previos que faltan en diciembre.
    extraordinarios = {r.grupo_pago for r in contados if r.tipo == "E"}
    for grupo in sorted(extraordinarios):
        meses = {r.mes for r in contados if r.grupo_pago == grupo}
        if {9, 10, 11} <= meses and 12 not in meses:
            evento = Evento(
                clave=f"{grupo}|12", fecha=_dt.date(ejercicio, 12, 31),
                pago="Pago extraordinario de diciembre", rfc_patron=rfc,
                patron=patron, grupo_pago=grupo, tipo="E",
                periodicidad="mensual", salario_mensual=diario * _DIAS_MES)
            _agregar_evento(datos, evento,
                            _lineas_tipicas(datos, grupo, _NO_PROMEDIAR))

    # 3) Aguinaldo que todavia no aparece.
    uuids = {r.uuid for r in contados}
    if not any(x.uuid in uuids and x.tipo == "P" and x.clave == "002"
               for x in datos.lineas):
        _aguinaldo(datos, rfc, patron, diario, contados)


def _avisar_final_sin_recibos(datos, patron, periodicidad, ultimo_fin):
    """Avisa si los recibos de `patron` no llegan al 31 de diciembre.

    Pasa en enero cuando falta descargar la ultima quincena: el saldo se ve
    completo y no lo esta. No suma nada; tambien sale si la persona dejo ese
    trabajo, y por eso el aviso lo pregunta.
    """
    if periodicidad not in _PERIODICIDAD:
        return
    siguiente = siguiente_periodo(ultimo_fin, periodicidad)
    if not siguiente or siguiente > _dt.date(datos.ejercicio, 12, 31):
        return
    datos.avisos.append(
        f"No hay recibos de {patron} después del {ultimo_fin:%d/%m/%Y}. Si "
        "seguías trabajando ahí, descárgalos: sin ellos el saldo está incompleto.")


def _aguinaldo(datos, rfc, patron, diario, contados):
    if diario <= 0:
        return
    ejercicio, par = datos.ejercicio, datos.parametros
    enero = _dt.date(ejercicio, 1, 1)
    primero = min(r.inicio or r.fin for r in contados)
    # Sin fecha de ingreso confiable: si su primer pago es de enero, año completo.
    desde = enero if primero <= enero + _dt.timedelta(days=15) else primero
    dias = (_dt.date(ejercicio, 12, 31) - desde).days + 1
    total_dias = (_dt.date(ejercicio, 12, 31) - enero).days + 1
    importe = round(15 * diario * dias / total_dias, 2)   # minimo LFT art. 87
    pagados = {r.uuid for r in datos.recibos if r.cuenta}
    exento_previo = sum(x.exento for x in datos.lineas
                        if x.uuid in pagados and x.grupo == "AG")
    exento = round(max(0.0, min(importe, par.v("pAgui") * par.uma_diaria
                                - exento_previo)), 2)
    evento = Evento(
        clave=f"{rfc}|AGUINALDO", fecha=_dt.date(ejercicio, 12, 20),
        pago="Aguinaldo", rfc_patron=rfc, patron=patron,
        grupo_pago=f"{rfc}|E|002", tipo="E", periodicidad="mensual",
        salario_mensual=diario * _DIAS_MES)
    datos.eventos.append(evento)
    datos.lineas_pendientes.append(LineaPendiente(
        evento=evento.clave, llave=llave_de("P", "002", "Aguinaldo"),
        clave="002", concepto="Aguinaldo", grupo="AG",
        grupo_pago=evento.grupo_pago,
        gravado_fijo=round(importe - exento, 2), exento_fijo=exento))
    datos.avisos.append(
        f"Aguinaldo de {patron} estimado con el mínimo de ley (15 días); "
        "captura el importe real en Anual Ingresos.")


# --- Deducciones ------------------------------------------------------------
def _deducciones(datos, parsed, pagos, sustituidos):
    vistos = set()
    facturas, notas = separar_recibidas(parsed, datos.rfc)
    ctx = anual_clasificador.Contexto(
        datos.ejercicio, indexar_pagos_por_uuid(pagos), sustituidos)
    incluidas = set()
    for cfdi in facturas:
        uuid = _uuid(cfdi)
        if uuid in vistos:
            datos.repetidos += 1
            continue
        vistos.add(uuid)
        fecha = anual_clasificador._fecha(cfdi.get("Fecha Emision"))
        if not anual_clasificador.es_candidato(cfdi):
            continue
        en_el_anio = fecha and fecha.year == datos.ejercicio
        pagado_en_el_anio = any(
            p.get("mes") and p["mes"][0] == datos.ejercicio
            for p in ctx.pagos.get(uuid, ()))
        if not (en_el_anio or pagado_en_el_anio):
            continue
        filas = anual_clasificador.clasificar(cfdi, ctx)
        datos.deducciones.extend(filas)
        incluidas.add(uuid)
        for fila in filas:
            if fila.aviso:
                datos.avisos.append(fila.aviso)
        _alumnos(datos, cfdi)
    _notas_de_credito(datos, notas, notas_sin_relacion(parsed, datos.rfc),
                      ctx, vistos, incluidas,
                      {_uuid(c) for c in facturas})

    # Descuentos de nomina que pueden ser deducibles.
    contados = {r.uuid: r for r in datos.recibos if r.cuenta}
    por_llave = {}
    for linea in datos.lineas:
        if linea.tipo == "D" and linea.uuid in contados:
            grupo = por_llave.setdefault(linea.llave, [linea, 0.0, contados[linea.uuid]])
            grupo[1] += linea.importe
    for llave, (linea, importe, recibo) in sorted(por_llave.items()):
        fila = anual_clasificador.clasificar_nomina(
            llave, linea.concepto, linea.clave, importe, recibo.patron,
            _dt.date(datos.ejercicio, 12, 31))
        if fila:
            datos.deducciones.append(fila)

    orden = {"Sí": 0, "Revisar": 1, "No": 2}
    datos.deducciones.sort(key=lambda f: (orden[f.propuesta], f.emisor,
                                          f.fecha or _dt.date.max))


def _notas_de_credito(datos, ligadas, sueltas, ctx, vistos, incluidas,
                      en_el_lote):
    """Ninguna nota del ejercicio desaparece: resta, se excluye con motivo o
    queda "Revisar"."""
    netean = {id(nota) for nota in ligadas}
    for nota in list(ligadas) + list(sueltas):
        uuid = _uuid(nota)
        if uuid in vistos:
            continue
        vistos.add(uuid)
        relacionado = str(nota.get("UUID Relacion") or "").strip().upper()
        liga = id(nota) in netean
        facturas = facturas_relacionadas(nota)
        if liga and len(facturas) > 1:
            _nota_de_varias_facturas(datos, nota, facturas, ctx, incluidas,
                                     en_el_lote)
            continue
        if liga and relacionado in incluidas:
            origen = next(f for f in datos.deducciones if f.uuid == relacionado)
            for fila in anual_clasificador.clasificar(nota, ctx, True):
                fila.rubro = origen.rubro
                fila.propuesta = "No" if origen.propuesta == "No" else "Sí"
                fila.motivo = ("Nota de crédito: resta lo que se deduzca de su "
                               f"factura {relacionado[:8]}")
                # Resta del mismo alumno ANTES de aplicar su tope.
                fila.curp = fila.curp or origen.curp
                fila.relacionado = relacionado
                datos.deducciones.append(fila)
            continue
        fecha = anual_clasificador._fecha(nota.get("Fecha Emision"))
        if not fecha or fecha.year != datos.ejercicio:
            continue
        if uuid in ctx.sustituidos or (liga and relacionado in en_el_lote):
            continue    # queda como excluida en la tabla de destinos
        motivo = ("La factura que corrige no está en este lote"
                  if liga else "Nota de crédito sin factura relacionada")
        fila = anual_clasificador.clasificar_nota_suelta(
            nota, ctx, motivo + ": no se resta sola. Si corrige un gasto que "
            "dedujiste, contesta Sí")
        datos.deducciones.append(fila)


def _nota_de_varias_facturas(datos, nota, facturas, ctx, incluidas,
                             en_el_lote):
    """El XML no dice cuanto toca a cada factura: queda "Revisar" y no se resta
    sola. Si ninguna es deduccion y todas estan en el lote, no afecta."""
    if _uuid(nota) in ctx.sustituidos:
        return
    deducidas = [u for u in facturas if u in incluidas]
    fecha = anual_clasificador._fecha(nota.get("Fecha Emision"))
    if not deducidas:
        if (not fecha or fecha.year != datos.ejercicio
                or all(u in en_el_lote for u in facturas)):
            return
    fila = anual_clasificador.clasificar_nota_suelta(
        nota, ctx, f"Ampara {len(facturas)} facturas y el XML no dice cuánto "
        "toca a cada una: no se resta sola. Si la contestas Sí, se resta "
        "completa; si no, pon el importe")
    if deducidas:   # mismo rubro y alumno que la primera que si se deduce
        origen = next(f for f in datos.deducciones if f.uuid == deducidas[0])
        fila.rubro, fila.curp = origen.rubro, origen.curp
    datos.deducciones.append(fila)


def _destinos(datos, facturas):
    """Que paso con CADA factura del lote (control de integridad)."""
    en_tabla = {f.uuid for f in datos.deducciones if f.uuid}
    vistos = set()
    for cfdi in facturas:
        uuid = _uuid(cfdi)
        if not uuid or uuid in vistos:
            continue
        vistos.add(uuid)
        motivo = ""
        if uuid not in en_tabla:
            fecha = anual_clasificador._fecha(cfdi.get("Fecha Emision"))
            if str(cfdi.get("RFC Receptor") or "").upper() != datos.rfc:
                motivo = "No es un comprobante recibido por este RFC"
            elif cfdi.get("Tipo") == "NotaCredito":
                motivo = ("Nota de crédito de un gasto que no está entre las "
                          "deducciones del año")
            elif not anual_clasificador.es_candidato(cfdi):
                uso = cfdi.get("UsoCFDI") or "sin uso"
                motivo = f"Uso {uso}: no es una deducción personal"
            elif not fecha or fecha.year != datos.ejercicio:
                motivo = "Emitido y pagado fuera del ejercicio"
            else:
                motivo = "No entra a las deducciones personales"
        datos.destinos.append((uuid, cfdi.get("Nombre Emisor") or "",
                               _num(cfdi.get("Total")), motivo))


def _alumnos(datos, cfdi):
    for curp, (nombre, nivel, _importe) in anual_clasificador.alumnos_de(cfdi).items():
        if not curp:
            continue
        alumno = next((a for a in datos.alumnos if a.curp == curp), None)
        if alumno is None:
            alumno = Alumno(curp, nombre)
            datos.alumnos.append(alumno)
        alumno.niveles.add(_nivel(nivel))


def _nivel(texto):
    limpio = normalizar(texto)
    for clave, marca in (("preescolar", "PREESCOLAR"), ("primaria", "PRIMARIA"),
                         ("secundaria", "SECUNDARIA"), ("tecnico", "TECNICO"),
                         ("bachillerato", "BACHILLERATO")):
        if marca in limpio:
            return clave
    return ""


# --- Entrada principal -----------------------------------------------------
def preparar(parsed, rfc, ejercicio, hoy, parsed_anterior=(), parametros=None):
    """DatosAnual de `rfc` en `ejercicio` a la fecha `hoy`."""
    rfc = str(rfc).upper()
    par = parametros or anual_parametros.obtener(ejercicio, hoy=hoy)
    modo = "cerrado" if hoy > _dt.date(ejercicio + 1, 1, 15) else "proyeccion"
    nomina = [d for d in parsed if _es_nomina_de(d, rfc)]
    nombre = next((d.get("Nombre Receptor") for d in nomina
                   if d.get("Nombre Receptor")), rfc)
    datos = DatosAnual(rfc=rfc, nombre=nombre, ejercicio=ejercicio,
                       fecha_corte=hoy, modo=modo, parametros=par)
    facturas = [d for d in parsed if d.get("CFDI_Type") == "Invoice"]
    pagos = [d for d in parsed if d.get("CFDI_Type") == "Pago"]
    sustituidos = _sustituciones(nomina + facturas)
    _recibos_y_lineas(datos, parsed, sustituidos, par.grupos_percepcion)
    _agrupar(datos)
    _deducciones(datos, [d for d in parsed if d.get("CFDI_Type") == "Invoice"],
                 pagos, sustituidos)

    previos = [d for d in parsed_anterior or () if _es_nomina_de(d, rfc)]
    for patron in sorted({r.rfc_patron for r in datos.recibos if r.cuenta}):
        _pendientes_de_patron(datos, patron, previos)
    datos.eventos.sort(key=lambda e: (e.fecha, e.clave))
    _destinos(datos, facturas)
    datos.otros999 = anual_otros999.reunir(datos.recibos, datos.lineas,
                                           normalizar)

    vistos = set()
    for registro in nomina + facturas + pagos:
        uuid = str(registro.get("UUID") or registro.get("UUID CFDI") or "").upper()
        estado = str(registro.get("Estado SAT") or "").strip().lower()
        if uuid and uuid not in vistos:
            vistos.add(uuid)
            datos.sin_estado_sat += estado in ("", "error")
    if datos.sin_estado_sat:
        datos.avisos.append(f"{datos.sin_estado_sat} CFDI sin respuesta del "
                            "SAT: no se sabe si siguen vigentes.")
    if datos.repetidos:
        datos.avisos.append(f"{datos.repetidos} CFDI repetidos en la bóveda; "
                            "solo cuenta el primero.")
    separacion = sum(x.gravado + x.exento for x in datos.lineas
                     if x.grupo == "SEP")
    if separacion:
        datos.avisos.append("Hay pagos por separación: falta su cálculo "
                            "propio (LISR 95).")
    datos.avisos.extend(par.avisos)
    return datos
