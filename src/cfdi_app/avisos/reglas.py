"""Cuando toca avisar. Solo fechas: nada de disco ni de red.

Cada vencimiento tiene «etapas» (5 meses antes, 3 meses antes, ..., 15 dias
antes y, ya vencida, una por mes). En un dia solo hay UNA etapa vigente, la mas
urgente: si la PC estuvo apagada semanas no salen los avisos atrasados juntos.
"""
import calendar
from datetime import date, timedelta

VENCIDA = "vencida"


def sumar_meses(fecha, meses):
    """31/03 menos un mes = ultimo dia de febrero."""
    total = fecha.year * 12 + fecha.month - 1 + meses
    anio, mes = divmod(total, 12)
    return date(anio, mes + 1, min(fecha.day, calendar.monthrange(anio, mes + 1)[1]))


def etapas(vence, meses, dias):
    """[(clave, fecha desde la que toca)] antes del vencimiento, en orden."""
    lista = [(f"{m}m", sumar_meses(vence, -m)) for m in meses]
    lista += [(f"{d}d", vence - timedelta(days=d)) for d in dias]
    return sorted(lista, key=lambda e: e[1])


def etapa_actual(vence, hoy, meses, dias):
    """La clave de la etapa vigente, o None si todavia falta mucho."""
    if hoy > vence:
        cumplidos = 0
        while sumar_meses(vence, cumplidos + 1) < hoy:
            cumplidos += 1
        return f"{VENCIDA}{cumplidos}"
    pasadas = [clave for clave, desde in etapas(vence, meses, dias) if desde <= hoy]
    return pasadas[-1] if pasadas else None


def cuando(vence, hoy):
    """«vence el 03/05/2027 (en 132 días)», «vence hoy» o «venció el ...»."""
    faltan = (vence - hoy).days
    if faltan < 0:
        return f"venció el {vence:%d/%m/%Y}"
    if faltan == 0:
        return f"vence hoy, {vence:%d/%m/%Y}"
    return f"vence el {vence:%d/%m/%Y} (en {faltan} {'día' if faltan == 1 else 'días'})"
