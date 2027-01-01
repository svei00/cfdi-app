# --- cfdi_processor/xml_parser_40.py ---
# This file contains the parsing logic specifically for CFDI 4.0 XML files.

import xml.etree.ElementTree as ET
import os
from datetime import datetime
from cfdi_app.constants import (
    NAMESPACES_CFDI_40, TIPO_COMPROBANTE_MAP, FORMA_PAGO_MAP, METODO_PAGO_MAP,
    USO_CFDI_MAP, REGIMEN_FISCAL_RECEPTOR_MAP, INVOICE_COLUMN_ORDER,
    CFDI_COMMON_CHILD_ELEMENTS_TO_EXTRACT, NOMINA_FIELDS_TO_EXTRACT,
    is_combustible_concepto, normalize_tasa
)

# Define the full URI for the CFDI namespace for direct attribute access
CFDI_URI = NAMESPACES_CFDI_40['cfdi']
TFD_URI = NAMESPACES_CFDI_40['tfd']
IEDU_URI = NAMESPACES_CFDI_40['iedu']
IMPLOCAL_URI = NAMESPACES_CFDI_40['implocal']


def _initialize_cfdi_data(cfdi_version="4.0", cfdi_type_category="Invoice"):
    """
    Initializes a dictionary with all possible CFDI data fields based on INVOICE_COLUMN_ORDER.
    This ensures all columns are present even if not populated by the XML.
    """
    data = {}
    for field in INVOICE_COLUMN_ORDER:
        data[field] = None  # Initialize all fields to None

    # Set initial version and type based on input parameters
    data["Version"] = cfdi_version
    data["CFDI_Type"] = cfdi_type_category

    # Initialize specific numeric fields to 0.0 for aggregation (as actual floats)
    data["SubTotal"] = 0.0
    data["Descuento"] = 0.0
    data["Total IEPS"] = 0.0
    data["IVA 16%"] = 0.0
    data["Retenido IVA"] = 0.0
    data["Retenido ISR"] = 0.0
    data["ISH"] = 0.0
    data["Total"] = 0.0
    data["Total Trasladados"] = 0.0
    data["Total Retenidos"] = 0.0
    data["Total LocalTrasladado"] = 0.0
    data["Total LocalRetenido"] = 0.0
    data["IEPS 3%"] = 0.0
    data["IEPS 6%"] = 0.0
    data["IEPS 7%"] = 0.0
    data["IEPS 8%"] = 0.0
    data["IEPS 9%"] = 0.0
    data["IEPS 26.5%"] = 0.0
    data["IEPS 30%"] = 0.0
    data["IEPS 30.4%"] = 0.0
    data["IEPS 53%"] = 0.0
    data["IEPS 160%"] = 0.0
    data["IVA 8%"] = 0.0
    data["IVA Ret 6%"] = 0.0
    data["Conceptos_Importe_Sum"] = 0.0

    return data


def _extract_tax_details(root, data, namespaces):
    """
    Extracts and aggregates various tax details (IVA, IEPS, Retenidos, Local Taxes) from XML.
    Correctly extracts TotalImpuestosTrasladados and TotalImpuestosRetenidos
    from the global cfdi:Impuestos element's attributes.
    """
    # --- Extract TotalImpuestosTrasladados and TotalImpuestosRetenidos from global cfdi:Impuestos attributes ---
    global_impuestos_element = root.find("./cfdi:Impuestos", namespaces)

    if global_impuestos_element is not None:
        total_trasladados_str = global_impuestos_element.get(
            "TotalImpuestosTrasladados", "0.00").strip()
        total_retenidos_str = global_impuestos_element.get(
            "TotalImpuestosRetenidos", "0.00").strip()

        try:
            data["Total Trasladados"] = float(total_trasladados_str)
        except (ValueError, TypeError):
            data["Total Trasladados"] = 0.0

        try:
            data["Total Retenidos"] = float(total_retenidos_str)
        except (ValueError, TypeError):
            data["Total Retenidos"] = 0.0
    else:
        data["Total Trasladados"] = 0.0
        data["Total Retenidos"] = 0.0

    # --- Process Specific Traslados (IVA, IEPS) from Conceptos ONLY ---
    for concepto_traslado in root.findall(".//cfdi:Concepto/cfdi:Impuestos/cfdi:Traslados/cfdi:Traslado", namespaces):
        impuesto_code = concepto_traslado.get("Impuesto", "").strip()
        tipo_factor = concepto_traslado.get("TipoFactor", "").strip()
        tasa_ocuota = normalize_tasa(concepto_traslado.get("TasaOCuota"))
        importe_str = concepto_traslado.get("Importe", "0.00").strip()

        try:
            importe = float(importe_str)
        except (ValueError, TypeError):
            importe = 0.0

        if impuesto_code == "002" and tipo_factor == "Tasa":  # IVA
            if tasa_ocuota == "0.160000":
                data["IVA 16%"] += importe
            elif tasa_ocuota == "0.080000":
                data["IVA 8%"] += importe
        elif impuesto_code == "003" and tipo_factor == "Tasa":  # IEPS
            data["Total IEPS"] += importe
            if tasa_ocuota == "0.030000":
                data["IEPS 3%"] += importe
            elif tasa_ocuota == "0.060000":
                data["IEPS 6%"] += importe
            elif tasa_ocuota == "0.070000":
                data["IEPS 7%"] += importe
            elif tasa_ocuota == "0.080000":
                data["IEPS 8%"] += importe
            elif tasa_ocuota == "0.090000":
                data["IEPS 9%"] += importe
            elif tasa_ocuota == "0.265000":
                data["IEPS 26.5%"] += importe
            elif tasa_ocuota == "0.300000":
                data["IEPS 30%"] += importe
            elif tasa_ocuota == "0.304000":  # Specific IEPS rate
                data["IEPS 30.4%"] += importe
            elif tasa_ocuota == "0.530000":
                data["IEPS 53%"] += importe
            elif tasa_ocuota == "1.600000":
                data["IEPS 160%"] += importe

    # --- Process Specific Retenciones (ISR, IVA) from Conceptos ONLY ---
    for concepto_retencion in root.findall(".//cfdi:Conceptos/cfdi:Concepto/cfdi:Impuestos/cfdi:Retenciones/cfdi:Retencion", namespaces):
        impuesto_code = concepto_retencion.get("Impuesto", "").strip()
        importe_str = concepto_retencion.get("Importe", "0.00").strip()

        try:
            importe = float(importe_str)
        except (ValueError, TypeError):
            importe = 0.0

        if impuesto_code == "001":  # ISR
            data["Retenido ISR"] += importe
        elif impuesto_code == "002":  # IVA
            data["Retenido IVA"] += importe
            tasa_ocuota_ret = normalize_tasa(concepto_retencion.get("TasaOCuota"))
            if tasa_ocuota_ret == "0.060000":  # Specific IVA Retenido rate
                data["IVA Ret 6%"] += importe

    # --- Process Local Taxes (ISH, Total LocalTrasladado, Total LocalRetenido) ---
    total_local_trasladado_sum = 0.0
    for traslado_local in root.findall(".//implocal:ImpuestosLocales/implocal:TrasladosLocales", namespaces):
        imp_loc_trasladado = traslado_local.get("ImpLocTrasladado", "").strip()
        importe_str = traslado_local.get("Importe", "0.00").strip()

        try:
            importe = float(importe_str)
        except (ValueError, TypeError):
            importe = 0.0

        if imp_loc_trasladado == "ISH":
            data["ISH"] += importe
        total_local_trasladado_sum += importe

    data["Total LocalTrasladado"] = total_local_trasladado_sum

    total_local_retenido_sum = 0.0
    for retencion_local in root.findall(".//implocal:ImpuestosLocales/implocal:RetencionesLocales", namespaces):
        importe_str = retencion_local.get("Importe", "0.00").strip()

        try:
            importe = float(importe_str)
        except (ValueError, TypeError):
            importe = 0.0

        total_local_retenido_sum += importe
    data["Total LocalRetenido"] = total_local_retenido_sum


def _extract_iedu_data(root, data, namespaces):
    """
    Extracts Specific Data from IEDU Complement.
    This function expects the root of the XML (cfdi:Comprobante) and navigates from there.

    Extrae el PRIMER complemento IEDU encontrado a las columnas planas de
    resumen (compatibilidad hacia atras, caso comun de un solo alumno). Si
    hay VARIOS alumnos en la misma factura, el detalle completo de CADA uno
    vive en data["ConceptosDetalle"][i]["Complemento"] (ver D25/Sec.14.5) -
    ningun alumno se pierde, solo no se refleja en estas columnas de resumen.
    """
    # Corrected XPath to find iedu:instEducativas nested under cfdi:Concepto/cfdi:ComplementoConcepto
    iedu_complement = root.find(
        ".//cfdi:Concepto/cfdi:ComplementoConcepto/iedu:instEducativas", namespaces)
    if iedu_complement is not None:
        data["CURP Dependiente"] = iedu_complement.get("CURP", "").strip()
        data["Nivel Educativo"] = iedu_complement.get(
            "nivelEducativo", "").strip()
        data["Nombre Dependiente"] = iedu_complement.get(
            "nombreAlumno", "").strip()
        # Agregados F2.6 (ROADMAP.md Sec.13.5): autRVOE es [REQ] en el XSD
        # oficial - parte del requisito de deducibilidad de colegiaturas.
        data["autRVOE"] = iedu_complement.get("autRVOE", "").strip()
        data["RFC Pago Colegiatura"] = iedu_complement.get(
            "rfcPago", "").strip()


def _extract_informacion_global(root, data, namespaces):
    """
    Extrae InformacionGlobal (Periodicidad/Meses/Año) - ROADMAP.md Sec.13.2.
    Distingue una factura global de publico en general (RFC XAXX010101000,
    usada a diario por gasolineras/tiendas) de una factura normal.
    """
    info_global = root.find("cfdi:InformacionGlobal", namespaces)
    if info_global is not None:
        data["Comprobante Global"] = "Si"
        data["Periodicidad Global"] = info_global.get(
            "Periodicidad", "").strip()
        data["Meses Global"] = info_global.get("Meses", "").strip()
        data["Año Global"] = info_global.get("Año", "").strip()
    else:
        data["Comprobante Global"] = "No"
        data["Periodicidad Global"] = None
        data["Meses Global"] = None
        data["Año Global"] = None


def _extract_tipo_relacion(root, data, namespaces):
    """
    Extrae CfdiRelacionados@TipoRelacion (ROADMAP.md Sec.13.2). Antes solo se
    capturaba el UUID relacionado, no el tipo de relacion (01 nota de
    credito, 04 sustitucion, etc. - catalogo oficial c_TipoRelacion, 9
    codigos). Se guarda el codigo crudo: el XSD no trae descripciones y no
    se adivinan de memoria (regla Sec.8.8); el catCFDI.xls (opcional)
    las agregaria si algun dia hicieran falta.
    """
    cfdi_relacionados = root.find("cfdi:CfdiRelacionados", namespaces)
    data["Tipo Relacion"] = cfdi_relacionados.get(
        "TipoRelacion", "").strip() if cfdi_relacionados is not None else None
    # "UUID Relacion" es solo el primero. La lista completa es un campo
    # INTERNO (no va al Excel): sirve para saber si una nota de credito
    # ampara varias facturas.
    uuids = [x.get("UUID", "").strip().upper()
             for x in root.findall(".//cfdi:CfdiRelacionado", namespaces)]
    data["UUIDs Relacionados"] = list(dict.fromkeys(u for u in uuids if u))


def _extract_conceptos_detalle(root, namespaces):
    """
    Captura el detalle POR-CONCEPTO completo (D25/Sec.14.5): una lista de
    dicts, claves = nombres oficiales del XSD tal cual. Campo INTERNO - no va
    al Excel ni es columna del visor en F2.6 (core.py/excel_exporter.py lo
    excluyen como ya se excluye CFDI_Type). F4 lo persiste sin re-parsear
    el XML. Aqui vive la solucion real del caso "Monto Colegiatura" y de la
    deteccion exacta de combustible por ClaveProdServ.
    """
    detalle = []
    for concepto in root.findall(".//cfdi:Concepto", namespaces):
        item = {
            "ClaveProdServ": concepto.get("ClaveProdServ", "").strip(),
            "NoIdentificacion": concepto.get("NoIdentificacion", "").strip(),
            "Cantidad": concepto.get("Cantidad", "").strip(),
            "ClaveUnidad": concepto.get("ClaveUnidad", "").strip(),
            "Unidad": concepto.get("Unidad", "").strip(),
            "Descripcion": concepto.get("Descripcion", "").strip(),
            "ValorUnitario": concepto.get("ValorUnitario", "").strip(),
            "Importe": concepto.get("Importe", "").strip(),
            "Descuento": concepto.get("Descuento", "").strip(),
            "ObjetoImp": concepto.get("ObjetoImp", "").strip(),
        }

        cuenta_predial = concepto.find("cfdi:CuentaPredial", namespaces)
        if cuenta_predial is not None:
            item["CuentaPredial"] = cuenta_predial.get("Numero", "").strip()

        iedu = concepto.find(
            "cfdi:ComplementoConcepto/iedu:instEducativas", namespaces)
        if iedu is not None:
            item["Complemento"] = {
                "tipo": "iedu",
                "version": iedu.get("version", "").strip(),
                "nombreAlumno": iedu.get("nombreAlumno", "").strip(),
                "CURP": iedu.get("CURP", "").strip(),
                "nivelEducativo": iedu.get("nivelEducativo", "").strip(),
                "autRVOE": iedu.get("autRVOE", "").strip(),
                "rfcPago": iedu.get("rfcPago", "").strip(),
            }

        traslados = [
            {
                "Base": t.get("Base", "").strip(),
                "Impuesto": t.get("Impuesto", "").strip(),
                "TipoFactor": t.get("TipoFactor", "").strip(),
                "TasaOCuota": t.get("TasaOCuota", "").strip(),
                "Importe": t.get("Importe", "").strip(),
            }
            for t in concepto.findall(
                "cfdi:Impuestos/cfdi:Traslados/cfdi:Traslado", namespaces)
        ]
        retenciones = [
            {
                "Base": r.get("Base", "").strip(),
                "Impuesto": r.get("Impuesto", "").strip(),
                "TipoFactor": r.get("TipoFactor", "").strip(),
                "TasaOCuota": r.get("TasaOCuota", "").strip(),
                "Importe": r.get("Importe", "").strip(),
            }
            for r in concepto.findall(
                "cfdi:Impuestos/cfdi:Retenciones/cfdi:Retencion", namespaces)
        ]
        if traslados or retenciones:
            item["Impuestos"] = {
                "Traslados": traslados, "Retenciones": retenciones}

        detalle.append(item)
    return detalle


def _extract_estado_cuenta_combustible(root, namespaces):
    """
    Captura el complemento EstadoDeCuentaCombustible 1.2 (F2.10, D49): el
    detalle por CARGA de los monederos de combustible (Edenred y similares).
    En esos CFDI el concepto del comprobante es solo la comision; la gasolina
    real, su IVA y los litros viven aqui.

    Devuelve None si el CFDI no trae el complemento (distingue "no aplica" de
    "venia vacio"). Si lo trae, un dict con el encabezado y una lista
    "Conceptos" de dicts; claves = nombres oficiales del complemento tal cual
    (mismo contrato que _extract_conceptos_detalle, D25). Campo INTERNO.
    """
    ecc = root.find(".//ecc12:EstadoDeCuentaCombustible", namespaces)
    if ecc is None:
        return None

    conceptos = []
    for c in ecc.findall(
            "ecc12:Conceptos/ecc12:ConceptoEstadoDeCuentaCombustible",
            namespaces):
        conceptos.append({
            "Identificador": c.get("Identificador", "").strip(),
            "Rfc": c.get("Rfc", "").strip(),
            "ClaveEstacion": c.get("ClaveEstacion", "").strip(),
            "TipoCombustible": c.get("TipoCombustible", "").strip(),
            "NombreCombustible": c.get("NombreCombustible", "").strip(),
            "FolioOperacion": c.get("FolioOperacion", "").strip(),
            "Fecha": c.get("Fecha", "").strip(),
            "Cantidad": c.get("Cantidad", "").strip(),
            "Unidad": c.get("Unidad", "").strip(),
            "ValorUnitario": c.get("ValorUnitario", "").strip(),
            "Importe": c.get("Importe", "").strip(),
            "Traslados": [
                {
                    "Impuesto": t.get("Impuesto", "").strip(),
                    "TasaOCuota": t.get("TasaOCuota", "").strip(),
                    "Importe": t.get("Importe", "").strip(),
                }
                for t in c.findall("ecc12:Traslados/ecc12:Traslado", namespaces)
            ],
        })

    return {
        "Version": ecc.get("Version", "").strip(),
        "TipoOperacion": ecc.get("TipoOperacion", "").strip(),
        "NumeroDeCuenta": ecc.get("NumeroDeCuenta", "").strip(),
        "SubTotal": ecc.get("SubTotal", "").strip(),
        "Total": ecc.get("Total", "").strip(),
        "Conceptos": conceptos,
    }


def _extract_nomina_detalle(root, namespaces):
    """
    Detalle por-renglon de Nomina (D25/Sec.14.5): listas de dicts con claves
    = nombres oficiales del XSD de nomina12. Campos INTERNOS, mismo criterio
    que _extract_conceptos_detalle - no van al Excel/visor en F2.6.
    """
    percepciones = []
    for p in root.findall(".//nomina12:Percepcion", namespaces):
        item = {
            "TipoPercepcion": p.get("TipoPercepcion", "").strip(),
            "Clave": p.get("Clave", "").strip(),
            "Concepto": p.get("Concepto", "").strip(),
            "ImporteGravado": p.get("ImporteGravado", "").strip(),
            "ImporteExento": p.get("ImporteExento", "").strip(),
        }
        horas_extra = p.find("nomina12:HorasExtra", namespaces)
        if horas_extra is not None:
            item["HorasExtra"] = {
                "Dias": horas_extra.get("Dias", "").strip(),
                "TipoHoras": horas_extra.get("TipoHoras", "").strip(),
                "HorasExtra": horas_extra.get("HorasExtra", "").strip(),
                "ImportePagado": horas_extra.get("ImportePagado", "").strip(),
            }
        percepciones.append(item)

    deducciones = [
        {
            "TipoDeduccion": d.get("TipoDeduccion", "").strip(),
            "Clave": d.get("Clave", "").strip(),
            "Concepto": d.get("Concepto", "").strip(),
            "Importe": d.get("Importe", "").strip(),
        }
        for d in root.findall(".//nomina12:Deduccion", namespaces)
    ]

    # SubsidioCausado no va en el Importe del OtroPago 002: vive en un nodo hijo.
    # La declaracion anual lo acredita contra el impuesto del ejercicio.
    otros_pagos = []
    for o in root.findall(".//nomina12:OtroPago", namespaces):
        subsidio = o.find("nomina12:SubsidioAlEmpleo", namespaces)
        otros_pagos.append({
            "TipoOtroPago": o.get("TipoOtroPago", "").strip(),
            "Clave": o.get("Clave", "").strip(),
            "Concepto": o.get("Concepto", "").strip(),
            "Importe": o.get("Importe", "").strip(),
            "SubsidioCausado": ("" if subsidio is None else
                                subsidio.get("SubsidioCausado", "").strip()),
        })

    incapacidades = [
        {
            "DiasIncapacidad": i.get("DiasIncapacidad", "").strip(),
            "TipoIncapacidad": i.get("TipoIncapacidad", "").strip(),
            "ImporteMonetario": i.get("ImporteMonetario", "").strip(),
        }
        for i in root.findall(".//nomina12:Incapacidad", namespaces)
    ]

    return percepciones, deducciones, otros_pagos, incapacidades


def parse_cfdi_40_invoice(xml_file_path):
    """
    Parses a single CFDI 4.0 XML invoice file, extracts specified fields (data),
    and determines its type (Invoice or Nomina).

    Args:
        xml_file_path (str): Path to the XML file to be parsed.

    Returns:
        dict: A dictionary containing the extracted data from the XML file.
              Including a "CFDI_Type" key indicating whether it's an "Invoice" or "Nomina".
        None: If the XML file is not valid or does not match expected structure.
    """
    try:
        tree = ET.parse(xml_file_path)
        root = tree.getroot()

        tipo_de_comprobante = root.get('TipoDeComprobante')
        cfdi_type_category = "Invoice"

        if tipo_de_comprobante == 'N' and root.find('cfdi:Complemento/nomina12:Nomina', NAMESPACES_CFDI_40) is not None:
            cfdi_type_category = "Nomina"
        elif tipo_de_comprobante in ['I', 'E', 'T', 'P', 'D']:
            if tipo_de_comprobante == 'I':
                cfdi_type_category = "Invoice"
            else:
                cfdi_type_category = "Invoice"

        data = _initialize_cfdi_data(
            cfdi_version="4.0", cfdi_type_category=cfdi_type_category)

        # --- Explicitly Extract Root-Level CFDI Comprobante Attributes ---
        data["Serie"] = root.get("Serie", '').strip()
        data["Folio"] = root.get("Folio", '').strip()
        data["Fecha Emision"] = root.get("Fecha", "").strip()
        data["Sello"] = root.get("Sello", "").strip()
        data["NoCertificado"] = root.get("NoCertificado", "").strip()
        data["Certificado"] = root.get("Certificado", "").strip()

        subtotal_str = root.get("SubTotal", "0.00").strip()
        try:
            data["SubTotal"] = float(subtotal_str)
        except (ValueError, TypeError):
            data["SubTotal"] = 0.0

        descuento_str = root.get("Descuento", "0.00").strip()
        try:
            data["Descuento"] = float(descuento_str)
        except (ValueError, TypeError):
            data["Descuento"] = 0.0

        total_str = root.get("Total", "0.00").strip()
        try:
            data["Total"] = float(total_str)
        except (ValueError, TypeError):
            data["Total"] = 0.0

        data["Moneda"] = root.get("Moneda", "").strip()

        tipo_cambio_str = root.get("TipoCambio", "1.0").strip()
        try:
            data["Tipo De Cambio"] = float(tipo_cambio_str)
        except (ValueError, TypeError):
            data["Tipo De Cambio"] = 1.0

        forma_pago_code = root.get("FormaPago", "").strip()
        data["FormaDePago"] = f"{forma_pago_code} - {FORMA_PAGO_MAP.get(forma_pago_code, 'Desconocido')}" if forma_pago_code else None

        metodo_pago_code = root.get("MetodoPago", "").strip()
        data["Metodo de Pago"] = f"{metodo_pago_code} - {METODO_PAGO_MAP.get(metodo_pago_code, 'Desconocido')}" if metodo_pago_code else None

        data["Tipo"] = TIPO_COMPROBANTE_MAP.get(
            tipo_de_comprobante, "Desconocido")
        data["LugarDeExpedicion"] = root.get("LugarExpedicion", "").strip()
        data["Condicion de Pago"] = root.get("CondicionesDePago", "").strip()
        data["NumCtaPago"] = root.get("NumCtaPago", "").strip()
        data["Exportacion"] = root.get("Exportacion", "").strip()

        # --- Extract Common CFDI Child Elements ---
        for xpath, attr_name, default_val, col_name in CFDI_COMMON_CHILD_ELEMENTS_TO_EXTRACT:
            element = root.find(xpath, NAMESPACES_CFDI_40)
            if element is not None:
                value = element.get(attr_name, default_val).strip() if attr_name else \
                    element.text.strip() if element.text is not None else default_val
            else:
                value = default_val
            data[col_name] = value

        # --- UsoCFDI mapping (from Receptor) ---
        receptor_node = root.find("cfdi:Receptor", NAMESPACES_CFDI_40)
        if receptor_node is not None:
            uso_cfdi_code = receptor_node.get("UsoCFDI", "").strip()
            data["UsoCFDI"] = f"{uso_cfdi_code} - {USO_CFDI_MAP.get(uso_cfdi_code, 'Desconocido')}" if uso_cfdi_code else None
            data["DomicilioFiscalReceptor"] = receptor_node.get(
                'DomicilioFiscalReceptor', '').strip()
            regimen_receptor_code = receptor_node.get(
                'RegimenFiscalReceptor', '').strip()
            data["RegimenFiscalReceptor"] = f"{regimen_receptor_code} - {REGIMEN_FISCAL_RECEPTOR_MAP.get(regimen_receptor_code, 'Desconocido')}" if regimen_receptor_code else None
        else:
            data["UsoCFDI"] = None
            data["DomicilioFiscalReceptor"] = None
            data["RegimenFiscalReceptor"] = None

        # --- Extract Timbre Fiscal Digital Attributes ---
        timbre_fiscal_digital = root.find(
            ".//tfd:TimbreFiscalDigital", NAMESPACES_CFDI_40)
        if timbre_fiscal_digital is not None:
            data["UUID"] = timbre_fiscal_digital.get("UUID", "").strip()
            data["Fecha Timbrado"] = timbre_fiscal_digital.get(
                "FechaTimbrado", "").strip()
            data["RfcProvCertif"] = timbre_fiscal_digital.get(
                "RfcProvCertif", "").strip()
            data["SelloSAT"] = timbre_fiscal_digital.get(
                "SelloSAT", "").strip()
            data["NoCertificadoSAT"] = timbre_fiscal_digital.get(
                "NoCertificadoSAT", "").strip()

        # --- InformacionGlobal y TipoRelacion (F2.6, ROADMAP.md Sec.13.2) ---
        _extract_informacion_global(root, data, NAMESPACES_CFDI_40)
        _extract_tipo_relacion(root, data, NAMESPACES_CFDI_40)

        # Handle merged "Conceptos" from multiple Concepto nodes
        descriptions = []
        for concepto in root.findall(".//cfdi:Concepto", NAMESPACES_CFDI_40):
            description = concepto.get('Descripcion', '').strip()
            if description:
                descriptions.append(description)

            importe_str = concepto.get('Importe')
            if importe_str:
                try:
                    data["Conceptos_Importe_Sum"] += float(importe_str)
                except ValueError:
                    pass
        data['Conceptos'] = ' | '.join(descriptions) if descriptions else None

        # Captura por-concepto completa (D25/Sec.14.5) - campo interno, ver
        # docstring de _extract_conceptos_detalle.
        data["ConceptosDetalle"] = _extract_conceptos_detalle(
            root, NAMESPACES_CFDI_40)

        # Detalle por carga de monederos de combustible (F2.10, D49) - interno.
        data["EstadoCuentaCombustible"] = _extract_estado_cuenta_combustible(
            root, NAMESPACES_CFDI_40)

        # Extract and aggregate tax details
        _extract_tax_details(root, data, NAMESPACES_CFDI_40)

        # Nomina 1.2 complement specific parsing
        detected_complements = []
        nomina_complement = root.find(
            './/cfdi:Complemento/nomina12:Nomina', NAMESPACES_CFDI_40)
        if nomina_complement is not None:
            data['CFDI_Type'] = 'Nomina'
            detected_complements.append('NOMINA')
            for xpath, attr_name, default_val, col_name in NOMINA_FIELDS_TO_EXTRACT:
                element = root.find(xpath, NAMESPACES_CFDI_40)
                if element is not None:
                    value = element.get(attr_name, default_val).strip() if attr_name else \
                        element.text.strip() if element.text is not None else default_val
                else:
                    value = default_val

                # Convert specific Nomina numeric fields to float
                if col_name in ["Total Percepciones", "Total Sueldos",
                                "Total Separacion Indemnizacion",
                                "Total Jubilacion Pension Retiro",
                                "Total Deducciones", "Total Otros Pagos",
                                "SBC", "SDI", "ImpuestosRetenidos",
                                "Monto Recurso Propio SNCF",
                                "Porcentaje Tiempo SubContratacion"]:
                    try:
                        data[col_name] = float(value)
                    except (ValueError, TypeError):
                        data[col_name] = 0.0
                else:
                    data[col_name] = value

            # Calculate TotalGravado and TotalExcento from Percepciones
            total_gravado_percepciones = 0.0
            total_exento_percepciones = 0.0
            for percepcion in root.findall(".//nomina12:Percepcion", NAMESPACES_CFDI_40):
                importe_gravado_str = percepcion.get(
                    "ImporteGravado", "0.00").strip()
                importe_exento_str = percepcion.get(
                    "ImporteExento", "0.00").strip()

                try:
                    total_gravado_percepciones += float(importe_gravado_str)
                except (ValueError, TypeError):
                    pass
                try:
                    total_exento_percepciones += float(importe_exento_str)
                except (ValueError, TypeError):
                    pass
            data['TotalGravado'] = total_gravado_percepciones
            data['TotalExcento'] = total_exento_percepciones

            # Calculate TotalDeducciones and TotalOtrosPagos from their direct nodes if available
            total_otras_deducciones_node = nomina_complement.find(
                ".//nomina12:Deducciones", NAMESPACES_CFDI_40)
            if total_otras_deducciones_node is not None:
                total_otras_ded_str = total_otras_deducciones_node.get(
                    "TotalOtrasDeducciones", "0.00").strip()
                try:
                    data['TotalDeducciones'] = float(total_otras_ded_str)
                except (ValueError, TypeError):
                    data['TotalDeducciones'] = 0.0

            total_otros_pag_str = nomina_complement.get(
                "TotalOtrosPagos", "0.00").strip()
            try:
                data['TotalOtrosPagos'] = float(total_otros_pag_str)
            except (ValueError, TypeError):
                data['TotalOtrosPagos'] = 0.0

            # Detalle por-renglon de Nomina (D25/Sec.14.5) - campos internos.
            (data['PercepcionesDetalle'], data['DeduccionesDetalle'],
             data['OtrosPagosDetalle'], data['IncapacidadesDetalle']) = \
                _extract_nomina_detalle(root, NAMESPACES_CFDI_40)

        else:
            data['CFDI_Type'] = 'Invoice'
            for _, _, _, col_name in NOMINA_FIELDS_TO_EXTRACT:
                data[col_name] = None
            data['TotalGravado'] = None
            data['TotalExcento'] = None
            data['TotalDeducciones'] = None
            data['TotalOtrosPagos'] = None
            data['PercepcionesDetalle'] = []
            data['DeduccionesDetalle'] = []
            data['OtrosPagosDetalle'] = []
            data['IncapacidadesDetalle'] = []

        # Detect IEDU complement
        iedu_complement = root.find(
            './/cfdi:Concepto/cfdi:ComplementoConcepto/iedu:instEducativas', NAMESPACES_CFDI_40)
        if iedu_complement is not None:
            detected_complements.append('IEDU')
            _extract_iedu_data(root, data, NAMESPACES_CFDI_40)

        # Detect IMPLOCAL complement
        if root.find('.//cfdi:Complemento/implocal:ImpuestosLocales', NAMESPACES_CFDI_40) is not None:
            detected_complements.append('IMPLOCAL')

        data["Complemento"] = ", ".join(
            detected_complements) if detected_complements else None
        data['Archivo XML'] = os.path.basename(xml_file_path)

        # --- Combustible Detection Logic (logica compartida en constants.py;
        # fix falso positivo F2.8, ver is_combustible_concepto) ---
        combustible_detected = False
        for concepto in root.findall(".//cfdi:Concepto", NAMESPACES_CFDI_40):
            if is_combustible_concepto(
                    concepto.get("ClaveProdServ", ""),
                    concepto.get("ClaveUnidad", ""),
                    concepto.get("Descripcion", "")):
                combustible_detected = True
                break
        data["Combustible"] = "Si   " if combustible_detected else "No"

        serie = root.get("Serie", '').strip()
        folio = root.get("Folio", '').strip()
        if serie and folio:
            data['Factura'] = f"{serie}-{folio}"
        elif folio:
            data['Factura'] = folio
        else:
            data['Factura'] = None
        # Task B2 (docs/design-f2.8...): Serie y Folio por separado, ademas de
        # Factura (que se queda intacto, D11 - lo usan los INDEX/MATCH del
        # dueno). Puramente aditivo, no cambia la logica de arriba.
        data['Serie'] = serie or None
        data['Folio'] = folio or None

        data["Verificado ó Asoc."] = ""
        data["Estado SAT"] = ""
        data["EstadoPago"] = ""
        data["FechaPago"] = ""

        data["Direccion Emisor"] = ""
        data["Localidad Emisor"] = ""
        data["Direccion Receptor"] = ""
        data["Localidad Receptor"] = ""

        # --- Format Dates for consistency with Excel Export ---
        if data["Fecha Emision"]:
            try:
                dt_obj = datetime.strptime(
                    data["Fecha Emision"], "%Y-%m-%dT%H:%M:%S")
                data["Fecha Emision"] = dt_obj.strftime(
                    "%d/%m/%Y")  # Corrected: DD/MM/YYYY
            except ValueError:
                pass

        if data["Fecha Timbrado"]:
            try:
                dt_obj = datetime.strptime(
                    data["Fecha Timbrado"], "%Y-%m-%dT%H:%M:%S")
                data["Fecha Timbrado"] = dt_obj.strftime(
                    "%d/%m/%Y %H:%M:%S")  # Corrected: DD/MM/YYYY HH:MM:SS
            except ValueError:
                pass

        return data

    except ET.ParseError as e:
        print(f"Error parsing XML file {xml_file_path}: {e}")
        return None
    except Exception as e:
        print(
            f"An unexpected error occurred while processing {xml_file_path}: {e}")
        return None
