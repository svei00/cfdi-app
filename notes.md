# Bitácora de cambios

## 2026-12-31 — Declaración anual, Fase 1: correcciones

Estado: pruebas en verde y caso real reproducido en local, dentro de la
tolerancia de 2 pesos contra DeclaraSAT (Excel recalcula lo mismo que el motor y
sin errores de fórmula). Las cifras del cliente no se anotan aquí. Decisiones:
ROADMAP D86 a D90.

| # | Qué se hizo | Por qué | Si falla, revisar |
|---|---|---|---|
| 1 | `parsers/xml_parser_40.py` lee `SubsidioCausado` | El subsidio no viene en el Importe del OtroPago 002 | Que el XML traiga el nodo `SubsidioAlEmpleo`; si no, capturarlo en Anual Capturas |
| 2 | `reports/anual_gmm.py`: seguro médico por concepto | Se deducían recargos y derechos | Las listas `_NO_ES_PRIMA` y `_ES_PRIMA`; el IVA se lee de `Impuestos -> Traslados` del concepto |
| 3 | Notas de crédito: `anual_datos._notas_de_credito`, `pt_recibidas.notas_sin_relacion`, `exporters/pt_exporter_notas.py` | Las que no traían UUID relacionado desaparecían sin aviso | El campo `UUID Relacion` y el tipo de relación (solo 01 y 03 restan solas) |
| 4 | `reports/anual_otros999.py`: la clave 999 se decide a mano | Mezcla ingreso con vales, ajustes y fondo de ahorro | La tabla de Anual Capturas y la llave `RFC del patrón + concepto` |
| 5 | Motor y libro acreditan el subsidio, con captura que lo sustituye | Faltaba en el saldo | `an_Subsidio` en Anual Cálculo |
| 6 | `exporters/anual_exporter_pendientes.py`: bloques de seguro médico, notas, 999 y destino de cada CFDI | Ver lo que espera decisión y cuánto mueve el saldo | Los nombres `an_999Dec`, `an_nPendientes`, `tblAnDestino` |
| 7 | "Sin avisos" y "todo cuadra" solo si no queda nada por decidir | Se mostraban con pendientes abiertos | `an_nPendientes` en Anual Cálculo |
| 8 | Pruebas en `tests/test_anual_fase1.py` | Casos de la Fase 1 con datos inventados | `python -m pytest -q` |

Cuidados conocidos:

- No ordenar la tabla de Anual Deducciones en Excel: la fórmula de una nota de
  crédito apunta al renglón de su factura. Filtrar sí se puede. Si se ordenó,
  generar el libro de nuevo.
- Una nota de crédito ligada a una factura deducida en un año anterior no resta
  nada; aparece como excluida en Anual Datos y hay que revisarla a mano.

## 2026-12-31 — Declaración anual, Fase 2: parámetros por ejercicio

Estado: pruebas en verde (805); el caso real de 2025 sale igual que al cerrar la
Fase 1 y el libro no tiene errores de fórmula. Decisiones: ROADMAP D91 a D93.

| # | Qué se hizo | Por qué | Si falla, revisar |
|---|---|---|---|
| 1 | Tasa de retención de intereses por ejercicio (`anual_reglas`) | Solo existía la de 2026 | El art. de la Ley de Ingresos de ese año |
| 2 | El control de esa retención solo compara si hay saldo capturado | Sin saldo esperaba cero y marcaba "Revisar" | `an_TasaRetInt` en Anual Parámetros |
| 3 | Colegiaturas citan el art. 1.10 (antes 1.8) | El 1.8 da el estímulo; los topes están en el 1.10 | `leyes-mx/decretos/beneficios-fiscales-2013` |
| 4 | La regla de presentación depende del ejercicio | Decía que la miscelánea 2027 no existía | Al salir la RMF 2028, agregarla en `MISCELANEAS` |
| 5 | `reports/anual_subsidio.py` y su bloque en Anual Parámetros | El subsidio cambia en enero y en febrero | Al salir el decreto de un año nuevo, agregarlo en `DECRETOS` |
| 6 | Sin UMA del ejercicio se detiene y dice qué falta | Decía que faltaba la tarifa | `leyes-mx/series/uma.csv` |
| 7 | PT cita la regla del complemento de pago de 2026 y de 2027 | Cambió de número | `exporters/pt_exporter.py`, regla R7 |

Fuera de alcance (no se construyeron módulos nuevos): lo demás de la reforma
2027, en especial RESICO y personas morales. Los exentos de enero se siguen
midiendo con la UMA de febrero (simplificación que ya existía).

## 2026-12-31 — Declaración anual, Fase 3: revisión de libros ya emitidos

Reporte de solo lectura, sin cambios de código. Se compararon los libros con el
código anterior y con el corregido sobre los mismos XML. El informe tiene datos de
clientes y por eso queda fuera del repo, junto a los libros.

Pendiente: documento de cierre de las fases.

## 2026-12-31 — Revisión de los lectores contra el Anexo 20

Solo revisión y diseño, sin cambios de código. Hallazgos y diseño del Excel en
`docs/audit-anexo20-2027.md`; el aviso para las otras apps, en
`docs/prompt-apps-relacionadas-export.md` (no usarlo hasta que el cambio exista).

Pendiente de decidir: construir el diseño (hojas nuevas) y marcar las notas de
crédito que amparan varias facturas. Hoy solo se lee la primera: la anual resta
hasta lo que se deduce de esa factura y el resto se pierde sin aviso.

## 2026-12-31 — Anual: aviso de último recibo faltante y cierre

| # | Qué se hizo | Por qué | Si falla, revisar |
|---|---|---|---|
| 1 | `reports/anual_datos._avisar_final_sin_recibos` | Del 16 de enero en adelante ya no se estima y un recibo faltante al final pasaba sin aviso, con el saldo incompleto (D94) | El corte está en `preparar` (`modo`); el aviso usa el último recibo ordinario del patrón y su periodicidad. Si el patrón dejó de pagar a media año, el aviso también sale |
| 2 | `tests/test_anual_cierre_anio.py` | Cubre enero sin la última quincena, año completo y proyección | Datos de `tests/anual_sintetico.py` |

Comprobado antes de que entren los recibos de diciembre: las hojas `Invoices`,
`Pagos` y `Nomina` salen iguales con el código anterior y el actual, y regenerar
una anual conserva lo capturado (probado sobre copias). Lo escrito fuera de las
celdas de captura se pierde al regenerar: sacar copia antes.

El documento de cierre tiene datos de un cliente y queda fuera del repo, junto a
los libros.

## 2026-12-31 — Notas de crédito que amparan varias facturas

| # | Qué se hizo | Por qué | Si falla, revisar |
|---|---|---|---|
| 1 | `parsers/xml_parser_40.py` guarda todos los relacionados en un campo interno | Solo se leía el primero | `INTERNAL_ONLY_FIELDS`: si saliera del Excel, se moverían las columnas de `Nomina` |
| 2 | `reports/anual_datos._nota_de_varias_facturas`: queda "Revisar" (D95) | Restaba hasta lo de la primera factura y el resto se perdía | `pt_recibidas.facturas_relacionadas`; si ninguna factura se deduce, no aparece |
| 3 | `exporters/pt_exporter_notas.py` las marca y lista todos los UUID | El resumen mensual sí debe restarlas completas | El aviso bajo el resumen |
| 4 | `tests/test_anual_nc_varias.py` | Cubre anual, papel de trabajo y lector | Datos inventados |

Las hojas `Invoices`, `Pagos` y `Nomina` de 2026 salen iguales que antes. En
CFDI 3.3 se sigue leyendo solo el primer relacionado. PT-Emitidas no cambió:
suma las notas por mes.
