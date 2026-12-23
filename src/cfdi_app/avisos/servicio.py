"""Que e.firmas tocan hoy y por donde se avisa. Lo usan la app y la tarea."""
import logging
import sys
from dataclasses import dataclass
from datetime import date

from cfdi_app import settings
from cfdi_app.avisos import correo, reglas
from cfdi_app.avisos.almacen import Almacen
from cfdi_app.clientes import credenciales as cred
from cfdi_app.clientes import datos
from cfdi_app.sat_descarga import efirma as ef

# La contraseña del correo va cifrada junto a las demas, bajo una llave que no
# puede ser un RFC.
LLAVE_SMTP = "*avisos*"

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Vigencia:
    rfc: str
    nombre: str
    vence: date
    etapa: str = ""


def contrasena_smtp():
    return datos.credenciales().leer(LLAVE_SMTP, cred.SMTP) or ""


def guardar_contrasena_smtp(contrasena):
    datos.credenciales().guardar(LLAVE_SMTP, cred.SMTP, contrasena)


def borrar_contrasena_smtp():
    datos.credenciales().borrar(LLAVE_SMTP, cred.SMTP)


def vigencias():
    """Los clientes con fecha de vencimiento. Si el .cer esta a la mano se relee
    (no pide contraseña): al renovar en la misma ruta la fecha se actualiza."""
    catalogo, lista = datos.catalogo(), []
    for c in catalogo.listar():
        if not c["cer"]:
            continue
        vence = date.fromisoformat(c["vence"]) if c["vence"] else None
        try:
            cert = ef.leer_certificado(c["cer"])
        except ef.ErrorEfirma:
            cert = None
        if cert and cert.rfc == c["rfc"] and not cert.es_sello:
            actual = cert.vence.date()
            if actual != vence:
                catalogo.guardar(c["rfc"], cert.nombre, c["cer"], c["key"], actual)
                vence = actual
        if vence:
            lista.append(Vigencia(c["rfc"], c["nombre"], vence))
    return lista


def pendientes(hoy=None):
    """Las que estan en etapa de aviso y no se han marcado «enterado»."""
    hoy = hoy or date.today()
    cfg, almacen, lista = settings.get_avisos(), Almacen(), []
    for v in vigencias():
        etapa = reglas.etapa_actual(v.vence, hoy, cfg["meses"], cfg["dias"])
        if etapa and not almacen.enterado(v.rfc, v.vence, etapa):
            lista.append(Vigencia(v.rfc, v.nombre, v.vence, etapa))
    return sorted(lista, key=lambda v: v.vence)


def marcar_enterado(rfc, hoy=None):
    almacen = Almacen()
    for p in pendientes(hoy):
        if p.rfc == rfc:
            almacen.marcar_enterado(p.rfc, p.vence, p.etapa)


def texto_corto(lista, hoy):
    """Para la notificacion: caben pocos renglones."""
    renglones = [f"{p.rfc}: {reglas.cuando(p.vence, hoy)}" for p in lista[:3]]
    if len(lista) > 3:
        renglones.append(f"y {len(lista) - 3} más. Abre CFDI-app para verlas.")
    return "\n".join(renglones)


def revisar(hoy=None, notificar=None):
    """Manda lo que toque y aun no se haya mandado. `notificar(titulo, texto)`
    devuelve True si Windows lo mostro. Lo que falla no se anota, así que se
    reintenta en la siguiente corrida. Devuelve (enviados, errores)."""
    hoy = hoy or date.today()
    cfg, almacen = settings.get_avisos(), Almacen()
    lista, enviados, errores = pendientes(hoy), 0, []

    def nuevos(canal):
        return [p for p in lista
                if not almacen.enviado(p.rfc, p.vence, p.etapa, canal)]

    def anotar(avisados, canal):
        for p in avisados:
            almacen.anotar_envio(p.rfc, p.vence, p.etapa, canal)

    if cfg["notificacion"] and notificar:
        por_avisar = nuevos("windows")
        if por_avisar and notificar("e.firma por vencer", texto_corto(por_avisar, hoy)):
            anotar(por_avisar, "windows")
            enviados += 1

    correos = []        # (para, asunto, cuerpo, pendientes, canal)
    if cfg["destinatario"].strip():
        por_avisar = nuevos("correo")
        if por_avisar:
            correos.append((cfg["destinatario"], *correo.para_mi(por_avisar, hoy),
                            por_avisar, "correo"))
    for p in lista:
        direccion, avisar = almacen.contacto(p.rfc)
        # Al cliente, ya vencida, se le dice una sola vez; no cada mes.
        repetida = p.etapa.startswith(reglas.VENCIDA) and p.etapa != f"{reglas.VENCIDA}0"
        canal = f"cliente:{direccion.lower()}"
        if (avisar and direccion and not repetida
                and not almacen.enviado(p.rfc, p.vence, p.etapa, canal)):
            correos.append((direccion, *correo.para_cliente(p, hoy, cfg["firma"]),
                            [p], canal))

    if correos:
        contrasena = contrasena_smtp() if sys.platform == "win32" else ""
        for para, asunto, cuerpo, avisados, canal in correos:
            try:
                correo.enviar(cfg, contrasena, para, asunto, cuerpo)
            except Exception as error:      # avisar no debe tumbar la corrida
                errores.append(correo.explicar_error(error))
                continue
            anotar(avisados, canal)
            enviados += 1
        almacen.anotar_error(errores[0] if errores else "")

    for error in errores:
        log.error("Aviso no enviado: %s", error)
    log.info("Avisos de e.firma: %d pendientes, %d enviados, %d con error",
             len(lista), enviados, len(errores))
    return enviados, errores


def ejecutar_sin_ventana(argv):
    """Lo que corre la tarea programada: revisa, avisa y termina."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from cfdi_app.avisos import notificacion

    app = QApplication.instance() or QApplication(argv)
    app.setQuitOnLastWindowClosed(False)
    bandejas = []

    def notificar(titulo, texto):
        bandeja = notificacion.mostrar(titulo, texto)
        if bandeja:
            bandejas.append(bandeja)
        return bool(bandeja)

    try:
        revisar(notificar=notificar)
    except Exception:
        log.exception("Los avisos de e.firma fallaron")
        return 1
    if bandejas:
        QTimer.singleShot(notificacion.DURACION_MS + 2000, app.quit)
        app.exec()
    return 0
