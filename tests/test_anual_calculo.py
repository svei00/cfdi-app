"""Declaracion anual: datos, clasificacion, pagos pendientes y motor."""
import datetime as dt

import pytest

import anual_sintetico as sint
from cfdi_app.reports import anual_datos, anual_entradas, anual_motor
from cfdi_app.reports import anual_parametros


@pytest.fixture(autouse=True)
def _sin_leyes_mx(tmp_path, monkeypatch):
    # Hermetico: cifras de la copia incluida, no del repositorio de la maquina.
    monkeypatch.setenv("CFDI_LEYES_MX", str(tmp_path / "no_hay"))


def preparar(registros=None, hoy=sint.HOY):
    return anual_datos.preparar(
        sint.lote() if registros is None else registros, sint.RFC,
        sint.EJERCICIO, hoy)


def vacias(**campos):
    entradas = anual_entradas.Entradas(sint.RFC, sint.EJERCICIO)
    for nombre, valor in campos.items():
        setattr(entradas, nombre, valor)
    return entradas


# --- Ejemplo resuelto de la especificacion fiscal ---------------------------
def _caso_resuelto(isr_sueldos, meta=0.0):
    par = anual_parametros.obtener(2026, hoy=sint.HOY)
    datos = anual_datos.DatosAnual(
        rfc=sint.RFC, nombre=sint.NOMBRE, ejercicio=2026, fecha_corte=sint.HOY,
        modo="proyeccion", parametros=par)
    datos.recibos.append(anual_datos.Recibo(
        uuid="R1", fecha_pago=dt.date(2026, 12, 31), rfc_patron=sint.PATRON,
        patron="X", tipo="O", inicio=None, fin=dt.date(2026, 12, 31),
        periodicidad="04", dias=15, gravado=1330000, exento=66000,
        isr=isr_sueldos, estado_sat="Vigente", orden=1))
    datos.lineas.append(anual_datos.Linea(
        "R1", "P", "001", "Sueldo", "P001|SUELDO", 1330000, 66000, 1396000,
        "LIB"))
    entradas = vacias(
        escalares={"an_Meta": meta},
        tablas={
            "intereses": [{"real_const": 100000, "isr": 14000}],
            "perdidas": [],
            "dividendos": [{"dividendo": 8400, "isr_const": 3600}],
            "otras": [{"rubro": "MED", "importe": 9000},
                      {"rubro": "PPR", "importe": 26000}],
        })
    return anual_motor.calcular(datos, entradas)


def test_ejemplo_resuelto_saldo_actual():
    r = _caso_resuelto(335000)
    assert r["an_Acum"] == pytest.approx(1442000)
    assert r["an_TopePPR"] == pytest.approx(144200)
    assert r["an_Base"] == pytest.approx(1407000)
    assert r["an_ISR"] == pytest.approx(349534.49)
    assert r["an_Neto"] == pytest.approx(-3065.51)
    assert r["an_EspPPR"] == pytest.approx(118200)


@pytest.mark.parametrize("meta, ppr, art185", [
    (0, 0, 0),
    (10000, 21671, 0),
    (30000, 84171, 0),
    (50000, 118200, 29577),
    (60000, 118200, 62911),
])
def test_ejemplo_resuelto_devolucion_buscada(meta, ppr, art185):
    r = _caso_resuelto(335000, meta)
    assert r["an_RecPPR"] == pytest.approx(ppr)
    assert r["an_Rec185"] == pytest.approx(art185)


def test_ejemplo_resuelto_cuando_el_ppr_no_alcanza():
    r = _caso_resuelto(290000)
    assert r["an_Neto"] == pytest.approx(41934.49)
    assert r["an_RecPPR"] == pytest.approx(118200)
    assert r["an_Rec185"] == pytest.approx(12911)
    assert r["an_Falta"] == 0


def test_redondeo_de_pesos_del_codigo_fiscal():
    assert anual_motor.peso_fiscal(10.50) == 10
    assert anual_motor.peso_fiscal(10.51) == 11
    assert anual_motor.peso_fiscal(-10.51) == -11


def test_isr_y_su_inversa():
    tramos = anual_parametros.obtener(2026, hoy=sint.HOY).tarifas["anual"]
    for base in (5000, 200000, 700000, 1600000, 6000000):
        isr = anual_motor.isr_tarifa(base, tramos)
        assert anual_motor.base_para_isr(isr, tramos) == pytest.approx(base, abs=0.05)


# --- Que cuenta y que falta --------------------------------------------------
def test_falta_solo_la_ultima_quincena_y_el_aguinaldo():
    datos = preparar()
    assert [e.pago for e in datos.eventos] == [
        "Aguinaldo", "Quincena 2 de diciembre"]
    assert datos.faltantes == 0


def test_con_la_ultima_quincena_timbrada_no_se_estima_otra_vez():
    datos = preparar(sint.quincenas(dt.date(2026, 12, 31)))
    assert [e.pago for e in datos.eventos] == ["Aguinaldo"]


def test_con_aguinaldo_timbrado_no_se_estima():
    aguinaldo = sint.recibo(
        90, dt.date(2026, 12, 15), isr=3000, tipo="E",
        extra=(("002", "Aguinaldo", 45000, 3519.30),))
    datos = preparar(sint.quincenas() + [aguinaldo])
    assert [e.pago for e in datos.eventos] == ["Quincena 2 de diciembre"]


def test_hueco_antes_del_ultimo_recibo_se_avisa_y_no_se_estima():
    registros = [r for r in sint.quincenas()
                 if r["Fecha Final Pago"] != "2026-05-15"]
    datos = preparar(registros)
    assert datos.faltantes == 1
    assert any("quincena 1 de mayo" in a for a in datos.avisos)
    assert len(datos.eventos) == 2


def test_cancelado_y_repetido_no_suman():
    base = sint.quincenas()
    cancelado = sint.recibo(91, dt.date(2026, 12, 15), estado="Cancelado")
    r = anual_motor.calcular(preparar(base + [cancelado, dict(base[0])]), vacias())
    solo = anual_motor.calcular(preparar(base), vacias())
    assert r["an_Sueldos"] == pytest.approx(solo["an_Sueldos"])
    assert r["an_RetSue"] == pytest.approx(solo["an_RetSue"])


def test_recibo_sustituido_no_suma():
    base = sint.quincenas()
    nuevo = sint.recibo(92, dt.date(2026, 1, 15))
    nuevo.update({"Tipo Relacion": "04", "UUID Relacion": base[0]["UUID"]})
    datos = preparar(base + [nuevo])
    assert sum(r.cuenta for r in datos.recibos) == len(base)


def test_pago_de_otro_anio_no_cuenta():
    viejo = sint.recibo(93, dt.date(2025, 12, 31))
    datos = preparar(sint.quincenas() + [viejo])
    assert not next(r for r in datos.recibos if r.uuid == sint.uuid(93)).cuenta


def test_ejercicio_cerrado_no_proyecta():
    datos = preparar(hoy=dt.date(2027, 3, 1))
    assert datos.modo == "cerrado"
    assert datos.eventos == []


def test_validar_lote():
    assert anual_datos.validar_lote(sint.lote(), sint.RFC, 2026) is None
    assert "físicas" in anual_datos.validar_lote(sint.lote(), "ABC900101AAA", 2026)
    assert "No hay recibos" in anual_datos.validar_lote(sint.lote(), sint.RFC, 2025)


# --- Deducciones -------------------------------------------------------------
def test_propuesta_de_cada_comprobante():
    filas = {f.clave: f for f in preparar().deducciones}

    def de(n):
        return filas[sint.uuid(n)]

    assert (de(101).rubro, de(101).propuesta) == ("MED", "Sí")
    assert de(102).propuesta == "No"                  # efectivo
    assert (de(103).rubro, de(103).propuesta) == ("COL", "Sí")
    assert de(104).propuesta == "No"                  # sin complemento
    assert (de(105).rubro, de(105).propuesta) == ("PPR", "Sí")
    assert (de(106).propuesta, de(106).pagado) == ("Sí", 4000)
    assert de(107).propuesta == "Revisar"             # PPD sin REP
    assert de(108).cancelado
    assert de(109).pagado == -200                     # nota de credito
    assert (de(110).rubro, de(110).propuesta) == ("LEN", "Sí")
    nomina = [f for f in filas.values() if f.fuente == "nomina"]
    assert [(f.rubro, f.propuesta) for f in nomina] == [("GMM", "Revisar")]


def test_totales_con_topes():
    r = anual_motor.calcular(preparar(), vacias())
    # 3000 + 4000 - 200 de medicos; 1500 de lentes (tope 2500)
    assert r.rubros["MED"] == pytest.approx((6800, 6800))
    assert r.rubros["LEN"] == pytest.approx((1500, 1500))
    assert r.rubros["COL"][1] == pytest.approx(12900)   # tope de primaria
    assert r.rubros["PPR"][1] == pytest.approx(10000)
    assert r["an_DedPers"] == pytest.approx(6800 + 1500 + 12900 + 10000)


def test_nota_de_credito_de_colegiatura_resta_antes_del_tope():
    nota = sint.factura(120, 1000.0, "G02", "Bonificación", tipo="NotaCredito",
                        relacionado=sint.uuid(103), tipo_relacion="01",
                        clave="86121500", emisor="COLEGIO DE PRUEBA")
    r = anual_motor.calcular(preparar(sint.lote() + [nota]), vacias())
    # 20,000 - 1,000 = 19,000 sigue arriba del tope de primaria.
    assert r.rubros["COL"][1] == pytest.approx(12900)


def test_cancelado_no_cuenta_como_gasto_facturado():
    cancelada = sint.factura(121, 50000.0, "D01", "Cirugía", estado="Cancelado")
    base = anual_motor.calcular(preparar(), vacias())
    con = anual_motor.calcular(preparar(sint.lote() + [cancelada]), vacias())
    assert con["an_GastoFact"] == pytest.approx(base["an_GastoFact"])


def test_prevision_social_se_limita_con_sueldo_alto():
    datos = preparar()
    r = anual_motor.calcular(datos, vacias())
    ps = next(x for x in r.exentos if x["grupo"] == "PS")
    assert ps["permitido"] == pytest.approx(
        min(ps["exento"], datos.parametros.uma_anual))


def test_capturas_mandan_sobre_la_estimacion():
    datos = preparar()
    base = anual_motor.calcular(datos, vacias())
    quincena = datos.eventos[1]
    sin = anual_motor.calcular(datos, vacias(
        eventos={quincena.clave: {"incluir": "No"}}))
    assert sin["an_Sueldos"] == pytest.approx(base["an_Sueldos"] - 51000)
    con_bono = anual_motor.calcular(datos, vacias(
        manuales=[{"clave": "038", "gravado": 10000, "isr": 3200}]))
    assert con_bono["an_Sueldos"] == pytest.approx(base["an_Sueldos"] + 10000)
    assert con_bono["an_RetSue"] == pytest.approx(base["an_RetSue"] + 3200)


def test_sin_leyes_mx_usa_la_copia_y_lo_dice():
    par = anual_parametros.obtener(2026, hoy=sint.HOY)
    assert par.origen.startswith(anual_parametros.ORIGEN_COPIA)
    assert any("leyes-mx" in a for a in par.avisos)
    assert par.v("pPPRpct") == pytest.approx(0.10)
    assert par.v("p185") == pytest.approx(152000)
