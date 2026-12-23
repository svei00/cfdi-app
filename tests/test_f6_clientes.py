"""F6: catalogo de clientes y contraseñas cifradas (datos inventados)."""
import os
from datetime import date

import pytest

import efirma_sintetica as fs
from cfdi_app import paths, settings
from cfdi_app.clientes import credenciales as cred
from cfdi_app.clientes import datos

SECRETO = "Ci3c-Sup3r-Secreta"
solo_windows = pytest.mark.skipif(not cred.disponible(), reason="DPAPI es de Windows")


def _disco():
    total = b""
    for raiz, _d, archivos in os.walk(paths.BASE_APP_DIR):
        for nombre in archivos:
            with open(os.path.join(raiz, nombre), "rb") as f:
                total += f.read()
    return total


@solo_windows
def test_la_ciec_se_guarda_cifrada_y_solo_para_su_rfc():
    c = datos.credenciales()
    c.guardar(fs.RFC, cred.CIEC, SECRETO)
    assert c.leer(fs.RFC, cred.CIEC) == SECRETO
    assert SECRETO.encode() not in _disco()
    assert c.leer("BBB010101BBB", cred.CIEC) is None
    c.borrar(fs.RFC, cred.CIEC)
    assert not c.tiene(fs.RFC, cred.CIEC)


@solo_windows
def test_sin_la_opcion_del_programador_se_borran_las_de_la_efirma():
    c = datos.credenciales()
    c.guardar(fs.RFC, cred.EFIRMA, SECRETO)
    c.guardar(fs.RFC, cred.CIEC, SECRETO)
    settings.save({**settings.load(), "recordar_efirma": True})
    datos.aplicar_opcion_de_recordar()
    assert c.tiene(fs.RFC, cred.EFIRMA)
    settings.save({**settings.load(), "recordar_efirma": False})
    datos.aplicar_opcion_de_recordar()
    assert not c.tiene(fs.RFC, cred.EFIRMA) and c.tiene(fs.RFC, cred.CIEC)


def test_las_efirmas_de_antes_pasan_al_catalogo_y_quitar_no_las_revive(tmp_path):
    cer, key = fs.crear(tmp_path)
    settings.set_efirma(fs.RFC, cer, key)
    fila = datos.catalogo().obtener(fs.RFC)
    assert fila["cer"] == cer and fila["nombre"] and fila["vence"] > str(date.today())
    datos.quitar_cliente(fs.RFC)
    assert datos.catalogo().listar() == []
