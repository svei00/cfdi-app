"""scripts/limpiar_carpetas_vacias.py: borra solo carpetas sin ningun archivo."""
import importlib.util
import os
import sys

import pytest

from cfdi_app import settings

_RUTA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "scripts", "limpiar_carpetas_vacias.py")
_spec = importlib.util.spec_from_file_location("limpiar_carpetas_vacias", _RUTA)
limpiar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(limpiar)

RFC = "XAXX010101000"


def _carpeta(base, *partes):
    ruta = os.path.join(str(base), *partes)
    os.makedirs(ruta, exist_ok=True)
    return ruta


def _archivo(base, *partes):
    _carpeta(base, *partes[:-1])
    ruta = os.path.join(str(base), *partes)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("x")
    return ruta


def _arbol(base):
    """Todo lo que hay bajo `base`, como rutas relativas."""
    salida = set()
    for dirpath, dirs, files in os.walk(str(base)):
        for nombre in dirs + files:
            salida.add(os.path.relpath(os.path.join(dirpath, nombre), str(base))
                       .replace(os.sep, "/"))
    return salida


def _responder(monkeypatch, texto):
    monkeypatch.setattr("builtins.input", lambda _prompt="": texto)


@pytest.fixture
def boveda(tmp_path):
    raiz = tmp_path / "BovedaCFDI"
    _archivo(raiz, RFC, "Emitidas", "2026", "01", "a.xml")
    _archivo(raiz, RFC, "Recibidas", "2026", "02", "nota.pdf")
    _archivo(raiz, RFC, "Recibidas", "2026", "03", "desktop.ini")
    _carpeta(raiz, RFC, "Emitidas", "2026", "02")
    _carpeta(raiz, RFC, "Emitidas", "2027", "01")
    _carpeta(raiz, "Here")
    return raiz


VACIAS = {
    f"{RFC}/Emitidas/2026/02",
    f"{RFC}/Emitidas/2027",
    f"{RFC}/Emitidas/2027/01",
    "Here",
}


def test_simulacion_lista_y_no_borra(boveda, capsys):
    antes = _arbol(boveda)
    assert limpiar.main(["--boveda", str(boveda)]) == 0
    assert _arbol(boveda) == antes
    salida = capsys.readouterr().out
    for rel in VACIAS:
        assert f"  {rel.replace('/', os.sep)}\n" in salida
    assert "Carpetas vacías: 4 de" in salida
    assert "Simulación" in salida


def test_borrar_quita_solo_las_vacias(boveda, monkeypatch):
    antes = _arbol(boveda)
    _responder(monkeypatch, "BORRAR")
    assert limpiar.main(["--boveda", str(boveda), "--borrar"]) == 0
    assert _arbol(boveda) == antes - VACIAS


@pytest.mark.parametrize("respuesta", ["", "s", "si", "borrar"])
def test_sin_confirmacion_no_borra(boveda, monkeypatch, respuesta):
    antes = _arbol(boveda)
    _responder(monkeypatch, respuesta)
    assert limpiar.main(["--boveda", str(boveda), "--borrar"]) == 1
    assert _arbol(boveda) == antes


def test_sin_consola_no_borra(boveda, monkeypatch):
    def _eof(_prompt=""):
        raise EOFError

    antes = _arbol(boveda)
    monkeypatch.setattr("builtins.input", _eof)
    assert limpiar.main(["--boveda", str(boveda), "--borrar"]) == 1
    assert _arbol(boveda) == antes


def test_la_raiz_nunca_se_borra(tmp_path, monkeypatch):
    raiz = tmp_path / "BovedaCFDI"
    _carpeta(raiz, RFC, "Emitidas", "2026", "01")
    _responder(monkeypatch, "BORRAR")
    assert limpiar.main(["--boveda", str(raiz), "--borrar"]) == 0
    assert os.path.isdir(raiz)
    assert _arbol(raiz) == set()


def test_avisa_de_rfc_completo(tmp_path, capsys):
    raiz = tmp_path / "BovedaCFDI"
    _carpeta(raiz, RFC, "Emitidas")
    assert limpiar.main(["--boveda", str(raiz)]) == 0
    assert "OJO: 1 carpetas de RFC" in capsys.readouterr().out


def test_no_borra_si_no_parece_boveda(tmp_path, monkeypatch):
    raiz = tmp_path / "cualquier"
    _carpeta(raiz, "proyecto", "vacia")
    _responder(monkeypatch, "BORRAR")
    assert limpiar.main(["--boveda", str(raiz), "--borrar"]) == 2
    assert _arbol(raiz) == {"proyecto", "proyecto/vacia"}


def test_ruta_inexistente(tmp_path):
    assert limpiar.main(["--boveda", str(tmp_path / "no-existe")]) == 2


def test_sin_argumento_usa_la_boveda_de_la_app(boveda, monkeypatch, capsys):
    monkeypatch.setattr(settings, "get_vault_root", lambda: str(boveda))
    assert limpiar.main([]) == 0
    assert f"Bóveda: {boveda}" in capsys.readouterr().out


def test_carpeta_ilegible_se_conserva(boveda, monkeypatch):
    ilegible = os.path.join(str(boveda), RFC, "Emitidas", "2027", "01")
    real = os.scandir

    def _scandir(ruta):
        if ruta == ilegible:
            raise PermissionError(13, "Acceso denegado")
        return real(ruta)

    monkeypatch.setattr(limpiar.os, "scandir", _scandir)
    res = limpiar.analizar(str(boveda))
    assert len(res["errores"]) == 1
    assert ilegible not in res["vacias"]
    assert os.path.dirname(ilegible) not in res["vacias"]


def test_archivo_nuevo_entre_analisis_y_borrado_sobrevive(boveda):
    res = limpiar.analizar(str(boveda))
    nuevo = _archivo(boveda, RFC, "Emitidas", "2027", "01", "recien.xml")
    _, errores = limpiar.borrar(res["vacias"])
    assert os.path.isfile(nuevo)
    assert errores


def _enlazar(destino, enlace):
    """Junction en Windows (no pide privilegios), symlink en lo demas."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(destino, enlace)
    else:
        os.symlink(destino, enlace, target_is_directory=True)


def test_no_sigue_ni_borra_enlaces(tmp_path, monkeypatch):
    fuera = tmp_path / "fuera"
    _carpeta(fuera, "vacia-ajena")
    raiz = tmp_path / "BovedaCFDI"
    anio = _carpeta(raiz, RFC, "Emitidas", "2026")
    enlace = os.path.join(anio, "enlace")
    _enlazar(str(fuera), enlace)

    _responder(monkeypatch, "BORRAR")
    assert limpiar.main(["--boveda", str(raiz), "--borrar"]) == 0

    assert os.path.isdir(fuera / "vacia-ajena")
    assert os.path.isdir(enlace)
    assert limpiar.es_enlace(enlace)
