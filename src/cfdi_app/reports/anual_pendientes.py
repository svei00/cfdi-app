"""Lo que sigue esperando una decision, dicho en palabras (para la app). Puro."""
from cfdi_app.reports import anual_otros999


def avisos(datos, entradas):
    salida = []
    for fila in datos.deducciones:
        capturado = entradas.deducciones.get(fila.clave, {})
        if (fila.pagado_tipo == "nc" and not fila.relacionado
                and not fila.cancelado and not capturado.get("deducible")
                and capturado.get("importe") in (None, "")):
            salida.append(f"Nota de crédito {fila.uuid[:8]} por "
                          f"${-fila.pagado:,.2f} sin restar: revísala en Anual "
                          "Deducciones.")
    for otro in datos.otros999:
        if (otro.propuesta == "Revisar"
                and not anual_otros999.decision_de(entradas, otro.llave)):
            salida.append(f"Otro pago 999 {otro.concepto} por "
                          f"${otro.importe:,.2f} sin acumular: decide en Anual "
                          "Capturas.")
    return salida
