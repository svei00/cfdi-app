"""El UNICO archivo que toca contraseñas guardadas (CIEC, la del correo de los
avisos y, solo si el programador lo enciende, la de la e.firma).

Se cifran con DPAPI de Windows: solo las abre el mismo usuario de Windows en la
misma PC. Nada de aqui se escribe en logs ni viaja a ningun lado.
"""
import ctypes
import os
import sqlite3
import sys
from contextlib import contextmanager

DB_NAME = "credenciales.sqlite"
CIEC, EFIRMA, SMTP = "ciec", "efirma", "smtp"

_SIN_INTERFAZ = 0x1  # CRYPTPROTECT_UI_FORBIDDEN
_ESQUEMA = """
CREATE TABLE IF NOT EXISTS credenciales (
    rfc TEXT NOT NULL, tipo TEXT NOT NULL, secreto BLOB NOT NULL,
    PRIMARY KEY (rfc, tipo));
"""


class ErrorCredencial(Exception):
    pass


def disponible():
    return sys.platform == "win32"


class _Blob(ctypes.Structure):
    _fields_ = [("tam", ctypes.c_uint32), ("datos", ctypes.POINTER(ctypes.c_char))]


def _blob(datos):
    buffer = ctypes.create_string_buffer(datos, len(datos))
    return _Blob(len(datos), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _dpapi(datos, contexto, proteger):
    if not disponible():
        raise ErrorCredencial("Guardar contraseñas requiere Windows.")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    funcion = crypt32.CryptProtectData if proteger else crypt32.CryptUnprotectData
    funcion.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                        ctypes.POINTER(_Blob)]
    funcion.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    entrada, _e = _blob(datos)
    entropia, _c = _blob(contexto)
    salida = _Blob()
    if not funcion(ctypes.byref(entrada), None, ctypes.byref(entropia), None, None,
                   _SIN_INTERFAZ, ctypes.byref(salida)):
        raise ErrorCredencial("Windows no pudo cifrar o abrir la contraseña.")
    try:
        return ctypes.string_at(salida.datos, salida.tam)
    finally:
        kernel32.LocalFree(salida.datos)


class Credenciales:
    def __init__(self, ruta):
        self.ruta = ruta
        os.makedirs(os.path.dirname(ruta) or ".", exist_ok=True)
        with self._conexion() as con:
            con.executescript(_ESQUEMA)

    @contextmanager
    def _conexion(self):
        con = sqlite3.connect(self.ruta)
        try:
            con.execute("PRAGMA secure_delete = ON")  # lo borrado se sobrescribe
            yield con
            con.commit()
        finally:
            con.close()

    @staticmethod
    def _contexto(rfc, tipo):
        return f"cfdi-app:{rfc}:{tipo}".encode()

    def guardar(self, rfc, tipo, secreto):
        cifrado = _dpapi(secreto.encode("utf-8"), self._contexto(rfc, tipo), True)
        with self._conexion() as con:
            con.execute("INSERT OR REPLACE INTO credenciales VALUES (?,?,?)",
                        (rfc, tipo, cifrado))

    def leer(self, rfc, tipo):
        """La contraseña, o None si no hay o ya no se puede abrir (otra PC u
        otro usuario de Windows)."""
        with self._conexion() as con:
            fila = con.execute("SELECT secreto FROM credenciales WHERE rfc=? AND tipo=?",
                               (rfc, tipo)).fetchone()
        if not fila:
            return None
        try:
            return _dpapi(fila[0], self._contexto(rfc, tipo), False).decode("utf-8")
        except ErrorCredencial:
            return None

    def tiene(self, rfc, tipo):
        with self._conexion() as con:
            return con.execute("SELECT 1 FROM credenciales WHERE rfc=? AND tipo=?",
                               (rfc, tipo)).fetchone() is not None

    def borrar(self, rfc, tipo=None):
        with self._conexion() as con:
            if tipo is None:
                con.execute("DELETE FROM credenciales WHERE rfc=?", (rfc,))
            else:
                con.execute("DELETE FROM credenciales WHERE rfc=? AND tipo=?", (rfc, tipo))

    def borrar_tipo(self, tipo):
        with self._conexion() as con:
            con.execute("DELETE FROM credenciales WHERE tipo=?", (tipo,))
