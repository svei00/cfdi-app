"""El portal del SAT dentro de la app: descarga con la contraseña, sin e.firma.

La app llena RFC y contraseña en la pagina de acceso del SAT y resuelve el
captcha con el modelo local (sat-captcha-solver). Si el modelo no puede o falla
3 veces, pide escribir el captcha a mano. Ya dentro, busca mes por mes, baja
los XML que no esten en la boveda y los guarda. La sesion no se guarda en disco
y la contraseña nunca se imprime ni se registra.

QtWebEngine se importa al cargar este modulo, por eso solo se importa cuando
se va a usar (ver `__main__`).
"""
import base64
import calendar
import io
import json
import logging
import zipfile
from datetime import date
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from cfdi_app import settings
from cfdi_app.clientes import credenciales as cred
from cfdi_app.clientes import datos
from cfdi_app.sat_descarga import captcha, periodos
from cfdi_app.sat_descarga.archivador import archivar_zip, indice_uuid
from cfdi_app.ui import estilo

logger = logging.getLogger(__name__)

PORTAL = "https://portalcfdi.facturaelectronica.sat.gob.mx"
# Se entra por el portal, que manda solo a la pagina de acceso. Pedir esa pagina
# directamente puede devolver una respuesta vacia (pantalla en blanco).
URL_ACCESO = PORTAL + "/"
ORIGEN_ACCESO = "https://cfdiau.sat.gob.mx"
PAGINAS = {"Recibidas": "ConsultaReceptor.aspx", "Emitidas": "ConsultaEmisor.aspx"}
TOPE_POR_BUSQUEDA = 500
FALLOS_SEGUIDOS = 3
INTENTOS_CAPTCHA = 3

# El portal es ASP.NET: cada filtro recarga solo un pedazo de la pantalla.
_LIBRE = ("!window.Sys || !Sys.WebForms || !Sys.WebForms.PageRequestManager || "
          "!Sys.WebForms.PageRequestManager.getInstance().get_isInAsyncPostBack()")

_LEER_FILAS = """(() => {
  const salida = [];
  document.querySelectorAll('[id=BtnDescarga], [name=BtnDescarga]').forEach(boton => {
    const fila = boton.closest('tr');
    const uuid = fila && fila.innerText.match(
      /[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}/i);
    const url = (boton.getAttribute('onclick') || '')
      .match(/'(RecuperaCfdi\\.aspx\\?Datos=[^']*)'/);
    if (uuid && url) salida.push([uuid[0].toLowerCase(), url[1]]);
  });
  return JSON.stringify(salida);
})()"""

_BAJAR = """(() => {
  window.__bajado = null;
  (async () => {
    let codigo = -1;
    try {
      const v = await fetch(%(pagina)s + '/ValidarDescarga', {method: 'POST',
        credentials: 'include', headers: {'Content-Type': 'application/json; charset=utf-8'},
        body: '{ id:1 }', signal: AbortSignal.timeout(60000)});
      if (v.ok) { const j = await v.json(); codigo = (j.d || j).Codigo ?? -1; }
    } catch (e) {}
    if (codigo !== 0 && codigo !== -1) { window.__bajado = {codigo}; return; }
    try {
      const r = await fetch(%(url)s, {credentials: 'include', signal: AbortSignal.timeout(90000)});
      const bytes = new Uint8Array(await r.arrayBuffer());
      let texto = '';
      for (let i = 0; i < bytes.length; i += 32768)
        texto += String.fromCharCode(...bytes.subarray(i, i + 32768));
      window.__bajado = {codigo: 0, xml: btoa(texto)};
    } catch (e) { window.__bajado = {codigo: 0, xml: ''}; }
  })();
})()"""


def busqueda_js(tipo, anio, mes, dia=0):
    """Pone las fechas (dia 0 = todo el mes) y pulsa Buscar."""
    if tipo == "Recibidas":     # año, mes sin cero; dia "0" o con cero
        valores = {"CldFecha_DdlAnio": str(anio), "CldFecha_DdlMes": str(mes),
                   "CldFecha_DdlDia": f"{dia:02d}" if dia else "0"}
    else:                       # emitidas: de una fecha a otra
        primero, ultimo = (dia, dia) if dia else (1, calendar.monthrange(anio, mes)[1])
        valores = {"CldFechaInicial2_Calendario_text": f"{primero:02d}/{mes:02d}/{anio}",
                   "CldFechaFinal2_Calendario_text": f"{ultimo:02d}/{mes:02d}/{anio}",
                   "CldFechaFinal2_DdlHora": "23", "CldFechaFinal2_DdlMinuto": "59",
                   "CldFechaFinal2_DdlSegundo": "59", "hfInicial": str(anio),
                   "hfFinal": str(anio)}
    return """(() => {
  const faltan = [];
  for (const [id, valor] of Object.entries(%s)) {
    // En el portal real el año de Recibidas se llama solo "DdlAnio".
    const e = document.getElementById('ctl00_MainContent_' + id) || document.getElementById(id)
      || document.querySelector('[name$="' + id.split('_').join('$') + '"]')
      || document.getElementById(id.replace('CldFecha_', ''));
    if (e) e.value = valor; else faltan.push(id);
  }
  const buscar = document.getElementById('ctl00_MainContent_BtnBusqueda');
  if (!buscar) faltan.push('BtnBusqueda');
  if (!faltan.some(f => !f.startsWith('hf'))) buscar.click();
  return faltan.filter(f => !f.startsWith('hf')).join(', ');
})()""" % json.dumps(valores)


def _origen(url):
    partes = urlsplit(url)
    return f"{partes.scheme}://{partes.netloc}"


class PanelPortal(QWidget):
    terminado = Signal(int)        # XML nuevos; una sola vez por panel
    cerrado = Signal()             # el usuario lo cerro

    def __init__(self, rfc, tipos, pedidos, parent=None):
        """`pedidos`: periodos como los de la bitacora ("2026", "2026-11", rango)."""
        super().__init__(parent)
        self.rfc, self.tipos = rfc, list(tipos)
        self.plan = periodos.por_mes(pedidos, date.today())
        self.total = {"encontrados": 0, "guardados": 0, "existentes": 0}
        self.resultado = None
        self.completo, self.resumen = False, ""   # completo = no falto nada
        self.activa = True          # falso al terminar o cerrar
        self._flujo = None
        self._intentos_acceso = 0
        self._esperas_captcha = 0
        self.aviso = estilo.label("", "fuerte", True)
        self.cerrar_btn = estilo.boton("Detener")
        self.cerrar_btn.clicked.connect(self.close)
        # La vista (y con ella la pagina) va antes que el perfil: Qt destruye en orden.
        self.vista = QWebEngineView(self)
        # Perfil sin nombre = en memoria: no quedan cookies ni sesion en disco.
        self.perfil = QWebEngineProfile(self)
        self.pagina = QWebEnginePage(self.perfil, self.vista)
        self.vista.setPage(self.pagina)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(0, 0, 0, 0)
        linea = estilo.fila(self.aviso, self.cerrar_btn)
        linea.setStretch(0, 1)
        caja.addLayout(linea)
        caja.addWidget(self.vista, 1)
        self.pagina.loadFinished.connect(self._al_cargar)
        self.decir("Abriendo el acceso del SAT…")
        self.pagina.load(QUrl(URL_ACCESO))

    def decir(self, texto):
        self.aviso.setText(texto)
        logger.info("Portal %s: %s", self.rfc, texto)

    def closeEvent(self, event):
        if self.activa:
            self._acabar()
        super().closeEvent(event)
        self.cerrado.emit()

    def _al_cargar(self, ok):
        if self._flujo is not None or not self.activa:
            return
        if not ok:
            self.decir("No pude abrir el SAT: revisa tu internet, detén y vuelve a intentar.")
            return
        donde = _origen(self.pagina.url().toString())
        if donde == PORTAL:
            self._flujo = self._pasos()
            self._avanzar(None)
        elif donde == ORIGEN_ACCESO:
            self._llenar_acceso()

    def _llenar_acceso(self):
        """Pagina de acceso del SAT: llena RFC y contraseña y resuelve el captcha."""
        clave = datos.credenciales().leer(self.rfc, cred.CIEC)
        self.pagina.runJavaScript(
            """(() => {
              const r = document.getElementById('rfc') ||
                        document.querySelector('input[name="Ecom_User_ID"]');
              const p = document.getElementById('password') ||
                        document.querySelector('input[name="Ecom_Password"]');
              if (r) r.value = %s;
              if (p && %s) p.value = %s;
              const c = document.getElementById('userCaptcha');
              if (c) { c.focus(); c.scrollIntoView({block: 'center'}); }
              return !!(r || p || c || document.querySelector('#divCaptcha img'));
            })()""" % (json.dumps(self.rfc), json.dumps(bool(clave)), json.dumps(clave or "")),
            0, lambda hay: self._tras_credenciales(hay, bool(clave)))

    def _tras_credenciales(self, hay_formulario, hay_clave):
        if not self.activa or self._flujo is not None:
            return
        if not hay_formulario:
            self._pedir_captcha(False, hay_clave)
            return
        if not hay_clave:
            self._pedir_captcha(True, False)
            return
        if not captcha.disponible():
            self._pedir_captcha(True, True, "No está el modelo del captcha.")
            return
        if self._intentos_acceso >= INTENTOS_CAPTCHA:
            self._pedir_captcha(True, True, "El captcha automático no acertó.")
            return
        self._intentos_acceso += 1
        self._esperas_captcha = 0
        self._leer_captcha()

    def _leer_captcha(self):
        if not self.activa or self._flujo is not None:
            return
        self.decir(f"Resolviendo el captcha (intento {self._intentos_acceso} "
                   f"de {INTENTOS_CAPTCHA})…")
        self.pagina.runJavaScript(captcha.JS_LEER, 0, self._al_leer_captcha)

    def _al_leer_captcha(self, crudo):
        if not self.activa or self._flujo is not None:
            return
        try:
            leido = json.loads(crudo or "{}")
        except (TypeError, ValueError):
            leido = {"error": "Respuesta inesperada al leer el captcha."}
        if leido.get("error"):
            texto = str(leido["error"])
            if ("aún no carga" in texto or "No encontré" in texto) \
                    and self._esperas_captcha < 10:
                self._esperas_captcha += 1
                QTimer.singleShot(300, self, self._leer_captcha)
                return
            self._pedir_captcha(True, True, texto)
            return
        try:
            solucion = captcha.resolver_base64(leido.get("rgb", ""))
        except Exception as exc:
            self._pedir_captcha(True, True, f"No pude resolver el captcha ({exc}).")
            return
        self.pagina.runJavaScript(
            captcha.JS_ESCRIBIR_Y_ENVIAR % json.dumps(solucion), 0, self._al_enviar_acceso)

    def _al_enviar_acceso(self, resultado):
        if not self.activa or self._flujo is not None:
            return
        if resultado == "ok":
            self.decir("Captcha resuelto; enviando acceso…")
        else:
            self._pedir_captcha(
                True, True,
                f"Resolví el captcha pero no pude enviar el formulario ({resultado}).")

    def _pedir_captcha(self, hay_formulario, hay_clave, motivo=""):
        if not self.activa or self._flujo is not None:
            return
        if not hay_formulario:
            self.decir("Esperando la pantalla de acceso del SAT… Si se queda en blanco, "
                       "el SAT no está respondiendo: detén e intenta en unos minutos.")
            return
        if motivo:
            self.pagina.runJavaScript(
                "(() => { const c = document.getElementById('userCaptcha'); "
                "if (c) { c.focus(); c.scrollIntoView({block: 'center'}); } })()")
        self.vista.setFocus()
        falta = "el captcha" if hay_clave else "la contraseña del SAT y el captcha"
        prefijo = f"{motivo} " if motivo else ""
        self.decir(f"{prefijo}Escribe {falta} y pulsa Enter. Lo demás corre solo.")

    # --- Los pasos, uno tras otro sin congelar la ventana ----------------------
    def _avanzar(self, valor):
        if not self.activa:
            return
        try:
            orden, dato = self._flujo.send(valor)
        except StopIteration:
            return
        except Exception as exc:  # decir que paso, no morirse muda
            logger.exception("Descarga por el portal interrumpida")
            self._terminar(f"Se detuvo: {exc}. Se guardaron {self.total['guardados']} XML; "
                           "vuelve a pedirlo para seguir.")
            return
        if orden == "js":
            self.pagina.runJavaScript(dato, 0, self._avanzar)
        elif orden == "espera":
            QTimer.singleShot(dato, self, lambda: self._avanzar(None))
        else:                                   # "ir"
            def cargada(ok):
                self.pagina.loadFinished.disconnect(cargada)
                self._avanzar(ok)
            self.pagina.loadFinished.connect(cargada)
            self.pagina.load(QUrl(dato))

    def _hasta(self, condicion, segundos=90):
        for _ in range(segundos * 4):
            if (yield "js", f"!!({condicion})"):
                return
            yield "espera", 250
        raise TimeoutError("el portal no respondió")

    def _terminar(self, texto):
        self.resumen = texto
        self.decir(texto)
        self._acabar()

    def _acabar(self):
        self.activa = False
        self.cerrar_btn.setText("Cerrar")
        self.resultado = dict(self.total)
        self.terminado.emit(self.total["guardados"])

    def _pasos(self):
        boveda = settings.get_vault_root()
        llenos, seguir = [], True
        for tipo in self.tipos:
            indice = indice_uuid(boveda, self.rfc, tipo)
            for anio, mes, dias in self.plan:
                if not dias:
                    filas = yield from self._buscar(tipo, anio, mes)
                    if len(filas) < TOPE_POR_BUSQUEDA:
                        seguir = yield from self._bajar(tipo, filas, boveda, indice)
                    else:                       # demasiadas: dia por dia
                        ultimo = calendar.monthrange(anio, mes)[1]
                        dias = [d for d in range(1, ultimo + 1)
                                if date(anio, mes, d) <= date.today()]
                for dia in dias:
                    if not seguir:
                        break
                    filas = yield from self._buscar(tipo, anio, mes, dia)
                    if len(filas) >= TOPE_POR_BUSQUEDA:
                        llenos.append(f"{dia:02d}/{mes:02d}/{anio}")
                    seguir = yield from self._bajar(tipo, filas, boveda, indice)
                if not seguir:
                    break
            if not seguir:
                break

        t = self.total
        texto = (f"{'Listo' if seguir else 'Me detuve'}: {t['encontrados']} en el SAT, "
                 f"{t['guardados']} nuevos guardados, {t['existentes']} ya los tenías.")
        faltan = t["encontrados"] - t["guardados"] - t["existentes"]
        if faltan:
            texto += f" No se pudieron bajar {faltan}."
        if llenos:
            texto += f" OJO: pasan de 500 en un solo día ({', '.join(llenos)}); faltan."
        if not seguir:
            texto += " Vuelve a pedirlo después: sigue con lo que falte."
        self.completo = seguir and not faltan and not llenos
        self._terminar(texto)

    def _buscar(self, tipo, anio, mes, dia=0):
        """Abre la consulta limpia, busca y devuelve [(uuid, url del XML)]."""
        cuando = f"{dia:02d}/{mes:02d}/{anio}" if dia else f"{mes:02d}/{anio}"
        self.decir(f"Buscando {tipo} de {cuando}…")
        yield "ir", f"{PORTAL}/{PAGINAS[tipo]}"
        radio = "document.getElementById('ctl00_MainContent_RdoFechas')"
        yield from self._hasta(radio)
        yield "js", f"{radio}.checked || {radio}.click()"
        yield "espera", 1500
        yield from self._hasta(_LIBRE)
        faltan = yield "js", busqueda_js(tipo, anio, mes, dia)
        if faltan:
            raise LookupError(f"la pantalla del SAT cambió, no encuentro: {faltan}")
        yield "espera", 2500
        yield from self._hasta(_LIBRE)
        yield "espera", 1000
        filas = json.loads((yield "js", _LEER_FILAS) or "[]")
        logger.info("Portal %s: %s de %s: %d en el SAT", self.rfc, tipo, cuando, len(filas))
        return filas

    def _bajar(self, tipo, filas, boveda, indice):
        """Baja y guarda lo que falte. False = el portal ya no entrega mas."""
        nuevas = [f for f in filas if f[0] not in indice]
        self.total["encontrados"] += len(filas)
        self.total["existentes"] += len(filas) - len(nuevas)
        xmls, seguidos, seguir = {}, 0, True
        for n, (uuid, url) in enumerate(nuevas, start=1):
            self.decir(f"Bajando {n} de {len(nuevas)}…")
            yield "js", _BAJAR % {"pagina": json.dumps(PAGINAS[tipo]), "url": json.dumps(url)}
            yield from self._hasta("window.__bajado", 180)
            r = json.loads((yield "js", "JSON.stringify(window.__bajado)"))
            if r["codigo"] != 0:
                self.decir("El SAT no permite más descargas por hoy.")
                seguir = False
                break
            contenido = base64.b64decode(r.get("xml") or "")
            if b"Comprobante" in contenido and uuid.upper().encode() in contenido.upper():
                xmls[uuid], seguidos = contenido, 0
            else:
                seguidos += 1
                if seguidos >= FALLOS_SEGUIDOS:
                    self.decir("El portal dejó de entregar XML; me detengo.")
                    seguir = False
                    break
        if xmls:     # se guarda por tandas: si algo se corta, lo bajado ya quedo
            paquete = io.BytesIO()
            with zipfile.ZipFile(paquete, "w") as z:
                for uuid, contenido in xmls.items():
                    z.writestr(f"{uuid}.xml", contenido)
            hecho = archivar_zip(paquete.getvalue(), boveda, self.rfc, tipo, indice)
            self.total["guardados"] += hecho["guardados"]
            self.total["existentes"] += hecho["existentes"]
        return seguir
