"""La tarea programada de Windows que revisa los avisos sin abrir la app.

Corre como el usuario actual, solo con su sesion iniciada (lo necesitan la
notificacion y la contraseña cifrada). Si la PC estaba apagada a la hora, corre
en cuanto se pueda.
"""
import os
import subprocess
import sys

NOMBRE = "CFDI-app avisos e.firma"
ARGUMENTO = "--avisos"
_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ErrorTarea(Exception):
    pass


def comando():
    """(programa, argumentos): sirve instalado como .exe o desde Python."""
    if getattr(sys, "frozen", False):
        return sys.executable, ARGUMENTO
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return (pythonw if os.path.isfile(pythonw) else sys.executable,
            f"-m cfdi_app {ARGUMENTO}")


def _ejecutar(orden):
    try:
        return subprocess.run(orden, capture_output=True, timeout=60,
                              creationflags=_SIN_VENTANA)
    except (OSError, subprocess.SubprocessError) as error:
        raise ErrorTarea(f"Windows no respondió: {type(error).__name__}") from None


def _powershell(script):
    resultado = _ejecutar(["powershell.exe", "-NoProfile", "-NonInteractive",
                           "-Command", "$ErrorActionPreference='Stop'; " + script])
    if resultado.returncode != 0:
        detalle = resultado.stderr.decode("mbcs" if os.name == "nt" else "utf-8",
                                          "replace").strip().splitlines()
        raise ErrorTarea("Windows no aceptó el cambio en la tarea programada"
                         + (f": {detalle[0]}" if detalle else "."))


def _comillas(texto):
    return "'" + str(texto).replace("'", "''") + "'"


def registrada():
    if sys.platform != "win32":
        return False
    try:
        return _ejecutar(["schtasks", "/query", "/tn", NOMBRE]).returncode == 0
    except ErrorTarea:
        return False


def registrar(hora):
    """Crea o actualiza la tarea diaria a la `hora` «HH:MM»."""
    programa, argumentos = comando()
    _powershell(
        f"$a = New-ScheduledTaskAction -Execute {_comillas(programa)} "
        f"-Argument {_comillas(argumentos)}; "
        f"$d = New-ScheduledTaskTrigger -Daily -At {_comillas(hora)}; "
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable "
        "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-MultipleInstances IgnoreNew "
        "-ExecutionTimeLimit (New-TimeSpan -Minutes 10); "
        f"Register-ScheduledTask -TaskName {_comillas(NOMBRE)} -Action $a "
        "-Trigger $d -Settings $s -Force "
        "-Description 'Avisa antes de que venzan las e.firmas' | Out-Null")


def quitar():
    _powershell(f"Unregister-ScheduledTask -TaskName {_comillas(NOMBRE)} -Confirm:$false")
