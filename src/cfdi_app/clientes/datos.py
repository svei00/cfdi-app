"""Acceso a las bases de los clientes. Las rutas se resuelven al usarse (las
pruebas y «mover datos» pueden cambiar paths.BASE_APP_DIR)."""
import os

from cfdi_app import paths, settings
from cfdi_app.avisos.almacen import Almacen
from cfdi_app.clientes import catalogo as cat
from cfdi_app.clientes import credenciales as cred
from cfdi_app.sat_descarga import efirma as ef
from cfdi_app.sat_descarga import solicitudes as sol


def catalogo():
    c = cat.Catalogo(os.path.join(paths.BASE_APP_DIR, cat.DB_NAME))
    c.importar(settings.get_efirmas(), ef.leer_certificado)
    return c


def credenciales():
    return cred.Credenciales(os.path.join(paths.BASE_APP_DIR, cred.DB_NAME))


def bitacora():
    return sol.Bitacora(os.path.join(paths.BASE_APP_DIR, sol.DB_NAME))


def aplicar_opcion_de_recordar():
    """Sin la opcion del programador no queda ninguna contraseña de e.firma."""
    ruta = os.path.join(paths.BASE_APP_DIR, cred.DB_NAME)
    if not settings.get_recordar_efirma() and os.path.isfile(ruta):
        cred.Credenciales(ruta).borrar_tipo(cred.EFIRMA)


def quitar_cliente(rfc):
    """Catalogo, contraseñas y ruta antigua. Los XML no se tocan."""
    catalogo().quitar(rfc)
    credenciales().borrar(rfc)
    settings.quitar_efirma(rfc)
    Almacen().quitar(rfc)
