"""Correo por SMTP con la cuenta de QUIEN USA la app (mismo mecanismo que
leyes-mx). La contraseña se guarda cifrada por credenciales.py; aqui solo pasa
de largo. Siempre cifrado: SSL en el 465, STARTTLS en los demas."""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate

from cfdi_app.avisos import reglas

SERVIDOR_GMAIL = "smtp.gmail.com"
PUERTO_SSL = 465
URL_CONTRASENA_DE_APLICACION = "https://myaccount.google.com/apppasswords"
TIEMPO_MAXIMO = 30      # segundos


def cuenta_que_envia(cfg):
    return cfg["cuenta"].strip() or cfg["destinatario"].split(",")[0].strip()


def enviar(cfg, contrasena, para, asunto, cuerpo):
    cuenta = cuenta_que_envia(cfg)
    if not cuenta:
        raise ValueError("falta la cuenta que envía (pantalla Avisos)")
    if not contrasena:
        raise ValueError("falta la contraseña de aplicación (pantalla Avisos)")
    mensaje = EmailMessage()
    mensaje["From"] = cuenta
    mensaje["To"] = para
    mensaje["Subject"] = asunto
    mensaje["Date"] = formatdate(localtime=True)
    mensaje.set_content(cuerpo)

    servidor, puerto = cfg["servidor"].strip(), int(cfg["puerto"])
    contexto = ssl.create_default_context()
    if puerto == PUERTO_SSL:
        conexion = smtplib.SMTP_SSL(servidor, puerto, timeout=TIEMPO_MAXIMO,
                                    context=contexto)
    else:
        conexion = smtplib.SMTP(servidor, puerto, timeout=TIEMPO_MAXIMO)
    with conexion:
        if puerto != PUERTO_SSL:
            conexion.starttls(context=contexto)
        conexion.login(cuenta, contrasena)
        conexion.send_message(mensaje)


def explicar_error(error):
    """En palabras llanas; nunca incluye la contraseña."""
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return ("El servidor rechazó la cuenta o la contraseña. Con Gmail debe ser "
                "una «contraseña de aplicación» de 16 letras, no la normal.")
    return f"{type(error).__name__}: {error}"


def para_mi(pendientes, hoy):
    """(asunto, cuerpo) del aviso a quien usa la app: todos en un correo."""
    renglones = [f"- {p.rfc}  {p.nombre}: {reglas.cuando(p.vence, hoy)}"
                 for p in pendientes]
    cuantas = len(pendientes)
    asunto = (f"e.firma por vencer: {pendientes[0].rfc}" if cuantas == 1
              else f"{cuantas} e.firmas por vencer o vencidas")
    cuerpo = "\n".join(
        [f"Aviso del {hoy:%d/%m/%Y}", ""] + renglones +
        ["", "Para silenciar uno hasta el siguiente aviso, márcalo como Enterado en "
             "la pantalla Clientes de CFDI-app."])
    return asunto, cuerpo + "\n"


def para_cliente(pendiente, hoy, firma=""):
    """(asunto, cuerpo) del recordatorio al titular. Tono tranquilo y sin datos
    de ningun otro cliente."""
    fecha = f"{pendiente.vence:%d/%m/%Y}"
    saludo = f"Estimado(a) {pendiente.nombre}:" if pendiente.nombre else "Estimado cliente:"
    if pendiente.vence < hoy:
        asunto = f"Recordatorio: su e.firma venció el {fecha}"
        texto = (f"Le informamos que la e.firma del RFC {pendiente.rfc} venció el "
                 f"{fecha}. Con gusto le orientamos para renovarla.")
    else:
        asunto = f"Recordatorio: su e.firma vence el {fecha}"
        texto = (f"Le recordamos que la e.firma del RFC {pendiente.rfc} vence el "
                 f"{fecha}. Hay tiempo para renovarla con calma; hacerlo antes de "
                 "esa fecha suele ser más sencillo. Con gusto le orientamos.")
    cuerpo = [saludo, "", texto, "", "Si ya la renovó, ignore este mensaje.", ""]
    if firma.strip():
        cuerpo += ["Saludos,", firma.strip(), ""]
    return asunto, "\n".join(cuerpo)
