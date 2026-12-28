"""Los periodos que se le piden al SAT, escritos como texto en la bitácora:

    '2026'                    año completo
    '2026-11'                 mes completo
    '2026-12-01/2026-12-15'   rango de días (un solo día repite la fecha)
"""
import calendar
from datetime import date, timedelta

MESES = ("Ene", "Feb", "Mar", "Abr", "May", "Jun",
         "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")


def mes(anio, numero):
    return f"{anio}-{numero:02d}"


def dias(desde, hasta):
    return f"{desde.isoformat()}/{hasta.isoformat()}"


def limites(periodo):
    """(primer día, último día) del periodo."""
    if "/" in periodo:
        desde, hasta = (date.fromisoformat(t) for t in periodo.split("/"))
        return desde, hasta
    if "-" in periodo:
        anio, numero = map(int, periodo.split("-"))
        return date(anio, numero, 1), date(anio, numero, calendar.monthrange(anio, numero)[1])
    anio = int(periodo)
    return date(anio, 1, 1), date(anio, 12, 31)


def texto(periodo):
    """'Año 2025' · 'Nov 2026' · '1 al 15 dic 2026'."""
    desde, hasta = limites(periodo)
    if "/" not in periodo:
        return (f"{MESES[desde.month - 1]} {desde.year}" if "-" in periodo
                else f"Año {desde.year}")
    fin = f"{hasta.day} {MESES[hasta.month - 1].lower()} {hasta.year}"
    if desde == hasta:
        return fin
    if (desde.year, desde.month) == (hasta.year, hasta.month):
        return f"{desde.day} al {fin}"
    inicio = f"{desde.day} {MESES[desde.month - 1].lower()}"
    if desde.year != hasta.year:
        inicio += f" {desde.year}"
    return f"{inicio} al {fin}"


def dividir(periodo, hoy):
    """Partes más chicas de un periodo que supera el tope del SAT: año -> meses,
    mes -> quincenas, días -> mitades. Lista vacía si ya es un solo día."""
    desde, hasta = limites(periodo)
    if "/" not in periodo and "-" not in periodo:
        return [mes(desde.year, m) for m in range(1, 13) if date(desde.year, m, 1) <= hoy]
    if desde == hasta:
        return []
    if "/" not in periodo:
        corte = date(desde.year, desde.month, 15)
    else:
        corte = desde + timedelta(days=(hasta - desde).days // 2)
    partes = [(desde, corte), (corte + timedelta(days=1), hasta)]
    return [dias(a, b) for a, b in partes if a <= hoy]


def todo(hoy, anios_atras):
    """Todo lo que el SAT conserva: un periodo por año, del más reciente al más
    viejo (el primero y el último los recorta `servicio.ventana`)."""
    return [str(a) for a in range(hoy.year, hoy.year - anios_atras - 1, -1)]


def cubre(periodo, anio, numero):
    """¿El periodo abarca ese mes completo?"""
    desde, hasta = limites(periodo)
    return desde <= date(anio, numero, 1) and hasta >= date(
        anio, numero, calendar.monthrange(anio, numero)[1])


def por_mes(pedidos, hoy):
    """[(año, mes, dias)] para consultar el portal, sin fechas futuras.
    `dias` vacio = el mes completo (o lo que va de él)."""
    elegidos = {}                          # {(año, mes): set(dias) | None=completo}
    for periodo in pedidos:
        desde, hasta = limites(periodo)
        anio, mes = desde.year, desde.month
        while date(anio, mes, 1) <= min(hasta, hoy):
            primero = date(anio, mes, 1)
            ultimo = date(anio, mes, calendar.monthrange(anio, mes)[1])
            a, b = max(desde, primero), min(hasta, ultimo, hoy)
            if a == primero and b == min(ultimo, hoy):
                elegidos[anio, mes] = None
            elif a <= b and elegidos.get((anio, mes), set()) is not None:
                elegidos.setdefault((anio, mes), set()).update(range(a.day, b.day + 1))
            anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return [(a, m, tuple(sorted(dias or ()))) for (a, m), dias in sorted(elegidos.items())]
