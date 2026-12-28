"""PRUEBA: bajar un mes o un año de CFDI por el portal del SAT con CIEC (sin e.firma).

    python scripts/probar_portal_ciec.py RFC 2026 [--tipo Recibidas|Emitidas]
    python scripts/probar_portal_ciec.py RFC 2026-11

Abre el acceso del SAT en una ventana, llena RFC y CIEC (la guardada en
Clientes), resuelve el captcha con el modelo local de sat-captcha-solver y
pulsa Enviar. Lo demas va solo: busca mes por mes, baja los XML que no tengas
y los guarda en la boveda. Si el modelo no puede (o falla 3 veces), pide
escribir el captcha a mano como antes.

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
from cfdi_app.sat_descarga import captcha  # noqa: E402
from cfdi_app.sat_descarga.archivador import archivar_zip, indice_uuid  # noqa: E402

PORTAL = "https://portalcfdi.facturaelectronica.sat.gob.mx"
URL_ACCESO = "https://cfdiau.sat.gob.mx/nidp/wsfed/ep?id=SATUPCFDiCon&sid=0&option=credential"
PAGINAS = {"Recibidas": "ConsultaReceptor.aspx", "Emitidas": "ConsultaEmisor.aspx"}
TOPE_POR_BUSQUEDA = 500
FALLOS_SEGUIDOS = 3
INTENTOS_CAPTCHA = 3

# Igual que offscreen.js / content.js de sat-captcha-solver: se leen los pixeles
# YA mostrados del CAPTCHA (data-URI; no se vuelve a pedir la URL) sobre fondo
# blanco y a 160x60, y se entregan como RGB crudo en base64.
_LEER_CAPTCHA = """(() => {
  const img = document.querySelector('#divCaptcha img') ||
              document.querySelector('img[id*="captcha" i], img[src*="captcha" i]');
  if (!img) return JSON.stringify({error: 'No encontré la imagen del CAPTCHA.'});
  if (!img.complete || !img.naturalWidth)
    return JSON.stringify({error: 'La imagen del CAPTCHA aún no carga.'});
  try {
    const c = document.createElement('canvas');
    c.width = 160; c.height = 60;
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(img, 0, 0, c.width, c.height);
    const d = ctx.getImageData(0, 0, c.width, c.height).data;
    const out = new Uint8Array(c.width * c.height * 3);
    for (let i = 0, p = 0; i < c.width * c.height; i++) {
      out[p++] = d[i * 4]; out[p++] = d[i * 4 + 1]; out[p++] = d[i * 4 + 2];
    }
    let s = '';
    for (let i = 0; i < out.length; i += 32768)
      s += String.fromCharCode(...out.subarray(i, i + 32768));
    return JSON.stringify({ok: true, rgb: btoa(s)});
  } catch (e) {
    return JSON.stringify({error: 'No pude leer los píxeles del CAPTCHA: ' + e.message});
  }
})()"""

_ESCRIBIR_Y_ENVIAR = """(() => {
  const texto = %s;
  const c = document.getElementById('userCaptcha') ||
            document.querySelector('input[name="userCaptcha"]');
  if (!c) return 'falta el campo del CAPTCHA';
  const desc = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(c), 'value');
  if (desc && desc.set) desc.set.call(c, texto); else c.value = texto;
  c.dispatchEvent(new Event('input', {bubbles: true}));
  c.dispatchEvent(new Event('change', {bubbles: true}));
  c.focus();
  const form = c.form;
  const botones = [...(form || document).querySelectorAll(
    'input[type=submit], button[type=submit], button:not([type]), ' +
    'input[type=button], button[type=button]')];
  let boton = null;
  for (const b of botones) {
    if (b.disabled || b.type === 'reset') continue;
    const t = ((b.value || '') + ' ' + (b.textContent || '')).toLowerCase();
    if (/enviar|acceder|iniciar|entrar|continuar|login/.test(t)) { boton = b; break; }
  }
  if (!boton) for (const b of botones) {
    if (!b.disabled && b.type === 'submit') { boton = b; break; }
  }
  if (boton) { boton.click(); return 'ok'; }
  if (form) { (form.requestSubmit ? form.requestSubmit() : form.submit()); return 'ok'; }
  return 'falta el botón Enviar';
})()"""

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
        self._intentos_acceso = 0
        self._esperas_captcha = 0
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
        host = urlsplit(self.pagina.url().toString()).netloc.lower()
        if donde == PORTAL:
            self._flujo = self._pasos()
            self._avanzar(None)
        elif host.endswith("sat.gob.mx"):
            self._llenar_acceso()

    def _llenar_acceso(self):
        """Pagina de acceso del SAT: llena RFC y CIEC y resuelve el CAPTCHA."""
        ciec = datos.credenciales().leer(self.rfc, cred.CIEC)
        self.pagina.runJavaScript(
            """(() => {
              const r = document.getElementById('rfc') ||
                        document.querySelector('input[name="Ecom_User_ID"]');
              const p = document.getElementById('password') ||
                        document.querySelector('input[name="Ecom_Password"]');
              if (r) r.value = %s;
              if (p && %s) p.value = %s;
              const c = document.getElementById('userCaptcha');
              return !!(r || p || c || document.querySelector('#divCaptcha img'));
            })()""" % (json.dumps(self.rfc), json.dumps(bool(ciec)), json.dumps(ciec or "")),
            self._tras_credenciales)

    def _tras_credenciales(self, hay_formulario):
        if self._flujo is not None or self.resultado is not None:
            return
        if not hay_formulario:
            return              # pagina intermedia: el siguiente loadFinished lo reintenta
        if not datos.credenciales().tiene(self.rfc, cred.CIEC):
            self._pedir_captcha_manual("No hay CIEC guardada de este RFC.")
            return
        if not captcha.disponible():
            self._pedir_captcha_manual("No está el modelo del captcha.")
            return
        if self._intentos_acceso >= INTENTOS_CAPTCHA:
            self._pedir_captcha_manual("El captcha automático no acertó.")
            return
        self._intentos_acceso += 1
        self._esperas_captcha = 0
        self._leer_captcha()

    def _leer_captcha(self):
        if self._flujo is not None or self.resultado is not None:
            return
        self.decir(f"Resolviendo el captcha (intento {self._intentos_acceso} "
                   f"de {INTENTOS_CAPTCHA})…")
        self.pagina.runJavaScript(_LEER_CAPTCHA, self._al_leer_captcha)

    def _al_leer_captcha(self, crudo):
        if self._flujo is not None or self.resultado is not None:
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
                QTimer.singleShot(300, self._leer_captcha)
                return
            self._pedir_captcha_manual(texto)
            return
        try:
            solucion = captcha.resolver_base64(leido.get("rgb", ""))
        except Exception as exc:
            self._pedir_captcha_manual(f"No pude resolver el captcha ({exc}).")
            return
        self.pagina.runJavaScript(
            _ESCRIBIR_Y_ENVIAR % json.dumps(solucion), self._al_enviar_acceso)

    def _al_enviar_acceso(self, resultado):
        if resultado == "ok":
            self.decir("Captcha resuelto; enviando acceso…")
        else:
            self._pedir_captcha_manual(
                f"Resolví el captcha pero no pude enviar el formulario ({resultado}).")

    def _pedir_captcha_manual(self, motivo):
        self.pagina.runJavaScript(
            "(() => { const c = document.getElementById('userCaptcha'); if (c) c.focus(); })()")
        self.decir(f"{motivo} Escribe el captcha y pulsa Enviar. Lo demás corre solo.")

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
