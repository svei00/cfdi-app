"""Archivo .ics para importar en Google Calendar, Outlook o el telefono.

Hay un evento en CADA fecha de aviso (y uno el dia del vencimiento): así no
depende de que el calendario respete las alarmas del archivo. El UID es fijo por
RFC, vencimiento y etapa, para que reimportar actualice en vez de duplicar.
"""
from datetime import datetime, timedelta, timezone

from cfdi_app.avisos import reglas


def _escapar(texto):
    for viejo, nuevo in (("\\", "\\\\"), (";", "\\;"), (",", "\\,"), ("\n", "\\n")):
        texto = texto.replace(viejo, nuevo)
    return texto


def _doblar(linea):
    """RFC 5545: renglones de 75 octetos como maximo, sin partir una letra."""
    partes, actual = [], ""
    for letra in linea:
        if len((actual + letra).encode("utf-8")) > 74:
            partes.append(actual)
            actual = ""
        actual += letra
    partes.append(actual)
    return "\r\n ".join(partes)


def _evento(cliente, etapa, dia, titulo, sello):
    return [
        "BEGIN:VEVENT",
        f"UID:efirma-{cliente.rfc}-{cliente.vence:%Y%m%d}-{etapa}@cfdi-app",
        f"DTSTAMP:{sello}",
        f"DTSTART;VALUE=DATE:{dia:%Y%m%d}",
        f"DTEND;VALUE=DATE:{dia + timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{_escapar(titulo)}",
        f"DESCRIPTION:{_escapar(cliente.nombre)}",
        "TRANSP:TRANSPARENT",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{_escapar(titulo)}",
        "TRIGGER:PT9H",
        "END:VALARM",
        "END:VEVENT",
    ]


def generar(clientes, meses, dias, hoy):
    """(texto del .ics, numero de eventos). Solo fechas de hoy en adelante."""
    sello = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//cfdi-app//avisos e.firma//ES"]
    cuantos = 0
    for c in clientes:
        fechas = reglas.etapas(c.vence, meses, dias) + [("vence", c.vence)]
        for etapa, dia in fechas:
            if dia < hoy:
                continue
            titulo = (f"e.firma de {c.rfc} vence HOY" if etapa == "vence"
                      else f"e.firma de {c.rfc} vence el {c.vence:%d/%m/%Y}")
            lineas += _evento(c, etapa, dia, titulo, sello)
            cuantos += 1
    lineas.append("END:VCALENDAR")
    return "".join(_doblar(x) + "\r\n" for x in lineas), cuantos
