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

Pendiente: Fase 2 (parámetros 2027) y Fase 3 (reporte de solo lectura sobre los
libros ya generados).
