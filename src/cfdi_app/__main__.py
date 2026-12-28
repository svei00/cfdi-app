# --- cfdi_app/__main__.py ---
# Punto de entrada de la GUI: `python -m cfdi_app` o `pythonw -m cfdi_app`.
# Con `--avisos` solo revisa los vencimientos de e.firma y termina (la tarea
# programada de Windows).
import sys

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication

from cfdi_app import log_setup


def main():
    log_setup.setup_logging()

    if "--avisos" in sys.argv:
        from cfdi_app.avisos import servicio
        sys.exit(servicio.ejecutar_sin_ventana(sys.argv))

    from cfdi_app.ui.main_window import APP_TITLE, MainWindow

    # Lo exige Qt para poder cargar despues el navegador del portal del SAT.
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
