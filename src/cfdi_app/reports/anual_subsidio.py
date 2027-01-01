"""Subsidio para el empleo: el parametro por fecha de vigencia. Puro.

Dentro de un mismo año hay DOS porcentajes: enero usa uno propio sobre la UMA
que seguia vigente (la del año anterior) y de febrero en adelante rige el
general sobre la UMA nueva. Cada decreto trae tambien el ingreso mensual tope.

La declaracion anual NO calcula el subsidio: toma el que dicen los CFDI. Esto
es referencia visible en Anual Parametros y Fundamentos. Fuente: leyes-mx,
decretos/subsidio-empleo (DOF 01-05-2024 y sus modificaciones).
"""
from dataclasses import dataclass

_DIAS_MES = 30.4
_DOF = "https://dof.gob.mx/nota_detalle.php?codigo={}&fecha={}"


@dataclass(frozen=True)
class Decreto:
    publicado: str          # fecha del DOF
    pct_enero: float
    pct_resto: float
    ingreso_tope: float     # ingreso mensual maximo con derecho
    url: str


# ejercicio -> decreto vigente. Un año nuevo se agrega aqui y nada mas.
DECRETOS = {
    2025: Decreto("31/12/2024", 0.1439, 0.138, 10171.00,
                  _DOF.format("5746529", "31/12/2024")),
    2026: Decreto("31/12/2025", 0.1559, 0.1502, 11492.66,
                  _DOF.format("5777649", "31/12/2025")),
    2027: Decreto("28/12/2026", 0.1782, 0.1713, 12699.39,
                  _DOF.format("5809124", "28/12/2026")),
}


def porcentaje(fecha):
    """Porcentaje de la UMA mensual que rige en `fecha`, o None sin decreto."""
    decreto = DECRETOS.get(fecha.year)
    if decreto is None:
        return None
    return decreto.pct_enero if fecha.month == 1 else decreto.pct_resto


def subsidio_mensual(fecha, uma_diaria):
    """Monto mensual en `fecha`, con la UMA diaria VIGENTE ese dia (en enero es
    la del año anterior). None si falta el decreto o la UMA: no se inventa."""
    pct = porcentaje(fecha)
    if pct is None or not uma_diaria:
        return None
    return round(pct * round(uma_diaria * _DIAS_MES, 2), 2)
