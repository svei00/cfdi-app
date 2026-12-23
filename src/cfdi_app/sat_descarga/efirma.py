"""e.firma (FIEL): leer el certificado, abrir la llave y firmar.

REGLA DURA (ROADMAP §2.2 / PROMPT.md): la contrasena entra a `cargar()`, abre
la llave y se descarta. No se guarda en el objeto, en disco, en settings ni en
un log. Lo que queda en memoria es la llave ya abierta, y se pierde al cerrar
la app o al soltar el objeto `Efirma`.
"""
import base64
from datetime import datetime, timezone

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.x509.oid import NameOID

# El RFC del titular vive en el subject bajo este OID, como "RFC / CURP".
_OID_RFC = x509.ObjectIdentifier("2.5.4.45")

# Nombres que usan las librerias que el SAT ya acepta para los atributos del
# emisor; sin esto `cryptography` escribiria el OID numerico.
_NOMBRES_EMISOR = {
    NameOID.EMAIL_ADDRESS: "emailAddress",
    NameOID.STREET_ADDRESS: "street",
    NameOID.POSTAL_CODE: "postalCode",
    _OID_RFC: "x500UniqueIdentifier",
    NameOID.UNSTRUCTURED_NAME: "unstructuredName",
}


class ErrorEfirma(Exception):
    """No se pudo usar la e.firma. El mensaje va tal cual al usuario y nunca
    contiene la contrasena."""


class Certificado:
    """Lo que se lee del .cer, sin contrasena."""

    def __init__(self, cert):
        self._cert = cert
        rfc = self._atributo(_OID_RFC)
        if not rfc:
            raise ErrorEfirma("El certificado no trae RFC: no es una e.firma del SAT.")
        self.rfc = rfc.split("/")[0].strip().upper()
        self.nombre = self._atributo(NameOID.COMMON_NAME)
        self.vence = cert.not_valid_after_utc
        # Los certificados de SELLO (CSD) traen unidad organizacional; los de
        # e.firma no. El SAT solo acepta la e.firma en la descarga masiva.
        self.es_sello = bool(self._atributo(NameOID.ORGANIZATIONAL_UNIT_NAME))

    def _atributo(self, oid):
        valores = self._cert.subject.get_attributes_for_oid(oid)
        return str(valores[0].value).strip() if valores else ""

    def vencido(self, ahora=None):
        return (ahora or datetime.now(timezone.utc)) >= self.vence

    @property
    def der_base64(self):
        return base64.b64encode(
            self._cert.public_bytes(serialization.Encoding.DER)).decode("ascii")

    @property
    def numero_serie(self):
        return str(self._cert.serial_number)

    @property
    def emisor(self):
        return ",".join(a.rfc4514_string(_NOMBRES_EMISOR) for a in self._cert.issuer)

    def corresponde_a(self, llave):
        formato = (serialization.Encoding.DER,
                   serialization.PublicFormat.SubjectPublicKeyInfo)
        return (self._cert.public_key().public_bytes(*formato)
                == llave.public_key().public_bytes(*formato))


class Efirma:
    """Certificado + llave abierta. Solo sabe firmar."""

    def __init__(self, certificado, llave):
        self.certificado = certificado
        self._llave = llave

    @property
    def rfc(self):
        return self.certificado.rfc

    def __repr__(self):
        return f"Efirma({self.rfc})"

    def __reduce__(self):
        raise TypeError("La e.firma no se puede guardar ni copiar a disco.")

    def firmar(self, datos):
        """RSA-SHA1 en base64. SHA1 no es eleccion nuestra: es el unico
        algoritmo que acepta el servicio del SAT."""
        return base64.b64encode(self._llave.sign(
            datos, padding.PKCS1v15(), hashes.SHA1())).decode("ascii")


def _leer(ruta, que):
    try:
        with open(ruta, "rb") as f:
            return f.read()
    except OSError:
        raise ErrorEfirma(f"No se pudo leer el archivo {que}: {ruta}") from None


def leer_certificado(ruta_cer):
    datos = _leer(ruta_cer, ".cer")
    for cargar_cert in (x509.load_der_x509_certificate, x509.load_pem_x509_certificate):
        try:
            return Certificado(cargar_cert(datos))
        except ValueError:
            continue
    raise ErrorEfirma("El archivo .cer no es un certificado válido.")


def cargar(ruta_cer, ruta_key, contrasena, ahora=None):
    """Abre la e.firma y la valida EN EL EQUIPO, antes de hablar con el SAT.
    Lanza ErrorEfirma con un mensaje listo para mostrar."""
    certificado = leer_certificado(ruta_cer)
    if certificado.es_sello:
        raise ErrorEfirma(
            "Ese certificado es un sello digital (CSD), el que se usa para "
            "facturar. La descarga masiva necesita la e.firma (FIEL).")
    if certificado.vencido(ahora):
        raise ErrorEfirma(
            f"La e.firma de {certificado.rfc} venció el "
            f"{certificado.vence:%d/%m/%Y}. El SAT no la aceptará.")
    if not contrasena:
        raise ErrorEfirma("Escribe la contraseña de la e.firma.")

    datos_llave = _leer(ruta_key, ".key")
    try:
        llave = serialization.load_der_private_key(
            datos_llave, contrasena.encode("utf-8"))
    except (ValueError, TypeError, UnsupportedAlgorithm):
        # `from None`: la causa original no aporta y no debe viajar al log.
        raise ErrorEfirma(
            "La contraseña no abre la llave .key (o el archivo no es una "
            "llave del SAT).") from None
    if not certificado.corresponde_a(llave):
        raise ErrorEfirma(
            "El .cer y el .key son de e.firmas distintas. Revisa que ambos "
            "sean del mismo trámite.")
    return Efirma(certificado, llave)
