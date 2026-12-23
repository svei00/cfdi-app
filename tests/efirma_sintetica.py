"""e.firma de mentira para pruebas: se genera al vuelo, no hay .key en el repo."""
import datetime
import os

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

CONTRASENA = "clave-de-prueba"
RFC = "AAA010101AAA"


def crear(carpeta, rfc=RFC, sello=False, dias=365, nombre="fiel"):
    """Escribe {nombre}.cer/.key en `carpeta` y devuelve las dos rutas."""
    llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    atributos = [x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA DE PRUEBA"),
                 x509.NameAttribute(x509.ObjectIdentifier("2.5.4.45"), f"{rfc} / CURP")]
    if sello:
        atributos.append(x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Sucursal"))
    ahora = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name(atributos)).issuer_name(x509.Name(atributos))
            .public_key(llave.public_key()).serial_number(12345)
            .not_valid_before(ahora - datetime.timedelta(days=800))
            .not_valid_after(ahora + datetime.timedelta(days=dias))
            .sign(llave, hashes.SHA256()))
    cer, key = (os.path.join(str(carpeta), nombre + ext) for ext in (".cer", ".key"))
    with open(cer, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.DER))
    with open(key, "wb") as f:
        f.write(llave.private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(CONTRASENA.encode())))
    return cer, key
