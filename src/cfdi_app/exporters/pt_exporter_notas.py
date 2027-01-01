"""Lista de notas de credito recibidas en las hojas PT-Recibidas.

Antes, una nota sin factura relacionada desaparecia sin aviso. Ahora salen
todas, y se dice cuales si se restaron en el resumen y cuales no.
"""
from openpyxl.styles import Font, PatternFill

from cfdi_app.reports import pt_recibidas as pt

_ENCABEZADO = ("Nota de crédito (UUID)", "Fecha", "Emisor", "Total MXN",
               "UUID relacionado", "¿Restada en el resumen?")
_MONEDA = '"$"#,##0.00'
_BANDA = PatternFill("solid", fgColor="F2F2F2")


def filas(parsed, rfc_sujeto):
    """(uuid, fecha, emisor, total, relacionado, restada) de cada nota."""
    _, netean = pt.separar_recibidas(parsed, rfc_sujeto)
    sueltas = pt.notas_sin_relacion(parsed, rfc_sujeto)
    salida = []
    for nota, liga in [(n, True) for n in netean] + [(n, False) for n in sueltas]:
        relacionadas = pt.facturas_relacionadas(nota)
        if pt.esta_cancelado(nota):
            restada = "Cancelada: no cuenta"
        elif liga and len(relacionadas) > 1:
            # El resumen suma por mes, asi que la nota completa si se resta.
            restada = f"Sí, ampara {len(relacionadas)} facturas: revisar"
        elif liga:
            restada = "Sí"
        else:
            restada = "No: sin factura relacionada, revisar"
        total = pt._a_mxn(nota.get("Total"), nota.get("Tipo De Cambio", 1.0))
        salida.append((
            str(nota.get("UUID", "")).upper(), nota.get("Fecha Emision", ""),
            nota.get("Nombre Emisor") or nota.get("RFC Emisor") or "", total,
            ", ".join(relacionadas), restada))
    return salida


def aviso_resumen(notas):
    """Texto para el resumen mensual, o "" si no hay nada que revisar."""
    textos = []
    sueltas = [n for n in notas if n[5].startswith("No")]
    if sueltas:
        textos.append(
            f"{len(sueltas)} nota(s) de crédito por ${sum(n[3] for n in sueltas):,.2f} "
            "sin factura relacionada no están restadas: revísalas en el detalle.")
    varias = [n for n in notas if n[5].endswith("revisar") and n[5].startswith("Sí")]
    if varias:
        textos.append(
            f"{len(varias)} nota(s) de crédito por ${sum(n[3] for n in varias):,.2f} "
            "amparan varias facturas y se restaron completas: revisa que todas "
            "sean deducibles.")
    return " ".join(textos)


def escribir_lista(ws, notas):
    """Bloque al final del detalle, fuera de las sumas de conciliacion."""
    if not notas:
        return
    inicio = ws.max_row + 2
    ws.cell(row=inicio, column=1,
            value="Notas de crédito recibidas").font = Font(bold=True)
    for columna, titulo in enumerate(_ENCABEZADO, start=1):
        ws.cell(row=inicio + 1, column=columna, value=titulo).font = Font(
            bold=True)
    for i, nota in enumerate(notas):
        fila = inicio + 2 + i
        for columna, valor in enumerate(nota, start=1):
            celda = ws.cell(row=fila, column=columna, value=valor)
            if columna == 4:
                celda.number_format = _MONEDA
            if i % 2:
                celda.fill = _BANDA


def escribir_aviso(ws, notas):
    texto = aviso_resumen(notas)
    if texto:
        celda = ws.cell(row=ws.max_row + 2, column=1, value=texto)
        celda.font = Font(bold=True, color="9C0006")
