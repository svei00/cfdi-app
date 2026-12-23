"""Lo que los avisos recuerdan, en su propia base junto a settings.json:
que ya se mando (para no repetirlo), que el usuario marco «enterado» y a que
clientes se les avisa. Aqui no hay contraseñas (eso vive en credenciales.py)."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from cfdi_app import paths

DB_NAME = "avisos.sqlite"

# La fecha de vencimiento forma parte de cada llave: al renovar la e.firma
# cambia y los avisos empiezan de nuevo solos.
_ESQUEMA = """
CREATE TABLE IF NOT EXISTS enviados (
    rfc TEXT NOT NULL, vence TEXT NOT NULL, etapa TEXT NOT NULL,
    canal TEXT NOT NULL, cuando TEXT NOT NULL,
    PRIMARY KEY (rfc, vence, etapa, canal));
CREATE TABLE IF NOT EXISTS enterados (
    rfc TEXT NOT NULL, vence TEXT NOT NULL, etapa TEXT NOT NULL,
    PRIMARY KEY (rfc, vence, etapa));
CREATE TABLE IF NOT EXISTS contactos (
    rfc TEXT PRIMARY KEY, correo TEXT NOT NULL DEFAULT '',
    avisar INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
"""


class Almacen:
    def __init__(self, ruta=None):
        self.ruta = ruta or os.path.join(paths.BASE_APP_DIR, DB_NAME)
        os.makedirs(os.path.dirname(self.ruta) or ".", exist_ok=True)
        with self._conexion() as con:
            con.executescript(_ESQUEMA)

    @contextmanager
    def _conexion(self):
        con = sqlite3.connect(self.ruta)
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def _hay(self, consulta, valores):
        with self._conexion() as con:
            return con.execute(consulta, valores).fetchone() is not None

    def enviado(self, rfc, vence, etapa, canal):
        return self._hay("SELECT 1 FROM enviados WHERE rfc=? AND vence=? AND etapa=? "
                         "AND canal=?", (rfc, vence.isoformat(), etapa, canal))

    def anotar_envio(self, rfc, vence, etapa, canal):
        with self._conexion() as con:
            con.execute("INSERT OR IGNORE INTO enviados VALUES (?,?,?,?,?)",
                        (rfc, vence.isoformat(), etapa, canal,
                         datetime.now().isoformat(timespec="seconds")))

    def enterado(self, rfc, vence, etapa):
        return self._hay("SELECT 1 FROM enterados WHERE rfc=? AND vence=? AND etapa=?",
                         (rfc, vence.isoformat(), etapa))

    def marcar_enterado(self, rfc, vence, etapa):
        with self._conexion() as con:
            con.execute("INSERT OR IGNORE INTO enterados VALUES (?,?,?)",
                        (rfc, vence.isoformat(), etapa))

    def contacto(self, rfc):
        """(correo, avisar)."""
        with self._conexion() as con:
            fila = con.execute("SELECT correo, avisar FROM contactos WHERE rfc=?",
                               (rfc,)).fetchone()
        return (fila[0], bool(fila[1])) if fila else ("", False)

    def guardar_contacto(self, rfc, correo, avisar):
        with self._conexion() as con:
            con.execute("INSERT OR REPLACE INTO contactos VALUES (?,?,?)",
                        (rfc, correo.strip(), int(bool(avisar))))

    def quitar(self, rfc):
        with self._conexion() as con:
            for tabla in ("enviados", "enterados", "contactos"):
                con.execute(f"DELETE FROM {tabla} WHERE rfc=?", (rfc,))

    def ultimo_error(self):
        with self._conexion() as con:
            fila = con.execute("SELECT valor FROM estado WHERE clave='error'").fetchone()
        return fila[0] if fila else ""

    def anotar_error(self, texto):
        with self._conexion() as con:
            con.execute("INSERT OR REPLACE INTO estado VALUES ('error', ?)", (texto,))
