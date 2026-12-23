"""Comprobantes inventados (RFC y UUID ficticios) para la declaracion anual.

Tienen la forma de los diccionarios del parser, que es lo que consumen la
declaracion anual y el exportador.
"""
import calendar
import datetime as dt

from cfdi_app import core

RFC = "PEPJ800101AAA"
NOMBRE = "PERSONA DE PRUEBA"
PATRON = "EMP900101AAA"
EJERCICIO = 2026
HOY = dt.date(2026, 12, 22)


def uuid(n):
    return f"AAAAAAAA-0000-4000-8000-{n:012d}"


def recibo(n, fin, pago=None, sueldo=50000.0, vales=1000.0, isr=12000.0,
           extra=(), deducciones=(), tipo="O", estado="Vigente"):
    pago = pago or fin
    percepciones = [] if tipo == "E" else [
        _percepcion("001", "Sueldo", sueldo, 0.0),
        _percepcion("029", "Vales de despensa", 0.0, vales)]
    percepciones += [_percepcion(*x) for x in extra]
    gravado = sum(float(p["ImporteGravado"]) for p in percepciones)
    exento = sum(float(p["ImporteExento"]) for p in percepciones)
    inicio = fin.replace(day=1 if fin.day <= 15 else 16)
    return {
        "CFDI_Type": "Nomina", "Version": "4.0", "UUID": uuid(n),
        "Fecha Pago": pago.isoformat(), "Fecha Inicial Pago": inicio.isoformat(),
        "Fecha Final Pago": fin.isoformat(), "Num Dias Pagados": 15,
        "Periodicidad Pago": "04", "Tipo Nomina": tipo,
        "TotalGravado": round(gravado, 2), "TotalExcento": round(exento, 2),
        "ImpuestosRetenidos": isr, "RFC Emisor": PATRON,
        "Nombre Emisor": "EMPRESA DE PRUEBA", "RFC Receptor": RFC,
        "Nombre Receptor": NOMBRE, "Tipo Relacion": "", "UUID Relacion": "",
        "Estado SAT": estado,
        "PercepcionesDetalle": percepciones,
        "DeduccionesDetalle": [
            {"TipoDeduccion": c, "Concepto": t, "Importe": f"{v:.2f}"}
            for c, t, v in (("002", "ISR", isr),) + tuple(deducciones)],
        "OtrosPagosDetalle": [],
    }


def _percepcion(clave, concepto, gravado, exento):
    return {"TipoPercepcion": clave, "Clave": clave, "Concepto": concepto,
            "ImporteGravado": f"{gravado:.2f}", "ImporteExento": f"{exento:.2f}"}


def quincenas(hasta=dt.date(2026, 12, 15), desde=1):
    """Una nomina por quincena de 2026 hasta `hasta`."""
    salida = []
    n = desde
    for mes in range(1, 13):
        for dia in (15, calendar.monthrange(EJERCICIO, mes)[1]):
            fin = dt.date(EJERCICIO, mes, dia)
            if fin <= hasta:
                salida.append(recibo(
                    n, fin, deducciones=(("004", "Seguro Gastos Médicos", 100.0),)))
                n += 1
    return salida


def factura(n, total, uso, concepto, forma="03", metodo="PUE",
            clave="85121500", iedu=None, estado="Vigente",
            emisor="CLINICA DE PRUEBA", fecha="10/03/2026", tipo="Factura",
            relacionado="", tipo_relacion=""):
    detalle = {"ClaveProdServ": clave, "Descripcion": concepto,
               "Importe": total, "Descuento": 0}
    if iedu:
        detalle["Complemento"] = dict(iedu, tipo="iedu")
    return {
        "CFDI_Type": "Invoice", "Version": "4.0", "UUID": uuid(n), "Tipo": tipo,
        "Fecha Emision": fecha, "RFC Emisor": "CLI900101AAA",
        "Nombre Emisor": emisor, "RFC Receptor": RFC,
        "Nombre Receptor": NOMBRE, "UsoCFDI": uso, "Conceptos": concepto,
        "FormaDePago": forma, "Metodo de Pago": metodo, "Total": total,
        "Moneda": "MXN", "Tipo De Cambio": 1.0, "Estado SAT": estado,
        "Tipo Relacion": tipo_relacion, "UUID Relacion": relacionado,
        "ConceptosDetalle": [detalle],
    }


def pago(n, factura_n, importe, fecha="10/06/2026 00:00:00"):
    return {
        "CFDI_Type": "Pago", "UUID CFDI": uuid(n), "Estado SAT": "Vigente",
        "FechaPago": fecha, "FormaDePagoP": "03 - Transferencia",
        "IdDocumento Relacionado": uuid(factura_n), "ImpPagado": importe,
        "RFC Receptor CFDI": RFC,
    }


def facturas():
    primaria = {"nombreAlumno": "ALUMNA DE PRUEBA", "CURP": "PEPA150101MDFXXX01",
                "nivelEducativo": "Primaria", "autRVOE": "123"}
    return [
        factura(101, 3000.0, "D01", "Consulta médica"),
        factura(102, 500.0, "D01", "Consulta en efectivo", forma="01"),
        factura(103, 20000.0, "D10", "Colegiatura marzo", iedu=primaria,
                clave="86121500", emisor="COLEGIO DE PRUEBA"),
        factura(104, 7000.0, "D10", "Materia en línea", clave="86121700"),
        factura(105, 10000.0, "D09", "Aportación al plan personal de retiro",
                clave="84131602"),
        factura(106, 4000.0, "D01", "Tratamiento dental", metodo="PPD",
                forma="99"),
        factura(107, 900.0, "D01", "Estudios de laboratorio", metodo="PPD",
                forma="99"),
        factura(108, 999.0, "D01", "Consulta cancelada", estado="Cancelado"),
        factura(109, 200.0, "G02", "Descuento sobre consulta", tipo="NotaCredito",
                relacionado=uuid(101), tipo_relacion="01"),
        factura(101, 3000.0, "D01", "Consulta médica"),          # repetida
        factura(110, 1500.0, "D01", "Lentes graduados", clave="42142901"),
    ]


def lote():
    return quincenas() + facturas() + [pago(201, 106, 4000.0)]


def resultado(registros=None):
    """ProcessResult como el que devuelve core.process_paths."""
    registros = lote() if registros is None else registros
    r = core.ProcessResult()
    r.all_parsed_data = registros
    r.invoice_data = [x for x in registros if x["CFDI_Type"] == "Invoice"]
    r.nomina_data = [x for x in registros if x["CFDI_Type"] == "Nomina"]
    r.pagos_data = [x for x in registros if x["CFDI_Type"] == "Pago"]
    return r
