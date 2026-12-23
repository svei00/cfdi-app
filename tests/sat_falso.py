"""Un SAT de mentira a nivel HTTP: contesta SOAP como el real (sin red)."""
import base64
import io
import re
import zipfile

NS = "http://DescargaMasivaTerceros.sat.gob.mx"


def _sobre(cuerpo, cabecera=""):
    return (f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Header>'
            f"{cabecera}</s:Header><s:Body>{cuerpo}</s:Body></s:Envelope>").encode()


def cfdi(uuid, fecha, emisor, receptor, timbrado=None):
    return (f'<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" '
            f'Fecha="{fecha}"><cfdi:Emisor Rfc="{emisor}"/><cfdi:Receptor Rfc="{receptor}"/>'
            f'<cfdi:Complemento><tfd:TimbreFiscalDigital '
            f'xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" UUID="{uuid}" '
            f'FechaTimbrado="{timbrado or fecha}"/></cfdi:Complemento></cfdi:Comprobante>')


def hacer_zip(archivos):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for nombre, contenido in archivos.items():
            z.writestr(nombre, contenido)
    return buf.getvalue()


class SatFalso:
    """`paquetes`: {id_paquete: bytes del zip}. `verificaciones`: cola de
    (estado, codigo_estado, num_cfdi, [ids]); la ultima se repite."""

    def __init__(self, paquetes=None, verificaciones=None, codigos_solicitud=None):
        self.paquetes = paquetes or {}
        self.verificaciones = verificaciones or [(1, 5000, 0, [])]
        self.codigos_solicitud = list(codigos_solicitud or [])
        self.llamadas = []   # (operacion, cuerpo, token)

    def operaciones(self):
        return [op for op, _c, _t in self.llamadas]

    def cuerpos(self, operacion):
        return [c for op, c, _t in self.llamadas if op == operacion]

    def __call__(self, url, accion, cuerpo, token=None):
        assert url.startswith("https://") and url.split("/")[2].endswith(".sat.gob.mx")
        operacion = accion.rsplit("/", 1)[-1]
        self.llamadas.append((operacion, cuerpo, token))
        if operacion == "Autentica":
            return _sobre('<AutenticaResponse xmlns="http://DescargaMasivaTerceros.gob.mx">'
                          "<AutenticaResult>TOKEN</AutenticaResult></AutenticaResponse>")
        assert token == "TOKEN"
        if operacion.startswith("SolicitaDescarga"):
            codigo = self.codigos_solicitud.pop(0) if self.codigos_solicitud else 5000
            folio = f"folio-{len(self.llamadas)}" if codigo == 5000 else ""
            return _sobre(f'<{operacion}Response xmlns="{NS}"><{operacion}Result '
                          f'IdSolicitud="{folio}" CodEstatus="{codigo}" Mensaje="msj"/>'
                          f"</{operacion}Response>")
        if operacion == "VerificaSolicitudDescarga":
            estado, codigo, num, ids = (self.verificaciones.pop(0)
                                        if len(self.verificaciones) > 1
                                        else self.verificaciones[0])
            nodos = "".join(f"<IdsPaquetes>{i}</IdsPaquetes>" for i in ids)
            return _sobre(
                f'<VerificaSolicitudDescargaResponse xmlns="{NS}">'
                f'<VerificaSolicitudDescargaResult CodEstatus="5000" EstadoSolicitud="{estado}" '
                f'CodigoEstadoSolicitud="{codigo}" NumeroCFDIs="{num}" Mensaje="ok">{nodos}'
                "</VerificaSolicitudDescargaResult></VerificaSolicitudDescargaResponse>")
        assert operacion == "Descargar"
        datos = self.paquetes.get(re.search('IdPaquete="([^"]+)"', cuerpo)[1])
        codigo = 5000 if datos else 5008
        return _sobre(
            f'<RespuestaDescargaMasivaTercerosSalida xmlns="{NS}"><Paquete>'
            f'{base64.b64encode(datos or b"").decode()}</Paquete>'
            "</RespuestaDescargaMasivaTercerosSalida>",
            f'<h:respuesta xmlns:h="{NS}" CodEstatus="{codigo}" Mensaje="msj"/>')
