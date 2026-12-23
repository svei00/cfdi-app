"""Mensajes SOAP del servicio de descarga masiva v1.5. PURO: sin red ni disco.

La firma es XML-DSig con canonicalizacion exclusiva. En vez de cargar una
libreria de canonicalizacion, cada bloque que se firma se escribe YA en forma
canonica: atributos en orden alfabetico, etiquetas sin autocerrar, sin espacios
entre nodos y con el namespace declarado donde la canonicalizacion lo pondria.
Por eso el orden y las comillas de estas plantillas NO se pueden retocar a
gusto: un cambio cosmetico invalida el sello (error 302 del SAT).
"""
import base64
import hashlib
import xml.etree.ElementTree as ET
from datetime import datetime
from xml.sax.saxutils import escape

NS_AUTENTICA = "http://DescargaMasivaTerceros.gob.mx"
NS_DESCARGA = "http://DescargaMasivaTerceros.sat.gob.mx"
_NS_FIRMA = "http://www.w3.org/2000/09/xmldsig#"
_NS_SOBRE = "http://schemas.xmlsoap.org/soap/envelope/"
_WSS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"
_NS_UTILIDAD = _WSS + "wssecurity-utility-1.0.xsd"
_NS_SEGURIDAD = _WSS + "wssecurity-secext-1.0.xsd"
_TIPO_X509 = _WSS + "x509-token-profile-1.0#X509v3"
_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"

EMITIDAS = "Emitidas"
RECIBIDAS = "Recibidas"


class RespuestaInvalida(Exception):
    """El SAT contesto algo que no es la respuesta esperada."""


# --- Firma ------------------------------------------------------------------

def _firma(efirma, canonico, uri="", key_info=None):
    digest = base64.b64encode(hashlib.sha1(canonico.encode("utf-8")).digest()).decode()
    cuerpo = (
        f'<CanonicalizationMethod Algorithm="{_C14N}"></CanonicalizationMethod>'
        f'<SignatureMethod Algorithm="{_NS_FIRMA}rsa-sha1"></SignatureMethod>'
        f'<Reference URI="{uri}"><Transforms><Transform Algorithm="{_C14N}">'
        f'</Transform></Transforms><DigestMethod Algorithm="{_NS_FIRMA}sha1">'
        f'</DigestMethod><DigestValue>{digest}</DigestValue></Reference></SignedInfo>')
    sello = efirma.firmar(
        f'<SignedInfo xmlns="{_NS_FIRMA}">{cuerpo}'.encode("utf-8"))
    if key_info is None:
        cert = efirma.certificado
        key_info = (
            f"<KeyInfo><X509Data><X509IssuerSerial><X509IssuerName>{escape(cert.emisor)}"
            f"</X509IssuerName><X509SerialNumber>{cert.numero_serie}</X509SerialNumber>"
            f"</X509IssuerSerial><X509Certificate>{cert.der_base64}</X509Certificate>"
            f"</X509Data></KeyInfo>")
    return (f'<Signature xmlns="{_NS_FIRMA}"><SignedInfo>{cuerpo}'
            f"<SignatureValue>{sello}</SignatureValue>{key_info}</Signature>")


def _atributos(valores):
    return " ".join(
        f'{k}="{escape(str(v), {chr(34): "&quot;"})}"'
        for k, v in sorted(valores.items()) if v)


def _operacion(efirma, operacion, nodo, valores):
    """Sobre de las tres operaciones firmadas (solicitar/verificar/descargar):
    se firma la operacion sin firma y luego la firma se mete dentro del nodo."""
    attrs = _atributos(valores)
    firma = _firma(
        efirma, f'<des:{operacion} xmlns:des="{NS_DESCARGA}"><des:{nodo} {attrs}>'
                f"</des:{nodo}></des:{operacion}>")
    return (
        f'<s:Envelope xmlns:s="{_NS_SOBRE}" xmlns:des="{NS_DESCARGA}" '
        f'xmlns:xd="{_NS_FIRMA}"><s:Header/><s:Body><des:{operacion}>'
        f"<des:{nodo} {attrs}>{firma}</des:{nodo}></des:{operacion}>"
        f"</s:Body></s:Envelope>")


# --- Peticiones -------------------------------------------------------------

def sobre_autenticar(efirma, creado, expira, id_token):
    """`creado`/`expira`: datetime en UTC."""
    creado, expira = (f"{d:%Y-%m-%dT%H:%M:%S}.000Z" for d in (creado, expira))
    tiempos = f"<u:Created>{creado}</u:Created><u:Expires>{expira}</u:Expires>"
    referencia = (
        f'<KeyInfo><o:SecurityTokenReference><o:Reference URI="#{id_token}" '
        f'ValueType="{_TIPO_X509}"/></o:SecurityTokenReference></KeyInfo>')
    firma = _firma(
        efirma, f'<u:Timestamp xmlns:u="{_NS_UTILIDAD}" u:Id="_0">{tiempos}</u:Timestamp>',
        uri="#_0", key_info=referencia)
    return (
        f'<s:Envelope xmlns:s="{_NS_SOBRE}" xmlns:u="{_NS_UTILIDAD}"><s:Header>'
        f'<o:Security xmlns:o="{_NS_SEGURIDAD}" s:mustUnderstand="1">'
        f'<u:Timestamp u:Id="_0">{tiempos}</u:Timestamp>'
        f'<o:BinarySecurityToken u:Id="{id_token}" ValueType="{_TIPO_X509}" '
        f'EncodingType="{_WSS}soap-message-security-1.0#Base64Binary">'
        f"{efirma.certificado.der_base64}</o:BinarySecurityToken>{firma}</o:Security>"
        f'</s:Header><s:Body><Autentica xmlns="{NS_AUTENTICA}"/></s:Body></s:Envelope>')


def operacion_solicitar(tipo):
    return "SolicitaDescargaEmitidos" if tipo == EMITIDAS else "SolicitaDescargaRecibidos"


def sobre_solicitar(efirma, tipo, inicio, fin):
    """Pide los XML de un periodo (por fecha de EMISION, hora del centro).

    Emitidas: vigentes y cancelados. Recibidas: solo vigentes, porque el SAT
    rechaza la solicitud de XML recibidos si incluye cancelados (v1.5)."""
    valores = {
        "RfcSolicitante": efirma.rfc,
        "TipoSolicitud": "CFDI",
        "FechaInicial": inicio.isoformat(timespec="seconds"),
        "FechaFinal": fin.isoformat(timespec="seconds"),
    }
    if tipo == EMITIDAS:
        valores.update(RfcEmisor=efirma.rfc, EstadoComprobante="Todos")
    else:
        valores.update(RfcReceptor=efirma.rfc, EstadoComprobante="Vigente")
    return _operacion(efirma, operacion_solicitar(tipo), "solicitud", valores)


def sobre_verificar(efirma, id_solicitud):
    return _operacion(efirma, "VerificaSolicitudDescarga", "solicitud",
                      {"IdSolicitud": id_solicitud, "RfcSolicitante": efirma.rfc})


def sobre_descargar(efirma, id_paquete):
    return _operacion(efirma, "PeticionDescargaMasivaTercerosEntrada", "peticionDescarga",
                      {"IdPaquete": id_paquete, "RfcSolicitante": efirma.rfc})


# --- Respuestas -------------------------------------------------------------

def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _raiz(texto):
    try:
        return ET.fromstring(texto)
    except ET.ParseError:
        raise RespuestaInvalida("El SAT devolvió una respuesta ilegible.") from None


def _buscar(raiz, nombre):
    return next((n for n in raiz.iter() if _local(n.tag) == nombre.lower()), None)


def mensaje_de_falla(texto):
    """Texto del <Fault> SOAP, o '' si la respuesta no es una falla."""
    try:
        raiz = ET.fromstring(texto)
    except ET.ParseError:
        return ""
    falla = _buscar(raiz, "Fault")
    if falla is None:
        return ""
    detalle = _buscar(falla, "faultstring")
    return (detalle.text or "").strip() if detalle is not None else "Falla sin detalle"


def _resultado(texto, nodo):
    encontrado = _buscar(_raiz(texto), nodo)
    if encontrado is None:
        raise RespuestaInvalida("El SAT devolvió una respuesta sin resultado.")
    return encontrado, {k.lower(): v for k, v in encontrado.attrib.items()}


def _entero(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return 0


def leer_token(texto):
    """(token, segundos de vida). La vida se mide con las DOS fechas del SAT,
    no contra el reloj de la PC, que puede estar desfasado."""
    raiz = _raiz(texto)
    nodo = _buscar(raiz, "AutenticaResult")
    if nodo is None or not (nodo.text or "").strip():
        raise RespuestaInvalida("El SAT no entregó el token de acceso.")
    vida = 300.0
    creado, expira = _buscar(raiz, "Created"), _buscar(raiz, "Expires")
    if creado is not None and expira is not None:
        try:
            vida = (datetime.fromisoformat(expira.text.strip().replace("Z", "+00:00"))
                    - datetime.fromisoformat(creado.text.strip().replace("Z", "+00:00"))
                    ).total_seconds()
        except (AttributeError, ValueError):
            pass
    return nodo.text.strip(), vida


def leer_solicitud(texto, tipo):
    _, a = _resultado(texto, operacion_solicitar(tipo) + "Result")
    return {"codigo": _entero(a.get("codestatus")), "mensaje": a.get("mensaje", ""),
            "id_solicitud": a.get("idsolicitud", "")}


def leer_verificacion(texto):
    nodo, a = _resultado(texto, "VerificaSolicitudDescargaResult")
    return {"codigo": _entero(a.get("codestatus")), "mensaje": a.get("mensaje", ""),
            "estado": _entero(a.get("estadosolicitud")),
            "codigo_estado": _entero(a.get("codigoestadosolicitud")),
            "num_cfdi": _entero(a.get("numerocfdis")),
            "paquetes": [n.text.strip() for n in nodo.iter()
                         if _local(n.tag) == "idspaquetes" and (n.text or "").strip()]}


def leer_paquete(texto):
    raiz = _raiz(texto)
    respuesta = _buscar(raiz, "respuesta")
    a = ({k.lower(): v for k, v in respuesta.attrib.items()}
         if respuesta is not None else {})
    nodo = _buscar(raiz, "Paquete")
    return {"codigo": _entero(a.get("codestatus")), "mensaje": a.get("mensaje", ""),
            "zip": base64.b64decode(nodo.text) if nodo is not None and nodo.text else b""}
