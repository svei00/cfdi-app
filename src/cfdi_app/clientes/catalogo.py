"""Catalogo de clientes (RFC, nombre y RUTAS de su e.firma), en SQLite junto a
settings.json. Los .cer y .key se quedan donde el usuario los tiene; aqui no
hay ninguna contraseña (eso vive en credenciales.py)."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

DB_NAME = "clientes.sqlite"

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS clientes (
    rfc TEXT PRIMARY KEY, nombre TEXT NOT NULL DEFAULT '',
    cer TEXT NOT NULL DEFAULT '', key TEXT NOT NULL DEFAULT '',
    vence TEXT NOT NULL DEFAULT '', creado TEXT NOT NULL);
"""


class Catalogo:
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

    def listar(self):
        with self._conexion() as con:
            return [dict(f) for f in con.execute("SELECT * FROM clientes ORDER BY rfc")]

    def obtener(self, rfc):
        with self._conexion() as con:
            fila = con.execute("SELECT * FROM clientes WHERE rfc=?", (rfc,)).fetchone()
        return dict(fila) if fila else None

    def guardar(self, rfc, nombre, cer, key, vence):
        """Alta o actualizacion. `vence` es una fecha (date) o ''."""
        vence = vence.isoformat()[:10] if vence else ""
        with self._conexion() as con:
            con.execute(
                "INSERT INTO clientes VALUES (?,?,?,?,?,?) ON CONFLICT(rfc) DO UPDATE SET "
                "nombre=excluded.nombre, cer=excluded.cer, key=excluded.key, "
                "vence=excluded.vence",
                (rfc, nombre, cer, key, vence,
                 datetime.now().isoformat(timespec="seconds")))

    def quitar(self, rfc):
        """Solo lo saca del catalogo: sus XML de la boveda no se tocan."""
        with self._conexion() as con:
            con.execute("DELETE FROM clientes WHERE rfc=?", (rfc,))

    def importar(self, efirmas, leer_certificado):
        """Las e.firmas usadas antes del catalogo ({rfc: {cer, key}}) pasan
        solas. Un certificado que ya no se puede leer entra sin nombre."""
        conocidos = {c["rfc"] for c in self.listar()}
        for rfc, rutas in efirmas.items():
            if rfc in conocidos:
                continue
            try:
                cert = leer_certificado(rutas["cer"])
                nombre, vence = cert.nombre, cert.vence
            except Exception:
                nombre, vence = "", ""
            self.guardar(rfc, nombre, rutas["cer"], rutas["key"], vence)
