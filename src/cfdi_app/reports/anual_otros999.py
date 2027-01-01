"""Otros pagos clave 999 de la nomina: se muestran y la persona decide. Puro.

La clave 999 mezcla cosas que si son ingreso (un incentivo) con otras que no
(vales, ajustes al neto, fondo de ahorro). Por eso nada se acumula solo: cada
concepto sale "Revisar" y solo suma cuando alguien contesta "Acumulable".
"""
from dataclasses import dataclass

ACUMULABLE, NO_ACUMULABLE = "Acumulable", "No acumulable"
_CLAVE = "999"
_AJUSTE_MAXIMO = 1.0     # un ajuste al neto de centavos no amerita revision


@dataclass
class OtroPago999:
    llave: str           # estable: RFC del patron + concepto normalizado
    patron: str
    concepto: str
    importe: float
    propuesta: str       # "Revisar" | "No"
    motivo: str


def reunir(recibos, lineas, normalizar):
    """Un renglon por patron y concepto, solo de recibos que cuentan."""
    contados = {r.uuid: r for r in recibos if r.cuenta}
    grupos = {}
    for linea in lineas:
        recibo = contados.get(linea.uuid)
        if recibo is None or linea.tipo != "O" or linea.clave != _CLAVE:
            continue
        llave = f"{recibo.rfc_patron}|{normalizar(linea.concepto)}"
        grupo = grupos.setdefault(llave, [recibo.patron, linea.concepto, 0.0])
        grupo[2] = round(grupo[2] + linea.importe, 2)
    salida = []
    for llave, (patron, concepto, importe) in sorted(grupos.items()):
        if abs(importe) < _AJUSTE_MAXIMO:
            propuesta, motivo = "No", "Ajuste al neto menor a $1"
        else:
            propuesta, motivo = "Revisar", "Decide si es ingreso acumulable"
        salida.append(OtroPago999(llave, patron, concepto, importe,
                                  propuesta, motivo))
    return salida


def decision_de(entradas, llave):
    return (entradas.otros999.get(llave) or {}).get("decision") or ""


def total_acumulable(datos, entradas):
    return round(sum(o.importe for o in datos.otros999
                     if decision_de(entradas, o.llave) == ACUMULABLE), 2)
