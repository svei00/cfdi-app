"""Bitacora de solicitudes de descarga (SQLite, junto a settings.json).

El SAT puede tardar de minutos a 72 horas en armar los paquetes, asi que lo
pedido se anota para retomarlo aunque se cierre la app. Aqui NO hay nada de la
e.firma: solo folios del SAT, periodos, conteos y el registro de consentimiento.
"""
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime

DB_NAME = "descargas_sat.sqlite"

POR_PEDIR = "por_pedir"     # anotada, todavia no se le manda al SAT
ENVIANDO = "enviando"       # mandandose: si la app muere aqui, no se sabe
EN_PROCESO = "en_proceso"   # el SAT la acepto y esta armando los paquetes
LISTA = "lista"             # paquetes disponibles, falta bajarlos o archivarlos
COMPLETA = "completa"       # todo quedo en la boveda
INCOMPLETA = "incompleta"   # se bajo, pero falta algo: ver el mensaje
VACIA = "vacia"             # el SAT no encontro CFDI en el periodo
FALLO = "fallo"             # hay que volver a pedirla
RECHAZADA = "rechazada"     # el SAT no la acepto (o no se pudo saber)
DIVIDIDA = "dividida"       # pasaba del tope: se pidio en partes
ACTIVAS = (POR_PEDIR, EN_PROCESO, LISTA)

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS solicitudes (
    id TEXT PRIMARY KEY, rfc TEXT NOT NULL, tipo TEXT NOT NULL,
    periodo TEXT NOT NULL, creada TEXT NOT NULL, actualizada TEXT NOT NULL,
    estado TEXT NOT NULL, mensaje TEXT NOT NULL DEFAULT '',
    num_cfdi INTEGER NOT NULL DEFAULT 0, paquetes TEXT NOT NULL DEFAULT '[]',
    archivados TEXT NOT NULL DEFAULT '[]', guardados INTEGER NOT NULL DEFAULT 0,
    existentes INTEGER NOT NULL DEFAULT 0, errores INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS consentimientos (
    rfc TEXT PRIMARY KEY, fecha TEXT NOT NULL, texto TEXT NOT NULL);
"""
_LISTAS = ("paquetes", "archivados")


class Bitacora:
    """Una conexion por operacion: la usan el hilo de descarga y la ventana."""

    def __init__(self, ruta):
        self.ruta = ruta
        os.makedirs(os.path.dirname(ruta) or ".", exist_ok=True)
        with self._conexion() as con:
            con.executescript(_ESQUEMA)

    @contextmanager
    def _conexion(self):
        con = sqlite3.connect(self.ruta)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            con.close()

    @staticmethod
    def _dict(fila):
        d = dict(fila)
        for campo in _LISTAS:
            d[campo] = json.loads(d[campo])
        return d

    def agregar(self, id_solicitud, rfc, tipo, periodo, ahora=None,
                estado=EN_PROCESO):
        ahora = (ahora or datetime.now()).isoformat(timespec="seconds")
        with self._conexion() as con:
            con.execute(
                "INSERT INTO solicitudes (id, rfc, tipo, periodo, creada, actualizada, "
                "estado) VALUES (?,?,?,?,?,?,?)",
                (id_solicitud, rfc, tipo, periodo, ahora, ahora, estado))

    def encolar(self, rfc, tipos, periodos):
        """Anota lo que se va a pedir ANTES de hablar con el SAT, para que nada
        se pierda al cerrar la app. Lo que ya esta pendiente no se repite.
        Devuelve (anotadas, ['Emitidas 2026-01', ...] que ya estaban)."""
        activas = {(s["tipo"], s["periodo"]) for s in self.activas(rfc)}
        anotadas, repetidas = 0, []
        for tipo in tipos:
            for periodo in periodos:
                if (tipo, periodo) in activas:
                    repetidas.append(f"{tipo} {periodo}")
                    continue
                self.agregar(f"local-{uuid.uuid4()}", rfc, tipo, periodo, estado=POR_PEDIR)
                activas.add((tipo, periodo))
                anotadas += 1
        return anotadas, repetidas

    def confirmar(self, id_temporal, id_sat):
        """El SAT la acepto: el folio provisional se cambia por el suyo."""
        with self._conexion() as con:
            con.execute(
                "UPDATE solicitudes SET id=?, estado=?, mensaje='', actualizada=? "
                "WHERE id=?", (id_sat, EN_PROCESO,
                               datetime.now().isoformat(timespec="seconds"), id_temporal))

    def cerrar_huerfanas(self):
        """Al arrancar: lo que quedo a medio enviar no tiene folio que revisar."""
        with self._conexion() as con:
            con.execute(
                "UPDATE solicitudes SET estado=?, mensaje=? WHERE estado=?",
                (RECHAZADA, "La app se cerró antes de saber si el SAT la aceptó. "
                            "Vuelve a pedirla.", ENVIANDO))

    def actualizar(self, id_solicitud, **campos):
        campos["actualizada"] = datetime.now().isoformat(timespec="seconds")
        for campo in _LISTAS:
            if campo in campos:
                campos[campo] = json.dumps(campos[campo])
        asignaciones = ", ".join(f"{c}=?" for c in campos)  # claves del codigo, no del usuario
        with self._conexion() as con:
            con.execute(f"UPDATE solicitudes SET {asignaciones} WHERE id=?",
                        (*campos.values(), id_solicitud))

    def listar(self, limite=1000):
        with self._conexion() as con:
            return [self._dict(f) for f in con.execute(
                "SELECT * FROM solicitudes ORDER BY creada DESC, rowid DESC LIMIT ?",
                (limite,))]

    def activas(self, rfc=None):
        """Las que faltan por terminar, de la mas antigua a la mas nueva."""
        sql = f"SELECT * FROM solicitudes WHERE estado IN ({','.join('?' * len(ACTIVAS))})"
        args = list(ACTIVAS)
        if rfc:
            sql, args = sql + " AND rfc=?", args + [rfc]
        with self._conexion() as con:
            return [self._dict(f) for f in con.execute(sql + " ORDER BY rowid", args)]

    def estados(self, ids):
        """{id: estado} de las pedidas, sin el limite de `listar`."""
        ids = list(ids)
        if not ids:
            return {}
        with self._conexion() as con:
            return dict(con.execute(
                f"SELECT id, estado FROM solicitudes WHERE id IN ({','.join('?' * len(ids))})",
                ids).fetchall())

    def previas(self, rfc, tipo, periodo):
        """Cuantas veces se ha pedido ya ese periodo."""
        with self._conexion() as con:
            return con.execute(
                "SELECT COUNT(*) FROM solicitudes WHERE rfc=? AND tipo=? AND periodo=?",
                (rfc, tipo, periodo)).fetchone()[0]

    # --- Consentimiento (ROADMAP §2.2: explicito y registrado) ---------------
    def registrar_consentimiento(self, rfc, texto):
        with self._conexion() as con:
            con.execute("INSERT OR IGNORE INTO consentimientos VALUES (?,?,?)",
                        (rfc, datetime.now().isoformat(timespec="seconds"), texto))

    def tiene_consentimiento(self, rfc):
        with self._conexion() as con:
            return con.execute("SELECT 1 FROM consentimientos WHERE rfc=?",
                               (rfc,)).fetchone() is not None
