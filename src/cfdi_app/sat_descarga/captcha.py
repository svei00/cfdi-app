"""CAPTCHA del acceso CIEC por portal: lo resuelve un modelo ONNX local.

Mismo modelo que la extensión `sat-captcha-solver` (BoxFactura/
sat-captcha-ai-model, CRNN + BiLSTM + CTC). La imagen se lee de la pantalla
del navegador, se pasa a 160x60 sobre fondo blanco y se decodifica con CTC
greedy. Todo corre en la PC: la imagen no sale a internet.

Entrada: RGB crudo (bytes, 160x60, fila por fila). Salida: 6 caracteres del
vocabulario del modelo. No importa Qt ni toca disco salvo para leer el modelo.
"""
import base64
import os

ANCHO, ALTO = 160, 60
VOCAB = "Y65WRD98SMBG3NJ21CP4KF7ZXHVTQL"  # índice 30 = blank de CTC
LARGO_ESPERADO = 6

_MODELO_POR_DEFECTO = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "modelos", "sat_captcha.onnx")
_sesion = None
_ruta_cargada = None


# JS que se ejecuta en la pagina de acceso. Igual que offscreen.js / content.js
# de sat-captcha-solver: se leen los pixeles YA mostrados del CAPTCHA (data-URI;
# no se vuelve a pedir la URL) sobre fondo blanco y a 160x60, y se entregan como
# RGB crudo en base64.
JS_LEER = """(() => {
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

# Escribe el texto (%s) en el campo del CAPTCHA y pulsa Enviar.
JS_ESCRIBIR_Y_ENVIAR = """(() => {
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


class ErrorCaptcha(Exception):
    """No se pudo leer o resolver el CAPTCHA: se escribe a mano."""


def ruta_modelo():
    """Ruta del modelo (CFDI_SAT_CAPTCHA_MODEL la sustituye si hace falta)."""
    return os.environ.get("CFDI_SAT_CAPTCHA_MODEL") or _MODELO_POR_DEFECTO


def disponible():
    return os.path.isfile(ruta_modelo())


def _cargar():
    global _sesion, _ruta_cargada
    ruta = ruta_modelo()
    if _sesion is not None and _ruta_cargada == ruta:
        return _sesion
    if not os.path.isfile(ruta):
        raise ErrorCaptcha(f"No está el modelo de CAPTCHA: {ruta}")
    try:
        import onnxruntime as ort
    except ImportError:
        raise ErrorCaptcha("Falta onnxruntime para resolver el CAPTCHA.") from None
    try:
        _sesion = ort.InferenceSession(ruta, providers=["CPUExecutionProvider"])
    except Exception as exc:
        raise ErrorCaptcha(
            f"No se pudo cargar el modelo de CAPTCHA ({type(exc).__name__}).") from None
    _ruta_cargada = ruta
    return _sesion


def decodificar(salida):
    """CTC greedy sobre [1, T, 31] (o [T, 31]): argmax por paso, colapsa
    repetidos consecutivos y descarta el blank (índice 30)."""
    import numpy as np
    rejilla = np.asarray(salida)
    if rejilla.ndim == 3:
        rejilla = rejilla[0]
    texto, anterior = [], -1
    for paso in rejilla:
        mejor = int(np.argmax(paso))
        if mejor != anterior:
            if mejor < len(VOCAB):
                texto.append(VOCAB[mejor])
            anterior = mejor
    return "".join(texto)


def resolver_pixeles(pixeles):
    """RGB crudo de 160x60 (bytes o bytearray) -> texto del CAPTCHA."""
    import numpy as np
    crudo = np.frombuffer(bytes(pixeles), dtype=np.uint8)
    if crudo.size != ANCHO * ALTO * 3:
        raise ErrorCaptcha("La imagen del CAPTCHA no mide 160x60.")
    sesion = _cargar()
    entrada = crudo.astype(np.float32).reshape(1, ALTO, ANCHO, 3)
    salida = sesion.run(None, {sesion.get_inputs()[0].name: entrada})[0]
    texto = decodificar(salida)
    if len(texto) != LARGO_ESPERADO:
        raise ErrorCaptcha(
            f"El modelo devolvió {len(texto)} caracteres en vez de "
            f"{LARGO_ESPERADO}.")
    return texto


def resolver_base64(b64):
    """RGB crudo en base64 (lo que entrega la página) -> texto del CAPTCHA."""
    try:
        pixeles = base64.b64decode(b64, validate=True)
    except Exception:
        raise ErrorCaptcha("La imagen del CAPTCHA llegó dañada.") from None
    return resolver_pixeles(pixeles)
