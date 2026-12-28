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
