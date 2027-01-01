# Prompt: adapt to the new CFDI-app Excel export

Paste everything below the line into a Claude Code session opened in the consumer repo.
Do not use it until CFDI-app has shipped the change: today it is a design
(`D:\repos\CFDI-app\docs\audit-anexo20-2027.md`, section 6).

---

You are working in one of the repos that consume the Excel workbook exported by CFDI-app
(`D:\repos\CFDI-app`). The export is gaining new sheets and some existing cells will carry
corrected values. Adapt this repo so pastes and imports keep working, and so IVA bases are
read from the XML data instead of being estimated.

## Before you start

1. Identify which repo you are in and apply only its section below.
2. Open a fresh export from CFDI-app and confirm that the new sheets and headers exist as
   described. If they differ, stop and report the difference. The real export wins over this text.
3. Read this repo's own instructions (CLAUDE.md, README, notes, HANDOFF).

Rules:

- Do not remove or rename working functionality. Ask Svei first if something must go.
- Work on `main`, no branches. Do not commit or push until Svei says so.
- Never overwrite a production workbook. Work on a copy.
- Use invented data in tests and docs. No real names, RFCs, UUIDs or client amounts.
- Do not state tax rules from memory. Cite the file and line in `D:\repos\leyes-mx`, or mark
  the point as unverified.
- Tables use banded rows. Prefer INDEX/MATCH for lookups.
- Document each change in the repo's notes file: what, why, and how to fix it if it fails.

## What does NOT change

Sheet names, column positions, header texts and column counts of the existing sheets:

| Sheet | Range | Columns |
|---|---|---|
| `Invoices` | A:BR | 70 |
| `Pagos` | A:DK | 115 |
| `Nomina` | A:DP | 120 |

Keep pasting them exactly as today. `Combustible` still holds `"Si   "` with trailing spaces,
so keep trimming it. Credit notes stay positive.

## What changes in existing cells (same position, corrected values)

| Sheet | Column | Header | New behavior |
|---|---|---|---|
| `Invoices` | X | `Total IEPS` | Now includes IEPS charged by quota (`TipoFactor="Cuota"`). It used to be left out |
| `Invoices` | AB | `ISH` | Now recognizes name variants such as "ISH 3%" or "Impuesto sobre hospedaje" |
| `Invoices` | AH | `Complemento` | Lists every complement found, comma separated. `NOMINA`, `IEDU` and `IMPLOCAL` keep their spelling. Test with "contains", not "equals" |
| `Pagos` | CF, CG | `IEPS 25 Base`, `IEPS 25 Importe` | Now filled. They were always 0 |
| `Pagos` | CN, CO | `IEPS 50 Base`, `IEPS 50 Importe` | Now filled. They were always 0 |
| `Pagos` | CT:DK | `Ret ISR ...`, `Ret IVA ...` | Rates within 0.00005 of the column's rate are now accepted (0.106666 goes to `Ret IVA 10.667`). Other rates appear only in `Pagos_Impuestos` |

Totals for past months can therefore move. Any change must be explained by one of these rows.

## New sheets (added after all existing sheets)

Locate them by name, never by index. They are Excel tables and UUIDs are uppercase.

### `IVA_Bases` (table `tblIvaBases`)

One row per `Invoices` row, in the same order. Amounts are in the CFDI currency.

| Col | Header | Meaning |
|---|---|---|
| A | `UUID` | Key |
| B | `Tipo` | Same as `Invoices` |
| C | `Fecha Emision` | Same as `Invoices` |
| D | `RFC Emisor` | Issuer |
| E | `RFC Receptor` | Recipient |
| F | `Moneda` | Currency |
| G | `Tipo De Cambio` | Exchange rate to MXN |
| H | `IVA 16 Base` | Base taxed at 16% |
| I | `IVA 16 Importe` | VAT at 16% |
| J | `IVA 8 Base` | Base taxed at 8% |
| K | `IVA 8 Importe` | VAT at 8% |
| L | `IVA Cero Base` | Base taxed at 0% |
| M | `IVA Exenta Base` | Exempt base |
| N | `No Objeto Importe` | Lines with `ObjetoImp` = 01, net of discount |
| O | `Sin Desglose Importe` | Lines with another `ObjetoImp` and no tax node, net of discount |
| P | `IEPS Tasa Base` | IEPS by rate, base |
| Q | `IEPS Tasa Importe` | IEPS by rate, amount |
| R | `IEPS Cuota Base` | IEPS by quota, base |
| S | `IEPS Cuota Importe` | IEPS by quota, amount |
| T | `Ret ISR Importe` | ISR withheld |
| U | `Ret IVA Importe` | IVA withheld |
| V | `Ret IEPS Importe` | IEPS withheld |
| W | `Otros Traslados Importe` | Transferred tax that fits no column above |
| X | `Diferencia Traslados` | `Total Trasladados` minus (I + K + Q + S + W) |
| Y | `Revision` | `OK`, `Revisar` or `Sin detalle` |

Blank is not zero. CFDI 3.3 rows have blank bases and `Revision` = `Sin detalle`; for those
rows only, keep the old estimate. Do not expect the bases to add up to
`SubTotal - Descuento`: the VAT base can include IEPS.

### `Pagos_Impuestos` (table `tblPagosImpuestos`)

One row per tax of each paid document. Columns A:Q in this order: `UUID CFDI`, `Pago Num`,
`FechaPago`, `IdDocumento Relacionado`, `NumParcialidad`, `Clase` (`Traslado` or `Retencion`),
`Impuesto` (`ISR`, `IVA`, `IEPS`), `TipoFactorDR` (`Tasa`, `Cuota`, `Exento`), `TasaOCuotaDR`
(blank when exempt), `BaseDR`, `ImporteDR`, `MonedaDR`, `EquivalenciaDR`, `MonedaP`,
`TipoCambioP`, `Base MXN`, `Importe MXN`.

`Base MXN` = `BaseDR / EquivalenciaDR * TipoCambioP`, and the same for `Importe MXN`.
Do not divide by `EquivalenciaDR` again. Do not add this sheet to the tax columns of `Pagos`:
it is the same money in another layout.

### `Relacionados` (table `tblRelacionados`)

One row per related UUID. Columns A:F: `UUID`, `Tipo`, `Fecha Emision`, `Grupo`,
`Tipo Relacion`, `UUID Relacionado`. `Invoices` still shows only the first related UUID. Use
this sheet for credit notes that cover several invoices. The XML does not say how much belongs
to each invoice, so flag those notes for review; do not prorate.

### `Complementos` (table `tblComplementos`)

One row per attribute. Columns A:H: `UUID`, `Complemento`, `Nivel`, `Concepto Num`, `Nodo`,
`Nodo Num`, `Atributo`, `Valor`. Optional for every consumer.

### `Nomina_Detalle` (table `tblNominaDetalle`)

One row per payroll line. Columns A:M: `UUID`, `Fecha Pago`, `RFC Receptor`, `Clase`,
`Renglon`, `Tipo SAT`, `Clave`, `Concepto`, `Gravado`, `Exento`, `Importe`, `Dato`, `Valor`.
Sub-node rows use only `Dato` and `Valor`. Optional for every consumer.

## Section A: `registro-facturacion-xlm`

Current structure, checked in `doctos\Registro de Facturación 2026v6.xlsm`:

- `tblEmitidas`: A:BR from the app, then `Estado` (BS), `Mes` (BT), `Repetido` (BU).
- `tblRecibidas`: A:BR from the app, then `Estado` (BS), `Bancarizado` (BT), `Mes` (BU),
  `Repetido` (BV).
- `tblPagosEmit`: A:DK from the app, then own columns from DL to DQ.
- `tblPagosRec`: A:DK from the app, then own columns from DL to DR.

Never paste the new data to the right of BR or DK: it would overwrite formulas.

Do this:

1. Add one sheet per side to receive `IVA_Bases` by paste, with tables `tblIvaEmit` and
   `tblIvaRec` and the same 25 columns.
2. Add these columns at the far right of `tblEmitidas` (after BU) and `tblRecibidas` (after BV):
   `IVA 16 Base`, `IVA 8 Base`, `IVA Cero Base`, `IVA Exenta Base`, `Revision IVA`.
   Fill them by UUID with INDEX/MATCH.
3. When the UUID is missing, or its `Revision` is `Sin detalle`, fall back to the estimate used
   today and write `Estimado` in `Revision IVA`. Never turn a missing value into a silent 0.
4. Point these calculations at the new columns, keeping every existing filter (month, `Tipo`,
   `Estado`, `Bancarizado`, `UsoCFDI`, `Repetido`):
   - `Resumen!AN`, 8% base of invoices. It uses `SubTotal - Descuento`, which is wrong when an
     invoice mixes rates.
   - `Resumen!AT`, exempt invoices. It guesses from `Nivel Educativo` or the word "Alumno".
   - `Declaracion!C38`, 16% base, now estimated as VAT / 0.16.
   - `Declaracion` row 44, 0% base, typed by hand in `D44` (`C44` only repeats it). Add a 0%
     invoice column to `Resumen` and offer it as the suggested value. Keep `D44` as the input.
   - `Declaracion!C41` and `C45` read `Resumen!AN` and `AT`, so they follow without edits.
5. Leave the REP columns (`Resumen` Z, AP, AQ, AU, AV and `Declaracion!C39`) as they are. They
   already read bases from `Pagos` and divide by `EquivalenciaDR`.
6. Production is an `.xlsb`. Confirm it has the same structure before you plan its migration.

## Section B: `diot-2025-script`

This repo reads the registro, not the app's export. Do Section A first.

1. In `diot\columnas.py`, add optional columns to `columnas_de_facturas` with exact headers
   `IVA 16 Base`, `IVA 8 Base`, `IVA Cero Base`, `IVA Exenta Base`, `Revision IVA`. Keep them
   optional so older workbooks still run.
2. In `diot\facturas.py`:
   - `importes_tasa_16`: use `IVA 16 Base` when present; otherwise VAT / 0.16.
   - `importes_tasa_8`: use `IVA 8 Base` when present; otherwise the current rule.
   - `es_factura_exenta` and the exempt base: use `IVA Exenta Base` when present. Keep the
     heuristic only as fallback.
   - Zero-rate invoices: use `IVA Cero Base`. Confirm the target DIOT field against the
     official layout in this repo before filling it.
3. A blank base means "not available"; a 0 means zero. Treat them differently.
4. `columnas_de_retencion_iva` finds withholding columns by pattern (`Ret IVA ... Importe`).
   Confirm that values such as 0.106666, which used to be 0, are not counted twice with
   `TotalRetencionesIVA`.
5. List in the run log which rows used an estimate.

## Section C: `papel-trabajo_contable-fiscal`

`build.py` holds `FACTURA_COLS` (70), `PAGO_COLS` (115) and `NOMINA_COLS` (120). Do not touch
those lists. There is only one free column between them and the derived columns.

1. Add source sheets for `IVA_Bases`, one for issued and one for received CFDI, following the
   pattern of the existing source sheets. Define named ranges by header.
2. Replace estimates with real bases, keeping the same filters:
   - The 16% creditable base in the `IVA` sheet uses `SubTotal - Descuento + IEPS` for
     invoices with VAT (columns Y and AD). This overstates mixed invoices.
   - Update `FORMULAS.md` wherever it documents "base = VAT / 0.16".
   - Review `macros\diot.bas` for the same estimate.
3. `Total IEPS` and the `IEPS 25` and `IEPS 50` columns will now carry amounts. They feed
   `Rec_IEPS`, `IEPS pagado` and `Importe sin imp.`. Recalculate and explain each difference.
4. `IEPS pagado` adds only the `IEPS ... Importe` columns, so quota IEPS in payments is still
   missing. Take it from `Pagos_Impuestos` (`Impuesto` = `IEPS`, `TipoFactorDR` = `Cuota`).
5. `Nom_Deducc` reads `TotalDeducciones`, which holds only the deductions other than ISR.
   `Total Deducciones`, with a space, is the full total. Ask Svei which one is intended before
   changing it.
6. `queries\iva_powerquery.pq` looks for sheets named `EmitidasXML`, `RecibidasXML`,
   `PagosEmitidasXML` and `PagosRecibidasXML`, but the app exports `Invoices` and `Pagos`.
   Report this existing mismatch and propose a fix; do not assume the query is in use.

## Section D: `bitacora_pp_sat`

The XML import is still planned (`PLAN.md`, `docs\reglas-del-registro.md`). Add `IVA_Bases` and
`Pagos_Impuestos` to the planned sources, and take bases from them instead of VAT / 0.16.
Change only the plan unless Svei asks for the import itself.

## Not affected

`importar_xml_a_contabilidad` reads the XML files directly and does not use this workbook.

## Tests to run in every repo

Use an invented workbook with at least these cases:

| Case | Expected |
|---|---|
| Invoice with 16% base 100.00, 0% base 200.00, exempt base 300.00 | Three separate bases; VAT 16.00 |
| Invoice mixing 16% and 8% | Each base comes from its own column |
| Invoice with quota IEPS of 70.00 | `Total IEPS` = 70.00 and the VAT base is not estimated |
| CFDI 3.3 row with blank bases | Old estimate used and marked as an estimate |
| UUID absent from `IVA_Bases` | Same fallback, never a silent 0 |
| UUID in lowercase on one side | It still matches |
| Payment in MXN for a USD invoice | MXN amounts match `Base MXN` with no second conversion |
| Withholding at 0.106666 | Appears once |
| Credit note that covers three invoices | Three rows in `Relacionados`; flagged for review |

Then:

1. Paste `Invoices` and `Pagos` into a copy of the workbook. Confirm the headers match one by
   one and that the repo's own columns to the right still hold formulas.
2. Compare one already closed month before and after. Every difference must trace to a row in
   "What changes in existing cells" or to an estimate replaced by a real base.
3. Recalculate in Excel and check there are no `#REF!`, `#NAME?` or `#VALUE!` errors.

Finish with a short report: what you changed, the before and after totals of the test month with
no client data, which rows still use estimates, and what Svei must decide.
