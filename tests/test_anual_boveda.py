"""La casilla de la declaracion anual junto a «Guardar Excel…» en Mi Boveda."""
import os
import time

import openpyxl
import pytest

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

import anual_sintetico as sint  # noqa: E402
from cfdi_app import core, settings  # noqa: E402
from cfdi_app.ui.anual_boveda import sujeto_de  # noqa: E402
from cfdi_app.ui.main_window import MainWindow  # noqa: E402
from cfdi_app.ui.state import AppState  # noqa: E402

_app = QApplication.instance() or QApplication([])


def carpeta(raiz, rfc, tipo, anio, mes):
    return os.path.join(str(raiz), rfc, tipo, anio, mes)


@pytest.mark.parametrize("partes, esperado", [
    ([(sint.RFC, "Recibidas", "2026", "01"), (sint.RFC, "Recibidas", "2026", "02")],
     (sint.RFC, [2026])),
    ([(sint.RFC, "Recibidas", "2025", "01"), (sint.RFC, "Recibidas", "2026", "01")],
     (sint.RFC, [2025, 2026])),
    ([("ABC900101AAA", "Recibidas", "2026", "01")], ("", [])),   # persona moral
    ([(sint.RFC, "Emitidas", "2026", "01")], ("", [])),
    ([(sint.RFC, "Recibidas", "2026", "01"),
      ("GOCH800101AAA", "Recibidas", "2026", "01")], ("", [])),
])
def test_de_quien_es_lo_cargado(tmp_path, partes, esperado):
    carpetas = [carpeta(tmp_path, *p) for p in partes]
    assert sujeto_de(carpetas, str(tmp_path)) == esperado


def test_una_carpeta_suelta_no_aplica(tmp_path):
    assert sujeto_de([str(tmp_path / "otra")], str(tmp_path / "boveda")) == ("", [])


def test_guardar_excel_con_la_casilla_trae_las_hojas_de_la_anual(tmp_path, monkeypatch):
    raiz = tmp_path / "boveda"
    mes = raiz / sint.RFC / "Recibidas" / "2026" / "01"
    mes.mkdir(parents=True)
    (mes / "uno.xml").write_text("<x/>", encoding="utf-8")
    monkeypatch.setenv("CFDI_LEYES_MX", str(tmp_path / "no_hay"))
    monkeypatch.setattr(settings, "get_vault_root", lambda: str(raiz))
    monkeypatch.setattr(settings, "get_verificar_sat_al_cargar", lambda: False)
    monkeypatch.setattr(core, "process_paths",
                        lambda carpetas, **_: sint.resultado()
                        if any("2026" in c for c in carpetas)
                        else core.ProcessResult())
    destino = str(tmp_path / "con_anual.xlsx")
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (destino, "")))
    ventana = MainWindow()
    assert ventana.anual_check.isHidden()

    ventana._carga_en_curso = [str(mes)]
    ventana._last_result = sint.resultado()
    ventana._apply_state(AppState.DONE)
    assert not ventana.anual_check.isHidden() and ventana.anual_check.isEnabled()
    assert not ventana.anual_check.isChecked()

    ventana.anual_check.setChecked(True)
    ventana.save_btn.click()
    limite = time.time() + 30
    while ventana._anual.ocupado and time.time() < limite:
        _app.processEvents()
        time.sleep(0.01)
    assert ventana.anual_estado.text().startswith("✓"), ventana.anual_estado.text()
    assert any(h.startswith("Anual") for h in openpyxl.load_workbook(destino).sheetnames)
    assert ventana.open_btn.isEnabled() and ventana.save_btn.isEnabled()
    ventana.close()
    ventana.deleteLater()
