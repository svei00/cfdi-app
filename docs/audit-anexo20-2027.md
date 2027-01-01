# Auditoría de nodos contra el Anexo 20 (diciembre de 2026)

Fecha: 2026-12-31. Solo revisión y diseño: no se cambió código de la app.

Rutas cortas que se usan abajo:

- `P40` = `src/cfdi_app/parsers/xml_parser_40.py`
- `PAG` = `src/cfdi_app/parsers/pagos_parser_20.py`
- `P33` = `src/cfdi_app/parsers/xml_parser_33.py`
- `CON` = `src/cfdi_app/constants.py`
- `LMX` = `D:\repos\leyes-mx\anexo20`

Los números de línea corresponden al commit `1f43959`.

## 1. Resumen

1. **La publicación nueva del Anexo 20 no rompe la app.** Solo cambiaron
   catálogos (régimen 623, tope de cuota de IEPS y pedimentos). Los esquemas que
   usa la app siguen iguales.
2. **Lo más urgente es el IVA.** La hoja `Invoices` no trae la base por tasa. Con
   una factura que mezcla 16%, 0% y exento no hay forma de separarla desde el
   Excel, y los libros relacionados la estiman dividiendo el IVA entre 0.16. La
   app ya calcula esas bases, pero solo las manda al CSV.
3. **Hay importes que se pierden sin aviso:** el IEPS por cuota, las retenciones
   de IEPS, las tasas de IEPS 25% y 50% en pagos, y las retenciones de pagos cuya
   tasa viene escrita distinto (0.106666 en lugar de 0.106667).
4. **Solo se lee el primer CFDI relacionado.** Una nota de crédito que ampara
   tres facturas queda ligada a una.
5. **Nómina:** se leen los totales, pero no el detalle de separación, jubilación,
   acciones ni compensación de saldos. De las horas extra se lee solo el primer
   renglón de cada percepción.
6. **Diseño propuesto:** no mover ninguna columna de `Invoices`, `Pagos` ni
   `Nomina`. Lo nuevo va en hojas nuevas al final del libro. El aviso para las
   otras apps está en `docs/prompt-apps-relacionadas-export.md`.

## 2. Qué cambió en la última publicación

Comparación de `catCFDI_V_4_20261231` contra `catCFDI_V_4_20261218`, celda por
celda.

| Catálogo | Cambio | ¿Afecta a la app? |
|---|---|---|
| `c_RegimenFiscal` | El 623 "Opcional para Grupos de Sociedades" termina su vigencia el 2027-01-01 (`LMX\cfdi40\catalogos\catcfdi-v-4\c_regimenfiscal.csv:22`) | No. La app solo lo usa para poner el nombre. **No quitarlo:** hace falta para CFDI anteriores. |
| `c_TasaOCuota` | IEPS por cuota: el tope pasa de 72.1605 a 74.9531, desde el 2027-01-01 (`c_tasaocuota.csv:24`) | No hay topes escritos en el código. Pero el IEPS por cuota se pierde (hallazgo 2). |
| `c_NumPedimentoAduana` | Entran los pedimentos 2027 (de 59,082 a 63,027 renglones) | No. La app no usa pedimentos. |

Las publicaciones del 4 y del 18 de diciembre solo agregaron pedimentos y
patentes aduanales. Tampoco afectan.

**Catálogos escritos en el código, comparados por programa:**

- Forma de pago, método de pago, uso de CFDI, régimen fiscal y tipo de
  comprobante: ninguna clave falta y ninguna sobra. Solo hay diferencias de
  redacción ("Factura" por "Ingreso", "NotaCredito" por "Egreso", un acento).
- Combustibles (`CON:617`): están todas las claves 1510 vigentes. La 15101506 ya
  no existe en el catálogo actual; conviene conservarla para CFDI antiguos.
- Educación (`CON:691`): coincide con el catálogo, pero ningún módulo usa la lista.
- `P40:227-235` dice que `c_TipoRelacion` tiene 9 claves. Tiene 7 (01 a 07). Es
  solo un comentario.

## 3. Cómo se revisó

Se generó un XML inventado por cada esquema, con un valor único en cada atributo
y con repeticiones donde el esquema las permite. Se pasó por el lector real y por
el exportador real, y se buscó cada valor en el resultado. Cada atributo quedó en
uno de tres estados:

- **Excel:** llega a la hoja principal.
- **Interno:** se lee, pero no sale en `Invoices`, `Pagos` ni `Nomina`.
- **No se lee.**

La tabla completa por nodo está en la sección 5.

## 4. Hallazgos

"Comprobado" significa que se reprodujo con un XML inventado.

### 4.1 Gravedad alta

| # | Nodo o atributo | Qué dice el esquema | Qué hace la app | Impacto para el contador |
|---|---|---|---|---|
| 1 | `Concepto/Impuestos/Traslados/Traslado@Base` con IVA 16%, 8%, 0% y exento | `Base` es obligatoria en cada traslado (`LMX\cfdi40\esquemas\cfdv40.xsd:202`) | La lee como dato interno y suma las bases solo para el CSV (`src/cfdi_app/reports/csv_curation.py:157-181`). `Invoices` no tiene columnas de base. Comprobado: 16% = 100, 0% = 200, exento = 300; en `Invoices` solo se ve el IVA de 16.00 | No se pueden separar los actos a 0% y exentos desde el Excel. El registro, la DIOT y el papel de trabajo los estiman |
| 2 | `Traslado` de IEPS con `TipoFactor="Cuota"` | Factor válido; el catálogo fija el rango de 0 a 74.9531 (`c_tasaocuota.csv:24`) | `P40:109` solo acepta `Tasa`; en pagos, `PAG:83-118` tampoco la suma. Comprobado: cuota de 70.00, `Total IEPS` = 0.00 | El IEPS por cuota desaparece de `Total IEPS`. Afecta los libros que usan esa columna |
| 3 | `CfdiRelacionados` y `CfdiRelacionado` | Ambos se repiten sin límite (`cfdv40.xsd:39` y `:45`) | Toma el primer grupo y el primer UUID (`CON:394`, `P40:236`) | Una nota de crédito con varias facturas queda ligada a una sola. También la usan la declaración anual (`src/cfdi_app/reports/anual_datos.py:225`, `:254`, `:539`) y los papeles de trabajo (`pt_recibidas.py:259`, `:531`; `pt_emitidas.py:158`) |
| 4 | `RetencionDR` en pagos | `TasaOCuotaDR` es obligatoria; para IVA el catálogo permite cualquier valor de 0 a 0.16 y para ISR de 0 a 0.35 (`c_tasaocuota.csv:9`, `:25`) | Compara la tasa exacta (`PAG:136-164`). Comprobado: 0.106666, 0.053300, ISR 20%, ISR 35% e IEPS se pierden | El detalle por documento queda en 0. Los totales `TotalRetenciones...` del pago sí salen bien, así que la diferencia se puede detectar |
| 5 | `TrasladoDR` de IEPS 25% y 50% en pagos | Tasas fijas del catálogo | Las columnas `IEPS 25` e `IEPS 50` existen (CF, CG, CN, CO), pero `PAG:83-118` nunca las llena. Comprobado: siempre 0 | El papel de trabajo suma esas columnas para `IEPS pagado`; queda corto |

### 4.2 Gravedad media

| # | Nodo o atributo | Qué dice el esquema | Qué hace la app | Impacto para el contador |
|---|---|---|---|---|
| 6 | `Retencion` de IEPS (003) por concepto | Impuesto válido | `P40:142-148` solo suma ISR e IVA | Solo se ve dentro de `Total Retenidos` |
| 7 | IEPS 25% y 50% en facturas | Tasas fijas del catálogo | Entran a `Total IEPS`, sin columna propia (`P40:111-130`) | El total es correcto, pero las columnas por tasa no suman el total |
| 8 | `implocal:TrasladosLocales@ImpLocTrasladado` | Texto libre (`LMX\complementos\esquemas\implocal.xsd:47`) | `P40:161` exige que diga exactamente `ISH`. Comprobado: "Impuesto Sobre Hospedaje", "ISH 3%" e "ish" dan ISH = 0 | La columna `ISH` queda en 0, aunque `Total LocalTrasladado` es correcto |
| 9 | `implocal`: nombre y tasa de cada impuesto local | Obligatorios | Solo guarda la suma | No se sabe qué impuesto local se trasladó o retuvo |
| 10 | `HidroYPetro` (permiso, clave, subproducto) | Complemento por concepto | No se lee | La regla 2.7.1.47 de la RMF 2027 obliga a incluirlo a quien enajena gasolina y diésel (`D:\repos\leyes-mx\anual\2027\RMF.md:3983-3989`). La app no avisa si falta. El efecto en la deducción de quien compra no está verificado |
| 11 | `ConsumoDeCombustibles` 1.1 | Complemento con detalle por carga | No se lee, y `Combustible` dice "No" | Es un CFDI de egresos del emisor del monedero a la estación (regla 3.3.1.10, fracción IV, `RMF.md:10818`). Solo importa si el cliente es estación de servicio |
| 12 | Columna `Complemento` | No aplica | Solo reconoce nómina, IEDU e implocal (`P40:660-671`). No reconoce ni el estado de cuenta de combustible, que sí se lee (`P40:312`) | No se puede filtrar qué CFDI traen donatarias, aerolíneas, vales, leyendas, carta porte, etcétera |
| 13 | `SeparacionIndemnizacion` y `JubilacionPensionRetiro` | Nodos opcionales con atributos obligatorios (`LMX\nomina\esquemas\nomina12.xsd:388`, `:356`) | Solo sale el total; no se leen años de servicio, último sueldo ni ingreso acumulable y no acumulable | Falta la información para revisar un finiquito o una pensión |
| 14 | `HorasExtra` y `SubContratacion` | Se repiten sin límite (`nomina12.xsd:273`, `:67`) | Solo se lee el primero (`P40:379`) | Si hay horas dobles y triples en la misma percepción, se pierde el segundo renglón. El importe de la percepción sí es correcto |
| 15 | `CompensacionSaldosAFavor` | Saldo a favor, año y remanente (`nomina12.xsd:539`) | No se lee | No se ve la compensación que aplicó el patrón |
| 16 | Dos columnas de nómina con nombre casi igual | `TotalOtrasDeducciones` y `TotalDeducciones` son atributos distintos | `TotalDeducciones` (sin espacio) trae **otras** deducciones, sin ISR (`P40:623-632`). `Total Deducciones` (con espacio) trae el total. Comprobado: 50.00 contra 150.00 | El papel de trabajo lee la primera (`build.py:2467`). Hay que confirmar si eso es lo que se quería |
| 17 | `DoctoRelacionado`: `TipoCambioDR` y `MetodoDePagoDR` | No existen en Pagos 2.0 | Las columnas BD y BF siempre salen vacías | No son error de lectura. No usarlas |
| 18 | `ImpuestosP` y `CfdiRelacionados` del recibo de pago | `ImpuestosP` es opcional (`LMX\pagos\esquemas\Pagos20.xsd:295`) | No se leen | No se puede cuadrar el resumen del pago con el detalle, ni ver qué recibo sustituye a otro |
| 19 | CFDI 3.3 con Pagos 1.0 | Complemento de la versión anterior | Sale como factura tipo "Pago" y no se lee el complemento | Solo afecta a ejercicios anteriores |
| 20 | CFDI 3.3: detalle por concepto | No aplica | `P33` no guarda el detalle; las bases de IVA del CSV salen en 0 | Un 0 parece "sin base" cuando en realidad es "no leído" |

### 4.3 Gravedad baja

| # | Nodo o atributo | Qué hace la app |
|---|---|---|
| 21 | `CuentaPredial` (se repite, `cfdv40.xsd:369`) | Guarda solo la primera, como dato interno (`P40:265`) |
| 22 | `ACuentaTerceros`, `InformacionAduanera`, `Parte` | No se leen |
| 23 | `Emisor@FacAtrAdquirente`, `Comprobante@Confirmacion` | No se leen |
| 24 | `Exportacion` | Se lee, pero solo sale en la hoja `Nomina` |
| 25 | `ObjetoImp` por concepto | Dato interno. El catálogo ya tiene las claves 01 a 08 |
| 26 | `iedu` con dos alumnos | Las columnas traen al primero; el detalle interno trae a todos |
| 27 | Nómina: `Banco`, `CuentaBancaria`, `AccionesOTitulos` | No se leen |
| 28 | Timbre: `Leyenda`, `SelloCFD` | No se leen |
| 29 | `Combustible` | Vale `"Si   "`, con espacios al final (`P40:684`). Los libros ya lo recortan; no cambiarlo sin avisar |
| 30 | Comercio exterior | Declara la versión 1.1 (`CON:31`, `:42`) y no la usa. La vigente es la 2.0 |
| 31 | `NumCtaPago`, direcciones y localidades | No existen en CFDI 4.0. Se conservan vacías para no mover columnas |

## 5. Cobertura por nodo

| Esquema | Excel | Interno | No se lee |
|---|---|---|---|
| **CFDI 4.0: comprobante** | Serie y Folio (en `Factura`), Fecha, FormaPago, CondicionesDePago, SubTotal, Descuento, Moneda, TipoCambio, Total, TipoDeComprobante, MetodoPago, LugarExpedicion, Version | Sello, NoCertificado, Certificado, Exportacion | Confirmacion |
| **InformacionGlobal** | Periodicidad, Meses, Año | | |
| **CfdiRelacionados** | Primer TipoRelacion y primer UUID | | Los demás |
| **Emisor y Receptor** | Todos menos uno | | FacAtrAdquirente |
| **Concepto** | Descripcion | ClaveProdServ, NoIdentificacion, Cantidad, ClaveUnidad, Unidad, ValorUnitario, Importe, Descuento, ObjetoImp, impuestos, primera CuentaPredial | ACuentaTerceros, InformacionAduanera, Parte, otras CuentaPredial |
| **Impuestos globales** | Los dos totales | | Detalle de traslados y retenciones |
| **Timbre 1.1** | UUID, FechaTimbrado | RfcProvCertif, SelloSAT, NoCertificadoSAT | SelloCFD, Leyenda |
| **Nómina 1.2: encabezado, emisor y receptor** | Todos menos dos; de SubContratacion, el primero | | Banco, CuentaBancaria, otras SubContratacion |
| **Nómina: percepciones** | TotalSueldos, TotalSeparacion…, TotalJubilacion…; gravado y exento se suman del detalle | Percepciones y primera HorasExtra | Otras HorasExtra, AccionesOTitulos, JubilacionPensionRetiro, SeparacionIndemnizacion |
| **Nómina: deducciones, otros pagos, incapacidades** | Totales | Renglones y SubsidioCausado | CompensacionSaldosAFavor |
| **Pagos 2.0: totales, pago, documento** | Todos | | |
| **Pagos: impuestos del documento** | Solo las tasas con columna | | Cuota, IEPS 25% y 50%, otras retenciones |
| **Pagos: ImpuestosP** | | | Todo |
| **implocal** | Sumas; `ISH` solo si el nombre es exacto | | Nombre, tasa y totales del nodo |
| **iedu** | Primer alumno, todos los atributos | Todos los alumnos | |
| **Estado de cuenta de combustible 1.2** | | Todos los atributos | |
| **Consumo de combustibles 1.1, leyendas, donatarias 1.1, aerolíneas, vales de despensa, HidroYPetro** | | | Todo |

Los impuestos locales se leen bien en importe: sus sumas salen en
`Total LocalTrasladado` y `Total LocalRetenido`.

**Hoja `Nomina`:** con un CFDI timbrado salen 120 columnas, en el mismo orden que
espera el papel de trabajo. Ese orden no está fijado en el código
(`src/cfdi_app/exporters/excel_exporter.py`, bloque "Hoja de Nomina"): depende de
cómo se llena el registro. Cualquier campo nuevo en el lector movería las
columnas sin que nadie lo note. Conviene fijar la lista antes de tocar nómina.

## 6. Diseño del Excel

### 6.1 Por qué no se agregan columnas a las hojas actuales

- `Invoices` termina en BR. En el registro de facturación, BS ya es `Estado`
  (columna propia, con fórmula).
- `Pagos` termina en DK. En el registro, DL ya es `Estado` en emitidos y
  `BancarizadoP` en recibidos.
- El papel de trabajo deja una sola columna libre antes de sus columnas propias.

Agregar al final, o en medio, pisaría fórmulas al pegar. Por eso `Invoices`
(A:BR), `Pagos` (A:DK) y `Nomina` conservan columnas, orden y encabezados.

### 6.2 Correcciones sin mover columnas

Cambian valores, no posiciones:

| Hoja y columna | Cambio |
|---|---|
| `Invoices` X `Total IEPS` | Incluye el IEPS por cuota |
| `Invoices` AB `ISH` | Reconoce "ISH 3%", "Impuesto sobre hospedaje", mayúsculas y minúsculas |
| `Invoices` AH `Complemento` | Lista todos los complementos, conservando los nombres actuales `NOMINA`, `IEDU`, `IMPLOCAL` |
| `Pagos` CF, CG, CN, CO | Se llenan IEPS 25% y 50% |
| `Pagos` CT a DK | La tasa de retención se acepta con una diferencia de hasta 0.00005 (0.106666 entra en 10.667). Las demás tasas van solo a `Pagos_Impuestos` |

### 6.3 Hojas nuevas

Van al final del libro, después de las hojas actuales y de las opcionales. Son
tablas con renglones alternados y filtro. El UUID va en mayúsculas.

**`IVA_Bases`** (tabla `tblIvaBases`): un renglón por cada renglón de `Invoices`,
en el mismo orden. Importes en la moneda del CFDI.

| Col. | Encabezado | Contenido |
|---|---|---|
| A | UUID | Llave |
| B | Tipo | Igual que en `Invoices` |
| C | Fecha Emision | Igual que en `Invoices` |
| D | RFC Emisor | |
| E | RFC Receptor | |
| F | Moneda | |
| G | Tipo De Cambio | |
| H | IVA 16 Base | Suma de `Base`, tasa 0.16 |
| I | IVA 16 Importe | |
| J | IVA 8 Base | |
| K | IVA 8 Importe | |
| L | IVA Cero Base | |
| M | IVA Exenta Base | `TipoFactor` = Exento |
| N | No Objeto Importe | Importe menos descuento, `ObjetoImp` = 01 |
| O | Sin Desglose Importe | Igual, para otras claves de `ObjetoImp` sin nodo de impuestos |
| P | IEPS Tasa Base | |
| Q | IEPS Tasa Importe | |
| R | IEPS Cuota Base | |
| S | IEPS Cuota Importe | |
| T | Ret ISR Importe | |
| U | Ret IVA Importe | |
| V | Ret IEPS Importe | |
| W | Otros Traslados Importe | Cualquier impuesto o tasa que no entró arriba |
| X | Diferencia Traslados | `Total Trasladados` menos la suma de I, K, Q, S y W |
| Y | Revision | `OK`, `Revisar` (diferencia mayor a 1.00 o W distinto de 0) o `Sin detalle` |

Los encabezados H, J, L y M son los mismos que ya usa el CSV. En CFDI 3.3 las
bases quedan **vacías**, no en 0, y `Revision` dice `Sin detalle`. Las notas de
crédito van en positivo, igual que hoy.

**`Pagos_Impuestos`** (tabla `tblPagosImpuestos`): un renglón por impuesto de cada
documento pagado.

| Col. | Encabezado | Contenido |
|---|---|---|
| A | UUID CFDI | |
| B | Pago Num | Número del nodo Pago dentro del recibo |
| C | FechaPago | |
| D | IdDocumento Relacionado | |
| E | NumParcialidad | |
| F | Clase | `Traslado` o `Retencion` |
| G | Impuesto | `ISR`, `IVA` o `IEPS` |
| H | TipoFactorDR | `Tasa`, `Cuota` o `Exento` |
| I | TasaOCuotaDR | Vacía si es exento |
| J | BaseDR | Moneda del documento |
| K | ImporteDR | Moneda del documento |
| L | MonedaDR | |
| M | EquivalenciaDR | 1 si no viene |
| N | MonedaP | |
| O | TipoCambioP | 1 si es MXN |
| P | Base MXN | `BaseDR / EquivalenciaDR * TipoCambioP` |
| Q | Importe MXN | `ImporteDR / EquivalenciaDR * TipoCambioP` |

La división entre `EquivalenciaDR` sale del documento del SAT
(`LMX\pagos\documentos\complemento-de-pagos20-revb.md:2323-2332`), y el
significado de `TipoCambioP`, del esquema (`Pagos20.xsd:394-396`).

**`Relacionados`** (tabla `tblRelacionados`): un renglón por UUID relacionado.
Columnas: `UUID`, `Tipo`, `Fecha Emision`, `Grupo`, `Tipo Relacion`,
`UUID Relacionado`. Incluye facturas, notas, nóminas y recibos de pago.

**`Complementos`** (tabla `tblComplementos`): un renglón por atributo. Así no hace
falta una hoja por esquema. Columnas: `UUID`, `Complemento`, `Nivel`
(`Comprobante` o `Concepto`), `Concepto Num`, `Nodo`, `Nodo Num`, `Atributo`,
`Valor`. Cubre implocal, iedu, HidroYPetro, estado de cuenta y consumo de
combustibles, leyendas, donatarias, aerolíneas y vales. También los nodos del
concepto que hoy se pierden: cuenta predial, terceros, aduana y partes.

**`Nomina_Detalle`** (tabla `tblNominaDetalle`): un renglón por percepción,
deducción, otro pago o incapacidad. Columnas: `UUID`, `Fecha Pago`,
`RFC Receptor`, `Clase`, `Renglon`, `Tipo SAT`, `Clave`, `Concepto`, `Gravado`,
`Exento`, `Importe`, `Dato`, `Valor`. Los subnodos (separación, jubilación, cada
hora extra, subcontratación, subsidio y compensación) van en renglones propios:
en `Clase` el nombre del nodo, en `Dato` el atributo y en `Valor` su contenido;
`Gravado`, `Exento` e `Importe` quedan vacíos para no sumar dos veces.

### 6.4 Orden sugerido

1. Fijar la lista de columnas de `Nomina` y agregar una prueba que compare los
   encabezados de las tres hojas contra una lista guardada.
2. `IVA_Bases`, con las correcciones de IEPS por cuota e ISH.
3. `Pagos_Impuestos`, con las correcciones de IEPS 25% y 50% y de retenciones.
4. `Relacionados`, y que la declaración anual y los papeles de trabajo lean la
   lista completa.
5. `Complementos` y `Nomina_Detalle`.

Hecho el 2026-12-31 (D95): la anual y PT-Recibidas ya leen todos los
relacionados y marcan las notas de varias facturas. La hoja `Relacionados` sigue
sin construirse.

Decisiones para Svei:

- Si las hojas nuevas van en la edición Lite o solo en Pro. Recomendación:
  `IVA_Bases` en ambas, porque completa un dato que hoy falta.
- Cómo repartir una nota de crédito que ampara varias facturas. El XML no dice
  cuánto corresponde a cada una; recomiendo marcarla para revisión y no prorratear.

## 7. Qué apps leen el Excel

| App | Qué usa | Cómo |
|---|---|---|
| `registro-facturacion-xlm` | `Invoices` A:BR y `Pagos` A:DK | Copiar y pegar por posición. Calcula el IVA en `Resumen` y `Declaracion` |
| `papel-trabajo_contable-fiscal` | `Invoices` (70), `Pagos` (115) y `Nomina` (120) | Pega por posición y lee por encabezado |
| `diot-2025-script` | El registro, no el Excel de la app | Por encabezado (`diot\columnas.py`) |
| `bitacora_pp_sat` | `Invoices` y `Pagos` | Planeado; aún no lo lee |
| `importar_xml_a_contabilidad` | No lee el Excel; lee los XML | No le afecta |

`papel-trabajo_contable-fiscal\queries\iva_powerquery.pq` busca hojas llamadas
`EmitidasXML`, `RecibidasXML`, etcétera. La app exporta `Invoices`, `Pagos` y
`Nomina`. Esa diferencia ya existía.

## 8. Qué se agregó a leyes-mx

Con su propia herramienta (`python -m leyes_mx anexo20`), sin editar a mano los
archivos generados. Sus 315 pruebas pasan. **Nada tiene commit.**

- `anexo20\pagos\`: esquema, transformación y catálogos de Pagos 2.0, documento
  del complemento, guía de llenado, preguntas frecuentes y matriz de errores
  (8 archivos).
- `anexo20\complementos\esquemas\`: iedu, implocal, ecc12,
  consumodeCombustibles11, leyendasFisc, donat11, aerolineas, valesdedespensa e
  hidrocarburospetroliferos (9 archivos).
- Código y configuración: `herramientas\leyes_mx\fuente_sat_anexo20.py`,
  `herramientas\leyes_mx\anexo20.py`, `catalogo.yaml` y dos pruebas nuevas en
  `herramientas\tests\test_anexo20.py`.

**Cuidado:** la tarea programada corre el 1 de enero de 2027 a las 08:00 y hace
commit local de los datos, pero no del código ni de `catalogo.yaml`. Conviene
confirmar ambos juntos.

Además, `docs\pagos20.xsd` y `docs\iedu.xsd` de esta app no son XML válido: se
copiaron desde el navegador. Los del SAT están en leyes-mx.

## 9. Qué no se pudo verificar

- Si la falta de `HidroYPetro` afecta la deducción o el acreditamiento de quien
  compra. No encontré la página del SAT con su estándar ni sus catálogos.
- Si un CFDI puede traer dos nodos `Nomina`. Con un XML inventado, los datos salen
  del primero y las percepciones se suman de los dos.
- Con qué frecuencia aparecen estos casos en los clientes. No se abrió ningún XML
  real.
- El registro en producción (`.xlsb`). Solo se revisó la estructura de
  `Registro de Facturación 2026v6.xlsm`.
- Carta Porte 3.1, Comercio Exterior 2.0, notarios, detallista, INE y venta de
  vehículos no se revisaron nodo por nodo. La app no lee ninguno.
- La suite de pruebas de la app no se corrió: otro agente estaba trabajando en el
  código.
- Los atributos con valores fijos (impuesto, factor y tasa) no se pueden rastrear
  con valores únicos; se comprobaron con los casos de la sección 4.

**Inferencias, no hechos comprobados:** los impactos descritos en los libros
relacionados salen de leer sus fórmulas y su código. No se recalculó ningún libro.
