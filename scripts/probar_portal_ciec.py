"""PRUEBA: bajar un mes o un año de CFDI por el portal del SAT con CIEC (sin e.firma).

    python scripts/probar_portal_ciec.py RFC 2026 [--tipo Recibidas|Emitidas]
    python scripts/probar_portal_ciec.py RFC 2026-11

Abre el acceso del SAT en una ventana, llena RFC y CIEC (la guardada en
Clientes) y ahi te detienes a escribir el captcha y pulsar Enviar. Lo demas va
solo: busca mes por mes, baja los XML que no tengas y los guarda en la boveda.

La sesion no se guarda en disco y la contraseña nunca se imprime ni se registra.
Si un mes devuelve 500 o mas, lo busca dia por dia. Si se corta, correlo otra
vez: lo que ya esta guardado no se vuelve a bajar.
"""
import argparse
import base64
import calendar
import io
import json
import os
import sys
import zipfile
from datetime import date
from urllib.parse import urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from PySide6.QtCore import QTimer, QUrl  # noqa: E402
# QtWebEngine se importa antes de crear la aplicacion (lo exige Qt).
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile  # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget  # noqa: E402

from cfdi_app import settings, vault  # noqa: E402
from cfdi_app.clientes import credenciales as cred  # noqa: E402
from cfdi_app.clientes import datos  # noqa: E402
from cfdi_app.sat_descarga.archivador import archivar_zip, indice_uuid  # noqa: E402

PORTAL = "https://portalcfdi.facturaelectronica.sat.gob.mx"
URL_ACCESO = "https://cfdiau.sat.gob.mx/nidp/wsfed/ep?id=SATUPCFDiCon&sid=0&option=credential"
PAGINAS = {"Recibidas": "ConsultaReceptor.aspx", "Emitidas": "ConsultaEmisor.aspx"}
TOPE_POR_BUSQUEDA = 500
FALLOS_SEGUIDOS = 3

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
    const e = document.getElementById('ctl00_MainContent_' + id) || document.getElementById(id);
    if (e) e.value = valor; else faltan.push(id);
  }
  const buscar = document.getElementById('ctl00_MainContent_BtnBusqueda');
  if (!buscar) faltan.push('BtnBusqueda');
  if (!faltan.some(f => !f.startsWith('hf'))) buscar.click();
  return faltan.filter(f => !f.startsWith('hf')).join(', ');
})()""" % json.dumps(valores)


class Prueba(QWidget):
    def __init__(self, rfc, anio, meses, tipo):
        super().__init__()
        self.rfc, self.anio, self.meses, self.tipo = rfc, anio, list(meses), tipo
        self.total = {"encontrados": 0, "guardados": 0, "existentes": 0}
        self.resultado = None
        self._flujo = None
        periodo = f"{anio}" if len(self.meses) > 1 else f"{anio}-{self.meses[0]:02d}"
        self.setWindowTitle(f"Prueba CIEC · {rfc} · {tipo} {periodo}")
        self.resize(1100, 760)
        self.aviso = QLabel()
        self.aviso.setWordWrap(True)
        self.vista = QWebEngineView()
        # Perfil sin nombre = en memoria: no quedan cookies ni sesion en disco.
        self.perfil = QWebEngineProfile(self)
        self.pagina = QWebEnginePage(self.perfil, self.vista)
        self.vista.setPage(self.pagina)
        caja = QVBoxLayout(self)
        caja.addWidget(self.aviso)
        caja.addWidget(self.vista, 1)
        self.pagina.loadFinished.connect(self._al_cargar)
        self.decir("Abriendo el acceso del SAT…")
        self.pagina.load(QUrl(URL_ACCESO))

    def decir(self, texto):
        self.aviso.setText(texto)
        print(texto, flush=True)

    def _donde(self):
        partes = urlsplit(self.pagina.url().toString())
        return f"{partes.scheme}://{partes.netloc}"

    def _al_cargar(self, _ok):
        if self._flujo is not None or self.resultado is not None:
            return
        donde = self._donde()
        if donde == PORTAL:
            self._flujo = self._pasos()
            self._avanzar(None)
        elif donde == "{0.scheme}://{0.netloc}".format(urlsplit(URL_ACCESO)):
            self._llenar_acceso()

    def _llenar_acceso(self):
        """Solo en la pagina de acceso del SAT. El captcha lo escribes tu."""
        ciec = datos.credenciales().leer(self.rfc, cred.CIEC)
        self.pagina.runJavaScript(
            """(() => {
              const r = document.getElementById('rfc'), p = document.getElementById('password');
              if (r) r.value = %s;
              if (p && %s) p.value = %s;
              const c = document.getElementById('userCaptcha');
              if (c) c.focus();
            })()""" % (json.dumps(self.rfc), json.dumps(bool(ciec)), json.dumps(ciec or "")))
        falta = "el captcha" if ciec else "la CIEC (no hay una guardada) y el captcha"
        self.decir(f"Escribe {falta} y pulsa Enviar. Lo demás corre solo.")

    # --- Los pasos, uno tras otro sin congelar la ventana ----------------------
    def _avanzar(self, valor):
        try:
            orden, dato = self._flujo.send(valor)
        except StopIteration:
            return
        except Exception as exc:  # la prueba debe decir que paso, no morirse muda
            self._terminar(f"Se detuvo: {type(exc).__name__}: {exc}. Se guardaron "
                           f"{self.total['guardados']} XML; córrelo otra vez para seguir.")
            return
        if orden == "js":
            self.pagina.runJavaScript(dato, 0, self._avanzar)
        elif orden == "espera":
            QTimer.singleShot(dato, lambda: self._avanzar(None))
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
        raise TimeoutError(f"el portal no respondió ({condicion[:60]})")

    def _terminar(self, texto, resultado=None):
        self.resultado = resultado or {}
        self.decir(texto + "  Puedes cerrar la ventana.")

    def _pasos(self):
        boveda = settings.get_vault_root()
        indice = indice_uuid(boveda, self.rfc, self.tipo)
        llenos, seguir = [], True
        for mes in self.meses:
            filas = yield from self._buscar(mes)
            if len(filas) < TOPE_POR_BUSQUEDA:
                seguir = yield from self._bajar(filas, boveda, indice)
            else:                                   # demasiadas: dia por dia
                for dia in range(1, calendar.monthrange(self.anio, mes)[1] + 1):
                    if date(self.anio, mes, dia) > date.today():
                        break
                    filas = yield from self._buscar(mes, dia)
                    if len(filas) >= TOPE_POR_BUSQUEDA:
                        llenos.append(f"{dia:02d}/{mes:02d}")
                    seguir = yield from self._bajar(filas, boveda, indice)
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
            texto += " Córrelo después: sigue con lo que falte."
        self._terminar(texto, dict(t))

    def _buscar(self, mes, dia=0):
        """Abre la consulta limpia, busca y devuelve [(uuid, url del XML)]."""
        cuando = f"{dia:02d}/{mes:02d}/{self.anio}" if dia else f"{mes:02d}/{self.anio}"
        self.decir(f"Buscando {self.tipo} de {cuando}…")
        yield "ir", f"{PORTAL}/{PAGINAS[self.tipo]}"
        radio = "document.getElementById('ctl00_MainContent_RdoFechas')"
        yield from self._hasta(radio)
        yield "js", f"{radio}.checked || {radio}.click()"
        yield "espera", 1500
        yield from self._hasta(_LIBRE)
        faltan = yield "js", busqueda_js(self.tipo, self.anio, mes, dia)
        if faltan:
            raise LookupError(f"la pantalla cambió, no encuentro: {faltan}")
        yield "espera", 2500
        yield from self._hasta(_LIBRE)
        yield "espera", 1000
        return json.loads((yield "js", _LEER_FILAS) or "[]")

    def _bajar(self, filas, boveda, indice):
        """Baja y guarda lo que falte. False = el portal ya no entrega mas."""
        nuevas = [f for f in filas if f[0] not in indice]
        self.total["encontrados"] += len(filas)
        self.total["existentes"] += len(filas) - len(nuevas)
        xmls, seguidos, seguir = {}, 0, True
        for n, (uuid, url) in enumerate(nuevas, start=1):
            self.decir(f"Bajando {n} de {len(nuevas)}…")
            yield "js", _BAJAR % {"pagina": json.dumps(PAGINAS[self.tipo]), "url": json.dumps(url)}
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
            hecho = archivar_zip(paquete.getvalue(), boveda, self.rfc, self.tipo, indice)
            self.total["guardados"] += hecho["guardados"]
            self.total["existentes"] += hecho["existentes"]
        return seguir


def main(argv=None):
    p = argparse.ArgumentParser(description="Prueba de descarga por el portal con CIEC.")
    p.add_argument("rfc")
    p.add_argument("periodo", help="AAAA (año completo) o AAAA-MM")
    p.add_argument("--tipo", choices=vault.TIPOS, default="Recibidas")
    args = p.parse_args(argv)
    rfc = args.rfc.strip().upper()
    if not vault.is_valid_rfc_folder(rfc):
        p.error("RFC no válido")
    try:
        partes = [int(x) for x in args.periodo.split("-")]
        anio = partes[0]
        meses = partes[1:] if len(partes) > 1 else range(1, 13)
        meses = [m for m in meses if date(anio, m, 1) <= date.today()]
        if len(partes) > 2 or not meses:
            raise ValueError
    except ValueError:
        p.error("el periodo va como AAAA o AAAA-MM y no puede ser futuro")
    app = QApplication.instance() or QApplication(sys.argv[:1])
    ventana = Prueba(rfc, anio, meses, args.tipo)
    ventana.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
