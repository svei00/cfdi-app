"""Seguro de gastos medicos: separa la prima de lo que no es prima. Puro.

LISR 151-VI habla de "primas". Los recargos por pago fraccionado y los derechos
de poliza no lo son (lectura razonada, la misma que aplica el SAT al calcular);
el IVA de cada concepto sigue a su concepto. La ClaveProdServ no distingue
prima de recargo, asi que lo que manda es la descripcion.
"""
import re
from dataclasses import dataclass

from cfdi_app.reports.pt_recibidas import _a_mxn, _num

_NO_ES_PRIMA = re.compile(
    r"RECARGO|DERECHO|GASTOS? DE EXPEDICION|EXPEDICION DE POLIZA|"
    r"FINANCIAMIENTO|PAGO FRACCIONADO|SEGURO DE VIDA|PRIMA DE VIDA")
_ES_PRIMA = re.compile(r"PRIMA|GASTOS MEDICOS|SEGURO DE SALUD|SEGURO MEDICO")
_CLAVE_DE_SEGUROS = "84"
_IVA = "002"


@dataclass
class Desglose:
    total: float = 0.0          # suma de los conceptos con su IVA, en MXN
    excluido: float = 0.0       # recargos, derechos y vida, con su IVA
    seguro: bool = False        # True = cada concepto se reconocio
    motivo_revisar: str = ""    # por que necesita que alguien lo vea

    @property
    def deducible(self):
        return round(self.total - self.excluido, 2)

    @property
    def fraccion(self):
        """Parte de lo pagado que si es prima (sirve para pagos parciales)."""
        return self.deducible / self.total if self.total else 1.0


def _con_iva(concepto, tipo_cambio):
    base = _num(concepto.get("Importe")) - _num(concepto.get("Descuento"))
    # El lector guarda los impuestos del concepto en Impuestos -> Traslados.
    traslados = (concepto.get("Impuestos") or {}).get("Traslados") or ()
    iva = sum(_num(t.get("Importe"))
              for t in traslados
              if str(t.get("Impuesto", "")).strip() in (_IVA, "IVA"))
    return _a_mxn(base + iva, tipo_cambio)


def desglosar(cfdi, normalizar):
    """Desglose de una factura de gastos medicos."""
    conceptos = cfdi.get("ConceptosDetalle") or ()
    tipo_cambio = cfdi.get("Tipo De Cambio", 1.0)
    salida = Desglose(seguro=True)
    desconocidos = []
    for concepto in conceptos:
        importe = _con_iva(concepto, tipo_cambio)
        texto = normalizar(concepto.get("Descripcion", ""))
        clave = str(concepto.get("ClaveProdServ", "")).strip()
        salida.total = round(salida.total + importe, 2)
        if _NO_ES_PRIMA.search(texto):
            salida.excluido = round(salida.excluido + importe, 2)
        elif not (_ES_PRIMA.search(texto)
                  and (not clave or clave.startswith(_CLAVE_DE_SEGUROS))):
            desconocidos.append(texto[:40] or clave)
    if len(conceptos) < 2:
        salida.seguro = False
        salida.motivo_revisar = ("La factura trae un solo concepto: no se sabe "
                                 "si incluye recargos o derechos")
    elif desconocidos:
        salida.seguro = False
        salida.motivo_revisar = ("Hay un concepto que no se reconoce: "
                                 + "; ".join(desconocidos[:2]))
    return salida
