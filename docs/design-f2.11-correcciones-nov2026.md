# F2.11 — PT and SAT-status fixes from the November 2026 real case (builder spec)

Source: owner prompt `prompt-mejora-cfdi-app-nov2026.md` + `HANDOFF_ESTATUS_SAT_CSV.md`,
verified against code and real data by Opus on 2026-12-09. Decisions D59–D65 below
were confirmed by the owner (Svei) in that session. Builder: Sonnet, one phase per
commit. Read `README.md`, ROADMAP §17 (F2.8 design, D30–D35) and
`HANDOFF_ESTATUS_SAT_CSV.md` before starting.

## Ground rules (all phases)
- One phase = one commit. Commit message: plain text, no quotes or apostrophes, max 10 words. No push.
- pytest must stay green and must NEVER touch the network (use the injectable `transport` of `sat_status`, monkeypatch the worker in UI tests).
- Parsers (`src/cfdi_app/parsers/*`) are untouchable. All new logic lives in `reports/` (pure) and `exporters/` / `ui/`.
- Do NOT add, remove or reorder columns of the `Invoices`, `Nomina` or `Pagos` Excel sheets (`INVOICE_COLUMN_ORDER`, `PAGOS_COLUMN_ORDER`): the owner pastes Invoices A:BR into an xlsm table whose own columns start at BS. New columns go only into PT sheets or CSV lists, and always at the END of their list.
- No legal citation is written from memory (ROADMAP §13.1/D32). Legal texts: `D:\repos\papel-trabajo_contable-fiscal\sources\fundamentos-legales\` (LIVA.md, LISR.md, CFF.md, RMF_2026-DOF-28122025.md, Reg_*). If a cite cannot be found textually there, write it as `"<cite> (proporcionado por el dueño, PENDIENTE DE VERIFICAR)"`.
- UI rule (anti-Bug-1): no modal dialog from thread callbacks; dialogs only as a direct result of a user click.
- User-facing strings (status labels, headers, log lines) stay in Spanish.

## Regression data (real, read-only)
- XML: `C:\AdminXML\BovedaCFDI\EEA251205CR8\{Emitidas,Recibidas}\2026\11`
- Current reports: `C:\AdminXML\Reports\EEA251205CR8_{Emitidas,Recibidas}_2026_11.xlsx`
- Build pytest fixtures as plain dicts copied from what the parsers produce for these XML (do not read `C:\AdminXML` from tests). A throwaway script that loads the real folders with `core.process_path` and prints the PT numbers is welcome for manual checking (keep it out of the repo).

What the current code produces for November (verified 2026-12-09):
- Emitidas: 2 invoices to AVC1012201U1 — `313A3B1A` PUE 136,827.80 (CANCELLED at SAT, Estado SAT empty because nobody verified) and `54325C35` PPD 136,827.80; 1 REP `F12FF2F4` paying 54325C35, ImpPagado 100,000.00, IVA 16 Importe 13,793.10, saldo 36,827.80, FechaPago 18/11/2026; 10 nómina CFDI. `determinar_rfc_sujeto` picks AVC1012201U1 → wrong.
- Recibidas: 13 invoices + 2 REP; resumen IVA neto 187.20, IVA acreditable estimado 580.42.

## Decisions (owner-confirmed 2026-12-09)
| ID | Decision |
|----|----------|
| D59 | Cancelled CFDI (`Estado SAT == "Cancelado"`, invoices, NC and REP) never add to PT totals; they stay visible in the Detalle as `Cancelado, excluido` (red). Empty status → banner `Estatus SAT sin verificar` at the top of the PT sheets. |
| D60 | The PT subject (RFC) and direction come from the vault folder `BovedaCFDI\<RFC>\<Emitidas|Recibidas>\...` of the loaded batch; for loose XML outside the vault, from `core.determine_file_naming_components` (the same function that names the file, so file name and PT never disagree); `Mixed` → no PT, log line. Explicit parameters override both. Never by majority. |
| D61 | Emitidas get their own `PT-Emitidas` (cash-basis income: PUE vigentes + REP issued, IVA trasladado cobrado, saldo insoluto). PT-Recibidas only for Recibidas. |
| D62 | IVA in the PT = IVA 16% + IVA 8% everywhere (invoices, NC, REP). REP paying an invoice not in the batch still counts in its FechaPago month with the REP own IVA. Zero-total CFDI get status `Sin importe` and add nothing. |
| D63 | Reexpedición (TipoRelacion 04) whose original UUID is NOT in the batch = `Reexpedición de pago anterior`: shown in the PT Detalle, excluded from ALL month sums including IVA (owner: the originals were already credited in their month). The marker column lives ONLY in the PT Detalle; Invoices already shows `UUID Relacion` / `Tipo Relacion` and is not touched. |
| D64 | Base ISN by month of nómina `Fecha Pago`, dedup by UUID, cancelled excluded, written as preamble lines of the Nómina CSV. |
| D65 | SAT status is verified automatically in the background right after a batch loads (setting `verificar_sat_al_cargar`, default True, checkable item in the Archivo menu since there is no Settings screen yet). The button moves to 2nd place (right after Procesar) and stays for re-checking later. Save/export waits while a verification runs. |

Expected November values after ALL phases:
- PT-Emitidas 2026-11: ingreso cobrado sin IVA 86,206.90; IVA trasladado cobrado 13,793.10; total cobrado 100,000.00; saldo insoluto por cobrar 36,827.80; 313A3B1A shown as `Cancelado, excluido` (when its Estado SAT is Cancelado).
- PT-Recibidas 2026-11: IVA neto PUE 1,288.00 (8%: 772.80 + 515.20); IVA acreditable estimado 1,734.87 = 1,288.00 + Telmex REP 53.65 + CFE REP 393.22. The three Banamex 452.40 reexpediciones (286223E7, 61B17105, CCA9B3C0) excluded; the three Banamex 0.00 (36F93CC8, 4763A9B1, A0AFCF28) = `Sin importe`.
- Intermediate (after Fase 4, before Fase 5): IVA neto PUE 1,475.20; IVA acreditable estimado 1,922.07.

---

## Fase 1 — Circular reference in the TOTAL row
Bug (confirmed): `exporters/pt_exporter.py:_escribir_resumen` (~line 212) sets `total_row = ws.max_row + 1`, writes "TOTAL" in column 1, then builds `=SUM({letra}2:{letra}{ws.max_row})` — `ws.max_row` is now the TOTAL row itself → circular reference.
Fix: `ultima = ws.max_row` BEFORE writing the TOTAL row; use `{letra}2:{letra}{ultima}`. Grep every exporter (`pt_exporter.py`, `desglose_exporter.py`, `excel_exporter.py`) for the same `ws.max_row`-after-write pattern and fix any other occurrence.
Test: build a workbook with the PT, open with openpyxl, assert no formula in the TOTAL row references its own row (parse the range end row).
Also in this commit: add this doc and a pointer line in ROADMAP (next to the D49–D58 note): `D59–D65 (F2.11, correcciones de noviembre 2026) están definidas en docs/design-f2.11-correcciones-nov2026.md`.

## Fase 2 — Cancelled CFDI out of the totals (D59)
In `reports/pt_recibidas.py`:
- New status `ESTATUS_CANCELADO = "Cancelado, excluido"`, level red. It has top priority in `_estatus` (before XAXX). Pass the record's `Estado SAT` into the classifier.
- Cancelled invoices still produce a Detalle row (so they are visible) but `construir_resumen_mensual` skips them entirely. Cancelled NC are skipped from netting. Cancelled REP (`Estado SAT` of the pago record) are dropped in `indexar_pagos_por_uuid` (a cancelled payment is not a payment).
- Helper `estatus_sin_verificar(records) -> int`: count of subject records (invoices, NC, REP) whose `Estado SAT` is empty or `Error`.
In `exporters/pt_exporter.py`: when that count > 0, the PT sheets show an amber banner at the top: `Estatus SAT sin verificar (N CFDI): los cancelados no se pueden excluir. Pulsa Verificar estatus SAT y vuelve a guardar.` Implementation choice: row 1 is ALWAYS a status line (amber banner when unverified, plain `Estatus SAT verificado` otherwise), header moves to row 2, data from row 3, `freeze_panes="A3"`. Every formula range must be computed from variables (first data row), no hardcoded `2`. Update existing tests for the shift.
Tests: cancelled PUE invoice (mimic 313A3B1A, 136,827.80) appears in Detalle with `Cancelado, excluido` and adds 0 to every resumen column; cancelled REP does not count as paid; banner present with empty status, absent text when all verified.

## Fase 3 — Subject from the vault and PT-Emitidas (D60, D61)
Subject/direction:
- `ProcessResult` gets `source_folders` (list) filled by `core.process_path`/`process_paths`.
- New pure function `core.resolver_sujeto_pt(result, vault_root, rfc=None, tipo=None) -> (rfc, tipo) | (None, None)` implementing D60 (reuse the relpath parsing of `vault.describe_load`; factor a shared helper instead of duplicating it).
- `core.export_report(result, output_path, rfc_sujeto=None, tipo_lote=None)` resolves and passes both to `export_to_excel(..., incluir_pt, rfc_sujeto, tipo_lote)`. `export_to_excel` calls `escribir_hojas_pt_recibidas` only for Recibidas and `escribir_hojas_pt_emitidas` only for Emitidas. The PT writer functions receive `rfc_sujeto` instead of inferring it. Keep `determinar_rfc_sujeto` only as a fallback for direct callers without a subject (tests), not in the export path.
PT-Emitidas (new pure module `reports/pt_emitidas.py`, writer in `pt_exporter.py` or a sibling `pt_emitidas_exporter.py`, same style as Recibidas):
- Scope: invoices (`CFDI_Type == "Invoice"`) where `RFC Emisor == sujeto`; REP where `RFC Emisor CFDI == sujeto`. Nómina is NOT income: ignored. Cancelled excluded (D59 rule, same banner).
- Anchors (D31): PUE vigente → cobrado in month of emission (presumed paid). PPD → cobrado in the FechaPago month of each REP (`ImpPagado`), normalized to MXN with `factor_a_mxn_pago`. A REP whose invoice is not in the batch still counts as cobrado in its month (same idea as D62). NC emitidas tipo E with TipoRelacion 01/03 → subtract in their month.
- Base vs IVA of a REP: base = sum of the DR bases (`IVA 16 Base` + `IVA 8 Base` + `IVA Cero Base` + `IVA Excento Base`) when present, else `ImpPagado - IVA`; IVA = `IVA 16 Importe` + `IVA 8 Importe`. For PUE: SubTotal - Descuento and IVA 16% + IVA 8% of the invoice.
- Resumen columns (one row per month + live TOTAL row with the Fase 1 fix): Mes, PUE cobrado, PPD facturado, PPD cobrado (REP), NC emitidas, Ingreso cobrado sin IVA, IVA trasladado cobrado, Total cobrado, Saldo insoluto por cobrar.
- Saldo insoluto = for each PPD invoice in the batch, Total − sum of its REP ImpPagado (floor 0); reported in the month of emission of the invoice.
- Detalle: one row per invoice (UUID, Fecha, RFC/Nombre receptor, Método, Total, Cobrado, Saldo, Estatus: `Cobrado` / `Cobro parcial` / `Por cobrar` / `Cancelado, excluido`, Conciliado banco with ✓ dropdown + SUMIF block, same as Recibidas) plus one row per orphan REP (`REP de factura fuera del lote`).
- Fundamentos: reuse the existing verified rows (R4 LIVA 1o.-B, R5, R6, R7) and the disclaimer; do not invent new cites.
- Out of scope (note it in the module docstring): global invoices anchored by InformacionGlobal, per-client sheet.
Tests: November Emitidas fixture → sujeto EEA251205CR8 via folder path; PT-Emitidas 2026-11 = 86,206.90 / 13,793.10 / 100,000.00 / 36,827.80 with 313A3B1A cancelled; no PT-Recibidas sheet in an Emitidas book and vice versa; loose-XML fallback agrees with `build_default_filename`; Mixed → no PT.

## Fase 4 — IVA 8%, REP of other months, retentions, zero CFDI (D62)
In `reports/pt_recibidas.py`:
1. `clasificar_recibida` and the NC loop: IVA = `IVA 16%` + `IVA 8%`. `indexar_pagos_por_uuid`: IVA = `IVA 16 Importe` + `IVA 8 Importe`. Case: Josefina Bejarano BEFJ700614K79, IVA 8% 772.80 and 515.20.
2. Orphan REP: REP received by the subject whose `IdDocumento Relacionado` is not an invoice of the batch → Detalle row `REP de factura fuera del lote` (forma = FormaDePagoP, status via the same `_estatus` rules using ImpPagado as the amount), and in the resumen of its FechaPago month: `ppd_pagado += ImpPagado`, `iva_acreditable_estimado += IVA` when deductible. Add resumen key `rep_factura_otro_mes` (amount) as a new column at the END. Case: Telmex REP 3E811083 pays October invoice 1237912E, ImpPagado 388.99, IVA 53.65, forma 01 (≤ $2,000, deductible).
3. Retentions: resumen columns `Retenido IVA` and `Retenido ISR` at the END (PUE: invoice `Retenido IVA`/`Retenido ISR` in month of emission; REP: sum of the `Ret IVA * Importe` / `Ret ISR * Importe` DR columns in FechaPago month). Detalle columns at the END: `Retenido IVA`, `Retenido ISR`, `Alerta retención IVA`.
   Alert rule (owner-provided): subject is a persona moral (RFC length 12), emisor is a persona física (RFC length 13), `Retenido IVA == 0`, and any concepto ClaveProdServ matches `CLAVES_RETENCION_IVA` → alert text `Falta retención de IVA (esperada X.XX)` where expected = IVA base × 2/3 of the rate (16% → 10.6667%, 8% → 5.3333%). `CLAVES_RETENCION_IVA` starts with the prefix `7214170` (rental of equipment without operator, owner-confirmed). The other categories (servicios profesionales, autotransporte, comisiones) get NO codes from memory: leave a commented placeholder list and a `PENDIENTE: el dueño debe dar las ClaveProdServ` note. 72102900 (service with operator, régimen 612) must not trigger. Fundamento row in the Fundamentos sheet: LIVA art. 1o.-A fr. II (verify the text in LIVA.md and cite it) and RMF 2026 regla 11.9.3 fr. IV for the 5.3333% with IVA 8% (verify in the RMF file; if not found, mark PENDIENTE DE VERIFICAR). Expected for Josefina: alerts on EB2AE771 (base 9,660.00) and 6B0A53C5 (base 6,440.00).
4. `ESTATUS_SIN_IMPORTE = "Sin importe"` (amber): `abs(total_mxn) < 0.005` → this status, priority right after Cancelado; adds nothing to any sum. Case: Banamex 36F93CC8, 4763A9B1, A0AFCF28 (SubTotal 0.01, Descuento 0.01, Total 0).
5. Test with the November Recibidas fixture: IVA neto PUE 1,475.20 (1,288.00 + 187.20), IVA acreditable estimado 1,922.07 (1,475.20 + 53.65 + 393.22). Today: 187.20 and 580.42.
Apply items 1, 2 and the zero-total rule to PT-Emitidas too where they make sense (IVA 8%, orphan REP already covered in Fase 3).

## Fase 5 — Visible reexpediciones (D63)
- Pure helper (shared by both PT modules): a CFDI with `Tipo Relacion` code `04` is a reexpedición. If its `UUID Relacion` is in the batch → the substitute counts normally (the original should be Cancelled and Fase 2 drops it); Detalle shows the original UUID. If NOT in the batch → status `Reexpedición de pago anterior` (amber), excluded from ALL resumen sums (PUE, subtotal/total neto, IVA neto, IVA acreditable).
- PT Detalle columns at the END: `Tipo relación`, `UUID original`, `Reexpedición` (Sí/No). Invoices sheet unchanged.
- Known limit (document in code): the parser captures only the first `CfdiRelacionado`.
- Update Fase 4 expectations: November IVA neto PUE 1,288.00, IVA acreditable estimado 1,734.87; PUE bancarizado no longer includes the three 452.40 Banamex (286223E7, 61B17105, CCA9B3C0).

## Fase 6 — SAT status in the CSV + Base ISN (handoff, D64)
Implement `HANDOFF_ESTATUS_SAT_CSV.md` sections 2–4 as written (EstatusSAT and FechaConsultaSAT at the END of the three CSV lists, mapping Vigente/Cancelado/No encontrado/Desconocido, not hoisted to the preamble, `# Cancelados: N` and `# Estatus SAT consultado: SI/NO` preamble lines, `cancelados_manual` in settings seeded with 1738BBA3-CCCF-402D-AC23-DC6F02A3615F, SAT wins over the manual list, `FechaConsultaSAT` exposed from `StatusCache`, `FechaCancelacion` only if a real source exists — never invented). Item 5 of the handoff (prompt before CSV export when statuses are empty) is a question dialog opened from the user click, never blocking export without network.
Also append `IVA 8%` at the END of `CSV_INVOICE_COLUMNS` (same bug class as Fase 4).
Base ISN (handoff "Agregado 17/11"): Nómina CSV preamble lines, one pair per month of nómina `Fecha Pago`: `# Base ISN YYYY-MM: 11026.40` (sum of `Total Sueldos`) and `# ISN 3% YYYY-MM: 331` (rounded to pesos); dedup by UUID; cancelled excluded. Regression from the handoff: October 2026 base 11,026.40; September 2026 base 19,479.97 (1738BBA3 cancelled does not add).
The tests listed in handoff §3 are required.
Delete `HANDOFF_ESTATUS_SAT_CSV.md`? NO — leave it untracked; the owner decides.

## Fase 7 — Automatic SAT verification and button order (D65)
- `settings`: `verificar_sat_al_cargar` default True, getter/setter, checkbox in the Settings screen (same screen/mechanism as the other checkboxes; never a second settings mechanism).
- `ui/admin_boveda_page.py` action row order: Procesar, Verificar estatus SAT, Guardar Excel…, Guardar filtrado…, Desglose del lote…, Abrir archivo, Abrir carpeta.
- `ui/main_window.py`: refactor `on_verify_sat_clicked` into `_iniciar_verificacion_sat(automatica: bool)`; call it with `automatica=True` at the end of the load-finished slot (after `_aplicar_estatus_guardado`) when the setting is on and the batch has data. No dialogs; log lines only (`Verificando estatus SAT en segundo plano…`, and a summary at the end including cancelled count). Network failure → records keep empty/Error status, one log line, nothing blocks.
- While a verification runs (`_status_busy`), Guardar Excel / Guardar filtrado / Exportar CSV are disabled and re-enabled when it finishes; the results view refreshes with the new statuses (check what `on_status_result` already does).
- The manual button keeps working for re-checks days later (cache: Cancelado permanent, Vigente 1 h).
- Tests: no network — add `tests/conftest.py` autouse fixture that forces `verificar_sat_al_cargar` False or stubs `StatusWorker`, then a dedicated test that with the setting on the worker is started after load (stubbed transport), button order test, save disabled while busy.
