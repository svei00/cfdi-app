"""Las cuatro operaciones del Web Service de descarga masiva, sobre HTTPS.

La red entra por `transporte` (inyectable en pruebas). Los cuerpos SOAP y el
token NUNCA se registran en el log.
"""
import logging
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from cfdi_app.sat_descarga import soap

logger = logging.getLogger(__name__)

_SOLICITUD = "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx"
URL_AUTENTICAR = f"{_SOLICITUD}/Autenticacion/Autenticacion.svc"
URL_SOLICITAR = f"{_SOLICITUD}/SolicitaDescargaService.svc"
URL_VERIFICAR = f"{_SOLICITUD}/VerificaSolicitudDescargaService.svc"
URL_DESCARGAR = "https://cfdidescargamasiva.clouda.sat.gob.mx/DescargaMasivaService.svc"


class ErrorSat(Exception):
    """El SAT rechazo la operacion o no se pudo llegar a el."""


class ErrorRed(ErrorSat):
    """Sin respuesta util: se puede volver a intentar mas tarde."""


class ErrorAcceso(ErrorSat):
    """El SAT no acepto la e.firma: insistir con otra solicitud no sirve."""


def transporte_http(url, accion, cuerpo, token=None, timeout=90):
    cabeceras = {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": accion}
    if token:
        cabeceras["Authorization"] = f'WRAP access_token="{token}"'
    peticion = urllib.request.Request(
        url, data=cuerpo.encode("utf-8"), headers=cabeceras)
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            return respuesta.read()
    except urllib.error.HTTPError as exc:
        contenido = exc.read()
        if soap.mensaje_de_falla(contenido):  # las fallas SOAP llegan con HTTP 500
            return contenido
        raise ErrorRed(f"El SAT respondió con error HTTP {exc.code}.") from None
    except OSError as exc:  # URLError, timeout, SSL, conexion cortada
        raise ErrorRed(f"No se pudo conectar con el SAT ({type(exc).__name__}). "
                       "Revisa tu internet o intenta más tarde.") from None


class ClienteSat:
    def __init__(self, efirma, transporte=transporte_http, dormir=time.sleep,
                 reloj=time.monotonic):
        self.efirma = efirma
        self._transporte = transporte
        self._dormir = dormir
        self._reloj = reloj
        self._token = None
        self._token_hasta = 0.0

    def _enviar(self, url, accion, cuerpo, token=None, reintentos=2):
        for intento in range(reintentos + 1):
            try:
                texto = self._transporte(url, accion, cuerpo, token)
                break
            except ErrorRed:
                if intento == reintentos:
                    raise
                self._dormir(2.0 * (intento + 1))
        falla = soap.mensaje_de_falla(texto)
        if falla:
            raise ErrorSat(falla)
        return texto

    def _token_vigente(self):
        if self._token and self._reloj() < self._token_hasta:
            return self._token
        ahora = datetime.now(timezone.utc)
        cuerpo = soap.sobre_autenticar(
            self.efirma, ahora, ahora + timedelta(minutes=5), f"uuid-{uuid.uuid4()}-1")
        try:
            texto = self._enviar(
                URL_AUTENTICAR, f"{soap.NS_AUTENTICA}/IAutenticacion/Autentica", cuerpo)
        except ErrorRed:
            raise
        except ErrorSat as exc:
            raise ErrorAcceso(
                f"El SAT no aceptó la e.firma de {self.efirma.rfc} ({exc}). Revisa que "
                "no esté revocada y que la fecha y hora de la PC sean correctas.") from None
        self._token, vida = soap.leer_token(texto)
        self._token_hasta = self._reloj() + max(0.0, vida - 30)
        return self._token

    def _operar(self, url, interfaz, cuerpo, **kwargs):
        # El sobre se firma antes; el token se pide lo mas tarde posible.
        return self._enviar(url, f"{soap.NS_DESCARGA}/{interfaz}", cuerpo,
                            self._token_vigente(), **kwargs)

    def solicitar(self, tipo, inicio, fin):
        # Sin reintentos: si la respuesta se pierde, el SAT pudo haberla
        # aceptado, y repetirla gasta otra de las solicitudes permitidas.
        texto = self._operar(
            URL_SOLICITAR, f"ISolicitaDescargaService/{soap.operacion_solicitar(tipo)}",
            soap.sobre_solicitar(self.efirma, tipo, inicio, fin), reintentos=0)
        return soap.leer_solicitud(texto, tipo)

    def verificar(self, id_solicitud):
        return soap.leer_verificacion(self._operar(
            URL_VERIFICAR, "IVerificaSolicitudDescargaService/VerificaSolicitudDescarga",
            soap.sobre_verificar(self.efirma, id_solicitud)))

    def descargar(self, id_paquete):
        # Sin reintentos: el SAT solo permite bajar cada paquete dos veces.
        return soap.leer_paquete(self._operar(
            URL_DESCARGAR, "IDescargaMasivaTercerosService/Descargar",
            soap.sobre_descargar(self.efirma, id_paquete), reintentos=0))
