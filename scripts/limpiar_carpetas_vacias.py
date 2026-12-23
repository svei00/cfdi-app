# --- scripts/limpiar_carpetas_vacias.py ---
"""Borra las carpetas vacias de la boveda CFDI.

    python scripts/limpiar_carpetas_vacias.py             # simulacion, solo lista
    python scripts/limpiar_carpetas_vacias.py --borrar    # pide confirmacion
    python scripts/limpiar_carpetas_vacias.py --boveda D:\\otra\\boveda

"Vacia" = sin NINGUN archivo a cualquier profundidad. Es mas estricto que
`FolderVaultSource._tiene_comprobantes` (solo mira .xml/.zip): una carpeta con
un PDF o un desktop.ini no la muestra la app, pero aqui se conserva.

Nunca borra ni mueve archivos, nunca borra la raiz y no sigue enlaces ni
junctions (un enlace cuenta como contenido). Solo usa os.rmdir, que ademas
falla si la carpeta dejo de estar vacia.
"""
import argparse
import os
import stat
import sys
from collections import Counter

_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from cfdi_app import settings, vault  # noqa: E402

CONFIRMACION = "BORRAR"
# Bit "name surrogate" de un reparse point de Windows: enlaces y junctions lo
# tienen; las carpetas de OneDrive (tambien reparse points) no.
_APUNTA_A_OTRO_LADO = 0x20000000


def es_enlace(ruta):
    """True si `ruta` es un enlace o junction (o no se puede inspeccionar)."""
    try:
        info = os.lstat(ruta)
    except OSError:
        return True
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_reparse_tag", 0) & _APUNTA_A_OTRO_LADO))


def analizar(raiz):
    """Recorre la boveda sin tocar nada. Devuelve un dict con:

    - vacias: carpetas sin archivos, hijas antes que padres (orden de borrado).
      La raiz nunca se incluye.
    - revisadas: cuantas carpetas habia bajo la raiz.
    - solo_otros: cuantas se conservan aunque no tienen ningun .xml/.zip.
    - errores: carpetas que no se pudieron leer (se conservan).
    """
    res = {"vacias": [], "revisadas": 0, "solo_otros": 0, "errores": []}

    def visitar(carpeta):
        """(tiene_algun_archivo, tiene_comprobantes) de todo el subarbol."""
        try:
            with os.scandir(carpeta) as it:
                entradas = list(it)
        except OSError as exc:
            res["errores"].append(f"{carpeta}: {exc.strerror or exc}")
            return True, True
        con_archivo = con_comprobante = False
        for entrada in entradas:
            if (entrada.is_dir(follow_symlinks=False)
                    and not es_enlace(entrada.path)):
                res["revisadas"] += 1
                archivo, comprobante = visitar(entrada.path)
                if not archivo:
                    res["vacias"].append(entrada.path)
                elif not comprobante:
                    res["solo_otros"] += 1
            else:
                archivo = True
                comprobante = entrada.name.lower().endswith((".xml", ".zip"))
            con_archivo = con_archivo or archivo
            con_comprobante = con_comprobante or comprobante
        return con_archivo, con_comprobante

    visitar(raiz)
    return res


def borrar(carpetas):
    """Quita las carpetas (en el orden dado). Devuelve (borradas, errores)."""
    borradas, errores = 0, []
    for carpeta in carpetas:
        if es_enlace(carpeta):
            errores.append(f"{carpeta}: ya no es una carpeta normal")
            continue
        try:
            os.rmdir(carpeta)
            borradas += 1
        except OSError as exc:
            errores.append(f"{carpeta}: {exc.strerror or exc}")
    return borradas, errores


def _imprimir_reporte(raiz, res):
    relativas = sorted((os.path.relpath(c, raiz) for c in res["vacias"]),
                       key=lambda r: r.lower().split(os.sep))
    for rel in relativas:
        print(f"  {rel}")

    print(f"\nCarpetas vacías: {len(relativas)} de {res['revisadas']} revisadas")
    por_primera = Counter(r.split(os.sep)[0] for r in relativas)
    for nombre, cuantas in sorted(por_primera.items()):
        print(f"  {nombre}: {cuantas}")

    rfcs = [r for r in relativas
            if os.sep not in r and vault.is_valid_rfc_folder(r)]
    if rfcs:
        print(f"\nOJO: {len(rfcs)} carpetas de RFC están vacías por completo y "
              f"también se irían: {', '.join(rfcs)}\nLa pantalla Clientes deja "
              "de listar un RFC sin carpeta si no está dado de alta.")
    if res["solo_otros"]:
        print(f"\nSe conservan {res['solo_otros']} carpetas sin .xml/.zip "
              "porque contienen otros archivos o enlaces.")


def _imprimir_errores(titulo, errores):
    if errores:
        print(f"\n{titulo} ({len(errores)}):")
        for error in errores:
            print(f"  {error}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Borra las carpetas vacías de la bóveda CFDI. Sin "
                    "--borrar solo las lista.")
    parser.add_argument("--boveda", help="ruta de la bóveda (por defecto, la "
                                         "configurada en la app)")
    parser.add_argument("--borrar", action="store_true",
                        help="borrar de verdad (pide confirmación)")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    raiz = os.path.abspath(args.boveda or settings.get_vault_root())
    print(f"Bóveda: {raiz}\n")
    if not os.path.isdir(raiz):
        print("Esa carpeta no existe.")
        return 2

    res = analizar(raiz)
    _imprimir_reporte(raiz, res)
    _imprimir_errores("No se pudieron leer, se conservan", res["errores"])

    if not args.borrar:
        print("\nSimulación: no se borró nada. Usa --borrar para borrarlas.")
        return 0
    if not res["vacias"]:
        print("\nNo hay nada que borrar.")
        return 0
    if not vault.FolderVaultSource(raiz).rfcs():
        print("\nNo se borra: esa carpeta no tiene carpetas de RFC, no parece "
              "una bóveda.")
        return 2

    try:
        respuesta = input(f"\nEscribe {CONFIRMACION} para eliminar "
                          f"{len(res['vacias'])} carpetas: ")
    except (EOFError, KeyboardInterrupt):
        respuesta = ""
    if respuesta.strip() != CONFIRMACION:
        print("\nCancelado: no se borró nada.")
        return 1

    borradas, errores = borrar(res["vacias"])
    print(f"\nBorradas: {borradas} carpetas.")
    _imprimir_errores("No se pudieron borrar", errores)
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
