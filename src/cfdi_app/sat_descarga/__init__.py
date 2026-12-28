"""Descarga masiva de CFDI por el Web Service oficial del SAT (F6, D66-D70).

Capa AISLADA (ROADMAP §2.2): es el unico lugar de la app que toca la e.firma.
Nada de aqui importa Qt, parsers ni reportes; la interfaz solo conoce
`servicio.ServicioDescarga` y `efirma.cargar`.

    efirma.py       leer .cer/.key y firmar (la contrasena no se conserva)
    soap.py         armar y leer los mensajes SOAP (puro, sin red)
    cliente.py      las 4 operaciones del SAT: autenticar, solicitar,
                    verificar y descargar
    solicitudes.py  bitacora SQLite: que se pidio y en que va
    archivador.py   guardar cada XML en la boveda sin sobrescribir ni duplicar
    servicio.py     une todo: pedir -> esperar -> bajar -> archivar
    captcha.py      resuelve el CAPTCHA del portal CIEC con un modelo ONNX local
"""
