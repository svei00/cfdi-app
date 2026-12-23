"""Flujo completo: pedir al SAT -> esperar -> bajar paquetes -> archivar.

`solicitar` y `revisar` corren en un hilo aparte (ui/descarga_worker.py) y se
pueden repetir sin riesgo: todo avance queda en la bitacora y un paquete ya
bajado no se vuelve a pedir (el SAT solo lo entrega dos veces).
"""
import calendar
import logging
import os
from datetime import datetime, time, timedelta, timezone

from cfdi_app.sat_descarga import archivador, periodos
from cfdi_app.sat_descarga import solicitudes as sol
from cfdi_app.sat_descarga.cliente import ErrorAcceso, ErrorRed, ErrorSat
from cfdi_app.sat_descarga.soap import RespuestaInvalida

logger = logging.getLogger(__name__)

ANIOS_ATRAS = 6  # limite del SAT: la fecha de hoy, seis años atras
_HORA_CENTRO = timezone(timedelta(hours=-6))  # sin horario de verano desde 2022

_ACEPTADA = 5000
_AGOTADA, _DUPLICADA = 5002, 5005
_TOPE, _SIN_DATOS = 5003, 5004
_ERROR_INTERNO_SAT = 404
_LIMITE_DIARIO = 5011  # de descargas por dia: se reintenta, no es falla
_MENSAJES_ESTADO = {
    _AGOTADA: "El SAT ya no acepta más solicitudes de este periodo exacto. Vuelve a pedirlo.",
    _TOPE: "El periodo supera el máximo de CFDI por solicitud del SAT (200 mil).",
}


def ahora_centro():
    return datetime.now(_HORA_CENTRO).replace(tzinfo=None, microsecond=0)


def ventana(periodo, variante=0, ahora=None):
    """(inicio, fin) de un periodo (ver periodos.py), sin pasar de ahora ni del
    limite de 6 años.

    El SAT solo admite dos solicitudes de por vida con parametros IDENTICOS.
    `variante` mueve el fin unos segundos para que volver a pedir un periodo sea
    otra solicitud: en uno ya cerrado hacia adelante (nunca pierde CFDI)."""
    ahora = ahora or ahora_centro()
    desde, hasta = periodos.limites(periodo)
    inicio = datetime.combine(desde, time())
    fin = datetime.combine(hasta, time(23, 59, 59))
    fin += timedelta(seconds=variante)
    if fin > ahora:
        fin = ahora - timedelta(seconds=60 + variante)
    dia = min(ahora.day, calendar.monthrange(ahora.year - ANIOS_ATRAS, ahora.month)[1])
    inicio = max(inicio, datetime(ahora.year - ANIOS_ATRAS, ahora.month, dia))
    if fin - inicio < timedelta(seconds=2):
        raise ValueError(
            f"El periodo {periodos.texto(periodo)} está fuera de lo que entrega el SAT.")
    return inicio, fin


class ServicioDescarga:
    def __init__(self, cliente, bitacora, boveda, carpeta_paquetes,
                 on_log=None, cancelado=None, on_avance=None):
        self.cliente = cliente
        self.rfc = cliente.efirma.rfc
        self.bitacora = bitacora
        self.boveda = boveda
        self.carpeta_paquetes = carpeta_paquetes
        self._on_log = on_log or (lambda _texto: None)
        # (texto, hechos, total) del paso en curso; total 0 = no se puede medir.
        self._avance = on_avance or (lambda _texto, _hechos, _total: None)
        self._cancelado = cancelado or (lambda: False)
        self._indices = {}

    def _log(self, texto):
        logger.info("%s · %s", self.rfc, texto)  # nada de la e.firma pasa por aqui
        self._on_log(texto)

    # --- Pedir ----------------------------------------------------------------
    def solicitar(self, tipos, periodos_pedidos):
        """Anota y manda una solicitud por periodo y direccion. Devuelve cuantas
        acepto el SAT."""
        _anotadas, repetidas = self.bitacora.encolar(self.rfc, tipos, periodos_pedidos)
        for nombre in repetidas:
            self._log(f"{nombre}: ya estaba pedido, sigue en espera.")
        return self.enviar_cola()

    def enviar_cola(self):
        """Manda lo anotado que aun no llega al SAT. Si no hay red, lo que falta
        se queda anotado para la siguiente revision."""
        cola = [s for s in self.bitacora.activas(self.rfc) if s["estado"] == sol.POR_PEDIR]
        aceptadas = 0
        for i, s in enumerate(cola):
            if self._cancelado():
                break
            nombre = f"{s['tipo']} {s['periodo']}"
            self._avance(f"Pidiendo al SAT {nombre} ({i + 1} de {len(cola)})…",
                         i, len(cola))
            previas = self.bitacora.previas(self.rfc, s["tipo"], s["periodo"]) - 1
            self.bitacora.actualizar(s["id"], estado=sol.ENVIANDO)
            try:
                respuesta = self._pedir(s["tipo"], s["periodo"], previas)
            except ErrorRed as exc:
                self._anotar(s, nombre, f"{exc} Se reintenta.", estado=sol.POR_PEDIR)
                break
            except ErrorAcceso as exc:     # el resto fallaria igual
                self._anotar(s, nombre, str(exc), estado=sol.RECHAZADA)
                for resto in cola[i + 1:]:
                    self.bitacora.actualizar(
                        resto["id"], estado=sol.RECHAZADA, mensaje=f"No se pidió: {exc}")
                break
            except (ErrorSat, RespuestaInvalida, ValueError) as exc:
                self._anotar(s, nombre, str(exc), estado=sol.RECHAZADA)
                continue
            if respuesta["codigo"] == _ACEPTADA and respuesta["id_solicitud"]:
                self.bitacora.confirmar(s["id"], respuesta["id_solicitud"])
                aceptadas += 1
                self._log(f"{nombre}: solicitud aceptada por el SAT.")
            elif not (respuesta["codigo"] == _TOPE and self._dividir(s, nombre)):
                self._anotar(
                    s, nombre, f"El SAT la rechazó: {respuesta['mensaje']} "
                               f"(código {respuesta['codigo']}).", estado=sol.RECHAZADA)
        return aceptadas

    def _dividir(self, s, nombre):
        """El periodo pasa del tope de CFDI: se anota en partes mas chicas."""
        partes = periodos.dividir(s["periodo"], ahora_centro().date())
        validas = []
        for parte in partes:
            try:
                ventana(parte)
                validas.append(parte)
            except ValueError:
                continue
        if not validas:
            return False
        self.bitacora.encolar(self.rfc, [s["tipo"]], validas)
        self._anotar(s, nombre, "Pasa del máximo del SAT: se pide en partes.",
                     estado=sol.DIVIDIDA)
        return True

    def _pedir(self, tipo, periodo, previas):
        for extra in range(3):  # el mismo mes pudo pedirse desde otro programa
            respuesta = self.cliente.solicitar(tipo, *ventana(periodo, previas + extra))
            if respuesta["codigo"] not in (_AGOTADA, _DUPLICADA):
                break
        return respuesta

    # --- Revisar, bajar y archivar ---------------------------------------------
    def revisar(self):
        """Avanza todo lo pendiente de este RFC. Devuelve los XML nuevos."""
        nuevos = 0
        self.enviar_cola()
        pendientes = [s for s in self.bitacora.activas(self.rfc)
                      if s["estado"] != sol.POR_PEDIR]
        for i, s in enumerate(pendientes):
            if self._cancelado():
                break
            nombre = f"{s['tipo']} {s['periodo']}"
            try:
                if s["estado"] == sol.EN_PROCESO:
                    self._avance(f"Preguntando al SAT por {nombre} "
                                 f"({i + 1} de {len(pendientes)})…", i, len(pendientes))
                    s = self._verificar(s, nombre)
                if s["estado"] == sol.LISTA:
                    nuevos += self._bajar(s, nombre)
            except (ErrorRed, ErrorAcceso) as exc:
                self._log(f"{nombre}: {exc}")
                break
            except (ErrorSat, RespuestaInvalida, archivador.PaqueteDanado) as exc:
                self._anotar(s, nombre, str(exc))
            except OSError as exc:
                logger.exception("Error de disco archivando %s", nombre)
                self._anotar(s, nombre, f"No se pudo escribir en la bóveda: {exc.strerror}. "
                                        "Se reintenta en la próxima revisión.")
        if not self._cancelado():
            self.enviar_cola()   # partes de algo que se dividio
        return nuevos

    def _anotar(self, s, nombre, mensaje, **campos):
        self.bitacora.actualizar(s["id"], mensaje=mensaje, **campos)
        self._log(f"{nombre}: {mensaje}")

    def _verificar(self, s, nombre):
        v = self.cliente.verificar(s["id"])
        if v["codigo"] not in (_ACEPTADA, _SIN_DATOS):
            estado = s["estado"] if v["codigo"] == _ERROR_INTERNO_SAT else sol.FALLO
            self._anotar(s, nombre, f"{v['mensaje']} (código {v['codigo']})", estado=estado)
            return {**s, "estado": estado}

        if _SIN_DATOS in (v["codigo"], v["codigo_estado"]):
            estado, mensaje = sol.VACIA, "Sin CFDI en el periodo."
        elif v["estado"] == 3 and v["paquetes"]:
            estado, mensaje = sol.LISTA, f"{v['num_cfdi']} CFDI listos para bajar."
        elif v["estado"] == 3 and not v["num_cfdi"]:
            estado, mensaje = sol.VACIA, "Sin CFDI en el periodo."
        elif v["estado"] in (4, 5, 6):
            estado = sol.FALLO
            mensaje = _MENSAJES_ESTADO.get(v["codigo_estado"]) or {
                4: "El SAT tuvo un error al procesarla. Vuelve a pedirla.",
                5: "El SAT rechazó la solicitud. Vuelve a pedirla.",
                6: "Venció antes de bajarse (72 horas). Vuelve a pedirla."}[v["estado"]]
        else:
            estado, mensaje = sol.EN_PROCESO, "El SAT la está preparando."
        if estado == sol.FALLO and v["codigo_estado"] == _TOPE and self._dividir(s, nombre):
            return {**s, "estado": sol.DIVIDIDA}
        campos = {"estado": estado, "num_cfdi": v["num_cfdi"], "paquetes": v["paquetes"]}
        if estado == sol.EN_PROCESO:   # sin novedad: no llenar el registro
            self.bitacora.actualizar(s["id"], mensaje=mensaje, **campos)
        else:
            self._anotar(s, nombre, mensaje, **campos)
        return {**s, **campos}

    def _bajar(self, s, nombre):
        nuevos = 0
        archivados = list(s["archivados"])
        totales = {k: s[k] for k in ("guardados", "existentes", "errores")}
        for i, id_paquete in enumerate(s["paquetes"], start=1):
            if id_paquete in archivados:
                continue
            if self._cancelado():
                return nuevos
            paso = f"{nombre}: paquete {i} de {len(s['paquetes'])}"
            self._log(f"{paso}…")
            ruta = os.path.join(self.carpeta_paquetes, os.path.basename(id_paquete) + ".zip")
            if not os.path.isfile(ruta):
                self._avance(f"Bajando del SAT {paso}…", 0, 0)
                if not self._descargar(s, nombre, id_paquete, ruta):
                    return nuevos
            with open(ruta, "rb") as f:
                datos = f.read()
            self._avance(f"{paso}: revisando lo que ya tienes en la bóveda…", 0, 0)
            try:
                r = archivador.archivar_zip(
                    datos, self.boveda, self.rfc, s["tipo"], self._indice(s["tipo"]),
                    on_avance=lambda k, n, donde=f"{nombre}, paquete {i} de "
                        f"{len(s['paquetes'])}": self._avance(
                            f"Guardando XML: {k} de {n} ({donde})", k, n))
            except archivador.PaqueteDanado:
                os.remove(ruta)  # la siguiente revision lo vuelve a bajar
                raise
            nuevos += r["guardados"]
            totales["guardados"] += r["guardados"]
            totales["existentes"] += r["existentes"]
            totales["errores"] += len(r["problemas"])
            archivados.append(id_paquete)
            self.bitacora.actualizar(s["id"], archivados=archivados, **totales)
            for problema in r["problemas"]:
                self._log(f"   No se archivó {problema}")
            if r["problemas"]:
                self._log(f"   El paquete original quedó en: {ruta}")
            else:
                os.remove(ruta)

        mensaje = f"{totales['guardados']} nuevos, {totales['existentes']} ya estaban"
        if totales["errores"]:
            mensaje += f", {totales['errores']} sin archivar"
        faltan = s["num_cfdi"] - sum(totales.values())
        if faltan > 0:
            mensaje += f". OJO: el SAT anunció {s['num_cfdi']}, faltan {faltan}"
        estado = sol.INCOMPLETA if totales["errores"] or faltan > 0 else sol.COMPLETA
        self._anotar(s, nombre, mensaje + ".", estado=estado)
        return nuevos

    def _descargar(self, s, nombre, id_paquete, ruta):
        """Baja el ZIP a disco ANTES de abrirlo: si algo falla despues, no se
        gasta la segunda (y ultima) descarga que permite el SAT."""
        r = self.cliente.descargar(id_paquete)
        if r["codigo"] != _ACEPTADA or not r["zip"]:
            transitorio = r["codigo"] in (_ACEPTADA, _ERROR_INTERNO_SAT, _LIMITE_DIARIO)
            self._anotar(
                s, nombre, f"El SAT no entregó el paquete: {r['mensaje']} "
                           f"(código {r['codigo']})."
                           + ("" if transitorio else " Vuelve a pedir el periodo."),
                estado=sol.LISTA if transitorio else sol.FALLO)
            return False
        os.makedirs(self.carpeta_paquetes, exist_ok=True)
        with open(ruta + ".tmp", "wb") as f:
            f.write(r["zip"])
        os.replace(ruta + ".tmp", ruta)
        return True

    def _indice(self, tipo):
        if tipo not in self._indices:
            self._indices[tipo] = archivador.indice_uuid(self.boveda, self.rfc, tipo)
        return self._indices[tipo]
