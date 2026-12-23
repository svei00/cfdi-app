"""«¿De cuándo?»: año, mes(es) o días de un mes, o todo de golpe."""
import calendar
from datetime import date

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from cfdi_app import settings
from cfdi_app.sat_descarga import periodos, servicio
from cfdi_app.ui import estilo

_DIAS_SEMANA = "LMMJVSD"


class SelectorPeriodo(QWidget):
    cambiado = Signal()

    def __init__(self, hoy=None, parent=None):
        super().__init__(parent)
        self.hoy = hoy or servicio.ahora_centro().date()
        self.anios = list(range(self.hoy.year, self.hoy.year - servicio.ANIOS_ATRAS - 1, -1))
        self.anio = self.hoy.year
        self.marcados = set()      # {(año, mes)}
        self.rango = None          # (primer día, último día) del único mes marcado
        self._falta_el_ultimo = False
        self._hechos = set()
        self._build_ui()
        self._pintar()

    # --- Interfaz -------------------------------------------------------------
    def _build_ui(self):
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(8)
        self.elegir_btn = estilo.boton("Elegir año, mes o días", "seg", True)
        self.todo_btn = estilo.boton("Todo de golpe", "seg", True)
        self.elegir_btn.setChecked(True)
        self.elegir_btn.clicked.connect(lambda: self.poner_todo(False))
        self.todo_btn.clicked.connect(lambda: self.poner_todo(True))
        raiz.addLayout(estilo.fila(self.elegir_btn, self.todo_btn, None, espacio=6))
        self.todo_btn.setVisible(settings.get_descarga_total_enabled())

        self.panel_elegir = QWidget()
        rejilla = QGridLayout(self.panel_elegir)
        rejilla.setContentsMargins(0, 4, 0, 0)
        rejilla.setColumnMinimumWidth(0, 40)
        rejilla.setColumnStretch(1, 1)
        rejilla.setVerticalSpacing(8)

        rejilla.addWidget(estilo.label("Año"), 0, 0)
        linea = QHBoxLayout()
        self.anio_btns = {}
        for anio in self.anios:
            b = estilo.boton(str(anio), "chip", True)
            b.clicked.connect(lambda _c=False, a=anio: self.poner_anio(a))
            linea.addWidget(b)
            self.anio_btns[anio] = b
        rejilla.addLayout(linea, 0, 1)

        rejilla.addWidget(estilo.label("Mes"), 1, 0)
        linea = QHBoxLayout()
        self.mes_btns = []
        for numero, nombre in enumerate(periodos.MESES, start=1):
            b = estilo.boton(nombre, "chip", True)
            b.clicked.connect(lambda _c=False, m=numero: self.alternar_mes(m))
            linea.addWidget(b)
            self.mes_btns.append(b)
        self.anio_completo_btn = estilo.boton("Todo el año", "chip")
        self.anio_completo_btn.clicked.connect(self.alternar_anio_completo)
        linea.addWidget(self.anio_completo_btn)
        rejilla.addLayout(linea, 1, 1)

        self.panel_dias = QWidget()
        dias = QGridLayout(self.panel_dias)
        dias.setContentsMargins(0, 0, 0, 0)
        dias.setSpacing(3)
        self.semana_labels, self.dia_btns = [], []
        for i in range(31):
            letra = estilo.label("", "nota")
            letra.setAlignment(Qt.AlignCenter)
            b = estilo.boton(str(i + 1), "dia", True)
            b.setMinimumWidth(22)
            b.clicked.connect(lambda _c=False, d=i + 1: self.elegir_dia(d))
            dias.addWidget(letra, 0, i)
            dias.addWidget(b, 1, i)
            self.semana_labels.append(letra)
            self.dia_btns.append(b)
        self.mes_completo_btn = estilo.boton("Mes completo")
        self.mes_completo_btn.clicked.connect(self.mes_completo)
        self.dias_label = estilo.label("Días")
        rejilla.addWidget(self.dias_label, 2, 0, Qt.AlignBottom)
        rejilla.addWidget(self.panel_dias, 2, 1)
        self.dias_nota = estilo.label(
            "Clic en el primer día y clic en el último. Un solo clic baja un solo día.",
            "nota")
        self.fila_nota = QWidget()
        linea = QHBoxLayout(self.fila_nota)
        linea.setContentsMargins(0, 0, 0, 0)
        linea.addWidget(self.dias_nota, 1)
        linea.addWidget(self.mes_completo_btn)
        rejilla.addWidget(self.fila_nota, 3, 1)
        self.ayuda_label = estilo.label(
            "✓ = ya lo descargaste completo. Puedes marcar meses de varios años. "
            "Si marcas un solo mes, aquí podrás elegir días.", "nota", True)
        rejilla.addWidget(self.ayuda_label, 4, 1)
        raiz.addWidget(self.panel_elegir)

        self.panel_todo, caja = estilo.tarjeta("aviso", (18, 14, 18, 14))
        caja.addWidget(estilo.label("Todo lo que el SAT conserva de este cliente", "fuerte"))
        inicio = servicio.ventana(str(self.anios[-1]))[0]
        caja.addWidget(estilo.label(
            f"Desde el {inicio:%d/%m/%Y} hasta hoy. Es la opción para un cliente nuevo.",
            "", True))
        linea = QHBoxLayout()
        for anio in reversed(self.anios):
            nota = (f"desde {inicio.day}/{periodos.MESES[inicio.month - 1].lower()}"
                    if anio == self.anios[-1]
                    else "hasta hoy" if anio == self.hoy.year else "completo")
            casilla, dentro = estilo.tarjeta("aviso", (4, 6, 4, 6), 0)
            for texto, nombre in ((str(anio), "fuerte"), (nota, "nota")):
                w = estilo.label(texto, nombre)
                w.setAlignment(Qt.AlignCenter)
                dentro.addWidget(w)
            linea.addWidget(casilla)
        caja.addLayout(linea)
        caja.addWidget(estilo.label(
            "Se pide un año a la vez, por separado para emitidas y recibidas. Si un año "
            "trae demasiados CFDI, la app lo divide sola en meses. Lo que ya tienes en "
            "la bóveda no se duplica.", "nota", True))
        raiz.addWidget(self.panel_todo)

    # --- Estado -----------------------------------------------------------------
    def _disponible(self, anio, mes):
        try:
            servicio.ventana(periodos.mes(anio, mes))
            return True
        except ValueError:
            return False

    @property
    def es_todo(self):
        return self.todo_btn.isChecked()

    def poner_todo(self, todo):
        self.todo_btn.setChecked(todo)
        self.elegir_btn.setChecked(not todo)
        self._pintar()

    def poner_anio(self, anio):
        self.anio = anio
        self._pintar()

    def alternar_mes(self, mes):
        self.marcados ^= {(self.anio, mes)}
        self.rango = None
        self._pintar()

    def alternar_anio_completo(self):
        todos = {(self.anio, m) for m in range(1, 13) if self._disponible(self.anio, m)}
        self.marcados = (self.marcados - todos if todos <= self.marcados
                         else self.marcados | todos)
        self.rango = None
        self._pintar()

    def elegir_dia(self, dia):
        if self.rango and self._falta_el_ultimo:
            self.rango = tuple(sorted((self.rango[0], dia)))
            self._falta_el_ultimo = False
        else:
            self.rango = (dia, dia)
            self._falta_el_ultimo = True
        self._pintar()

    @Slot()
    def mes_completo(self):
        self.rango = None
        self._pintar()

    def limpiar(self):
        self.marcados, self.rango = set(), None
        self.poner_todo(False)

    def set_hechos(self, hechos):
        """{(año, mes)} que ya estan completos en la boveda."""
        self._hechos = set(hechos)
        self._pintar()

    # --- Lo elegido ----------------------------------------------------------------
    def periodos(self):
        if self.es_todo:
            return periodos.todo(self.hoy, servicio.ANIOS_ATRAS)
        if len(self.marcados) == 1 and self.rango:
            (anio, mes), = self.marcados
            return [periodos.dias(date(anio, mes, self.rango[0]),
                                  date(anio, mes, self.rango[1]))]
        lista = []
        for anio in sorted({a for a, _m in self.marcados}):
            meses = sorted(m for a, m in self.marcados if a == anio)
            todos = [m for m in range(1, 13) if self._disponible(anio, m)]
            if len(meses) > 1 and meses == todos:
                lista.append(str(anio))      # un año completo: una sola solicitud
            else:
                lista.extend(periodos.mes(anio, m) for m in meses)
        return lista

    # --- Pintar ----------------------------------------------------------------------
    def _pintar(self):
        todo = self.es_todo
        self.panel_todo.setVisible(todo)
        self.panel_elegir.setVisible(not todo)
        for anio, b in self.anio_btns.items():
            n = sum(1 for a, _m in self.marcados if a == anio)
            b.setText(f"{anio}  ({n})" if n else str(anio))
            b.setChecked(anio == self.anio)
        for mes, b in enumerate(self.mes_btns, start=1):
            b.setText(periodos.MESES[mes - 1]
                      + (" ✓" if (self.anio, mes) in self._hechos else ""))
            b.setEnabled(self._disponible(self.anio, mes))
            b.setChecked((self.anio, mes) in self.marcados)

        uno = len(self.marcados) == 1
        for w in (self.dias_label, self.panel_dias, self.fila_nota):
            w.setVisible(uno)
        self.ayuda_label.setVisible(not uno)
        if uno:
            (anio, mes), = self.marcados
            self.dias_label.setText("Días")
            ultimo = calendar.monthrange(anio, mes)[1]
            inicio = servicio.ventana(str(self.anios[-1]))[0].date()
            for dia, (letra, b) in enumerate(zip(self.semana_labels, self.dia_btns), start=1):
                existe = dia <= ultimo
                letra.setVisible(existe)
                b.setVisible(existe)
                if not existe:
                    continue
                fecha = date(anio, mes, dia)
                letra.setText(_DIAS_SEMANA[fecha.weekday()])
                b.setEnabled(inicio <= fecha <= self.hoy)
                extremo = bool(self.rango) and dia in self.rango
                medio = bool(self.rango) and self.rango[0] < dia < self.rango[1]
                nombre = "medio" if medio else "dia"
                if b.objectName() != nombre:
                    b.setObjectName(nombre)
                    b.style().unpolish(b)
                    b.style().polish(b)
                b.setChecked(extremo)
        self.cambiado.emit()
