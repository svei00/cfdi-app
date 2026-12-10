# --- cfdi_app/settings.py ---
# Preferencias persistentes minimas de la app (ROADMAP.md D14 / F2.5).
#
# Hoy solo guarda "ultima carpeta de entrada de XMLs" y "ultima carpeta donde
# se guardo un Excel" - lo necesario para que el dialogo de "Guardar Excel..."
# recuerde donde guardaste la ultima vez, en vez de proponer siempre Reports.
# F3 extiende ESTE MISMO archivo (p. ej. el checkbox "usar siempre la misma
# ruta fija") en vez de crear un segundo mecanismo de configuracion.
#
# Migra una sola vez el last_used_directory.txt legado (de paths.py) hacia la
# clave "last_input_dir" de este settings.json. El .txt no se borra (no hace
# falta; queda como fosil inofensivo).
import json
import os

from cfdi_app import paths

SETTINGS_FILE_NAME = "settings.json"

_DEFAULTS = {
    "last_input_dir": "",
    "last_save_dir": "",
    "last_rfc": "",
    "vault_root": "",
    # Gate de edicion provisional (F2.8, D30/§17.6). Default = TODO habilitado:
    # pruebas y beta ven las hojas de Papel de Trabajo. En F9, editions.py
    # sustituye esta bandera sin mover la logica del reporte. Cero validacion
    # de licencias antes de F9. True = edicion Pro (con hojas PT); False = Lite.
    "papel_trabajo": True,
    # F2.11 (D65/handoff estatus SAT): UUID que el usuario sabe CANCELADOS aunque
    # el SAT no responda. Lista de UUID, o dict {uuid: fecha_cancelacion}. Se
    # siembra con el CFDI de nomina cancelado del caso real de octubre 2026.
    "cancelados_manual": ["1738BBA3-CCCF-402D-AC23-DC6F02A3615F"],
    # F2.11 (D65): verificar el estatus SAT en segundo plano al terminar de
    # cargar un lote. El boton «Verificar estatus SAT» sigue para re-verificar.
    "verificar_sat_al_cargar": True,
}


def _settings_path():
    return os.path.join(paths.BASE_APP_DIR, SETTINGS_FILE_NAME)


def _migrate_legacy_last_used_directory(data):
    if data.get("last_input_dir"):
        return data
    legacy_file = paths.LAST_USED_DIR_FILE
    if os.path.exists(legacy_file):
        try:
            with open(legacy_file, "r", encoding="utf-8") as f:
                legacy_dir = f.read().strip()
            if legacy_dir:
                data["last_input_dir"] = legacy_dir
        except OSError:
            pass
    return data


def load():
    """Devuelve el dict de preferencias, con defaults + migracion del legado."""
    paths.create_initial_directories()
    data = dict(_DEFAULTS)
    settings_path = _settings_path()
    if os.path.exists(settings_path):
        try:
            with open(settings_path, "r", encoding="utf-8") as f:
                data.update(json.load(f))
        except (OSError, ValueError):
            pass
    return _migrate_legacy_last_used_directory(data)


def save(data):
    paths.create_initial_directories()
    try:
        with open(_settings_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except OSError:
        pass


def get_last_input_dir():
    return load().get("last_input_dir", "")


def set_last_input_dir(directory):
    if not directory:
        return
    data = load()
    data["last_input_dir"] = directory
    save(data)


def get_last_save_dir():
    return load().get("last_save_dir", "")


def set_last_save_dir(directory):
    if not directory:
        return
    data = load()
    data["last_save_dir"] = directory
    save(data)


def get_last_rfc():
    """Ultimo RFC activo en la barra lateral de la boveda (B3)."""
    return load().get("last_rfc", "")


def set_last_rfc(rfc):
    if not rfc:
        return
    data = load()
    data["last_rfc"] = rfc
    save(data)


def get_last_load():
    """Ultimo lote procesado CON datos (F2.10): ([carpetas], etiqueta legible).
    Lo usa Reportes para ofrecer recargarlo sin pasar por la Boveda. Tolera un
    settings.json editado a mano: lo que no tenga la forma esperada se ignora."""
    raw = load().get("last_load")
    if not isinstance(raw, dict):
        return [], ""
    folders = raw.get("folders")
    if not isinstance(folders, list):
        return [], ""
    return ([f for f in folders if isinstance(f, str) and f],
            str(raw.get("label") or ""))


def set_last_load(folders, label):
    folders = [f for f in (folders or []) if isinstance(f, str) and f]
    if not folders:
        return
    data = load()
    data["last_load"] = {"folders": folders, "label": str(label or "")}
    save(data)


def get_vault_root():
    """Ruta ACTIVA de la boveda (D39): la guardada si es un directorio valido,
    si no el default de paths.py. Unica fuente de verdad de la ruta activa -
    quien la necesite (main_window, FolderVaultSource) la pide aqui, nunca a
    paths.BOVEDA_XML_DIR directamente."""
    saved = load().get("vault_root", "")
    if saved and os.path.isdir(saved):
        return saved
    return paths.BOVEDA_XML_DIR


def set_vault_root(vault_root):
    if not vault_root:
        return
    data = load()
    data["vault_root"] = vault_root
    save(data)


def get_cancelados_manual():
    """{UUID en MAYUSCULAS -> fecha de cancelacion ('' si no se capturo)}.
    Acepta una lista de UUID o un dict {uuid: fecha}; lo que no tenga esa forma
    (settings.json editado a mano) se ignora. Devuelve una copia."""
    raw = load().get("cancelados_manual")
    if isinstance(raw, dict):
        pares = raw.items()
    elif isinstance(raw, (list, tuple)):
        pares = [(u, "") for u in raw]
    else:
        return {}
    salida = {}
    for uuid, fecha in pares:
        if isinstance(uuid, str) and uuid.strip():
            salida[uuid.strip().upper()] = str(fecha or "").strip()
    return salida


def get_verificar_sat_al_cargar():
    """D65: ¿verificar el estatus SAT automaticamente al cargar un lote?
    Default True. Se normaliza con bool() (settings.json editado a mano)."""
    return bool(load().get("verificar_sat_al_cargar", True))


def set_verificar_sat_al_cargar(enabled):
    data = load()
    data["verificar_sat_al_cargar"] = bool(enabled)
    save(data)


def get_papel_trabajo_enabled():
    """Gate F2.8 (D30/§17.6): ¿el Excel incluye las hojas de Papel de Trabajo?
    Default True (edicion Pro). El valor puede no ser bool si el settings.json
    fue editado a mano - se normaliza con bool()."""
    return bool(load().get("papel_trabajo", True))


def set_papel_trabajo_enabled(enabled):
    data = load()
    data["papel_trabajo"] = bool(enabled)
    save(data)
