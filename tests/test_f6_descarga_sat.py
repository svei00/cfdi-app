"""F6 (D66-D70): descarga masiva del SAT, sin red (SatFalso) y con una e.firma
sintetica. Los sobres firmados se compararon ademas, fuera del repo, contra los
mensajes de referencia de phpcfdi con la e.firma publica de pruebas del SAT."""
import base64
import hashlib
import logging
import os
import pickle
import re
import urllib.error
import uuid as uuidlib
import xml.etree.ElementTree as ET
from datetime import datetime

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

import efirma_sintetica as fs
from sat_falso import SatFalso, cfdi, hacer_zip
from cfdi_app.sat_descarga import (archivador, cliente, efirma, periodos,
                                  servicio, soap)
from cfdi_app.sat_descarga import solicitudes as sol

RFC, OTRO = fs.RFC, "BBB010101BBB"
U1, U2, U3 = (str(uuidlib.UUID(int=i)) for i in (0xA1, 0xB2, 0xC3))


@pytest.fixture(scope="module")
def archivos(tmp_path_factory):
    return fs.crear(tmp_path_factory.mktemp("fiel"))


@pytest.fixture(scope="module")
def firma(archivos):
    return efirma.cargar(*archivos, fs.CONTRASENA)


@pytest.fixture
def armar(tmp_path, firma):
    """armar(sat) -> (servicio, bitacora, boveda, lineas de log)."""
    def _armar(sat):
        bitacora = sol.Bitacora(str(tmp_path / "d.sqlite"))
        log = []
        s = servicio.ServicioDescarga(
            cliente.ClienteSat(firma, transporte=sat, dormir=lambda _s: None),
            bitacora, str(tmp_path / "boveda"), str(tmp_path / "paquetes"), on_log=log.append)
        return s, bitacora, tmp_path / "boveda", log
    return _armar


# --- e.firma ------------------------------------------------------------------

@pytest.mark.parametrize("opciones, contrasena, texto", [
    ({}, "otra", "contraseña no abre"),
    ({}, "", "Escribe la contraseña"),
    ({"sello": True}, fs.CONTRASENA, "sello digital"),
    ({"dias": -1}, fs.CONTRASENA, "venció"),
])
def test_efirma_rechazada_con_mensaje_claro(tmp_path, opciones, contrasena, texto):
    with pytest.raises(efirma.ErrorEfirma, match=texto) as exc:
        efirma.cargar(*fs.crear(tmp_path, **opciones), contrasena)
    assert exc.value.__cause__ is None
    if contrasena:
        assert contrasena not in str(exc.value)


def test_cer_y_key_de_distinta_efirma(tmp_path, archivos):
    _, otra_key = fs.crear(tmp_path, nombre="otra")
    with pytest.raises(efirma.ErrorEfirma, match="distintas"):
        efirma.cargar(archivos[0], otra_key, fs.CONTRASENA)


def test_la_efirma_abierta_no_conserva_la_contrasena_ni_se_serializa(firma):
    assert fs.CONTRASENA not in repr(vars(firma)) + repr(vars(firma.certificado)) + repr(firma)
    with pytest.raises(TypeError):
        pickle.dumps(firma)


# --- Sobres firmados ------------------------------------------------------------

def _comprobar_sello(sobre, canonico, archivos):
    """El digest cubre `canonico` y el sello abre con la llave del .cer."""
    digest = re.search("<DigestValue>(.*?)</DigestValue>", sobre)[1]
    assert digest == base64.b64encode(hashlib.sha1(canonico.encode()).digest()).decode()
    firmado = re.search("(<SignedInfo>.*?</SignedInfo>)", sobre)[1].replace(
        "<SignedInfo>", '<SignedInfo xmlns="http://www.w3.org/2000/09/xmldsig#">')
    with open(archivos[0], "rb") as f:
        publica = x509.load_der_x509_certificate(f.read()).public_key()
    publica.verify(base64.b64decode(re.search("<SignatureValue>(.*?)</", sobre)[1]),
                   firmado.encode(), padding.PKCS1v15(), hashes.SHA1())


@pytest.mark.parametrize("tipo, operacion, esperados", [
    ("Emitidas", "SolicitaDescargaEmitidos",
     {"RfcEmisor": RFC, "EstadoComprobante": "Todos"}),
    ("Recibidas", "SolicitaDescargaRecibidos",
     {"RfcReceptor": RFC, "EstadoComprobante": "Vigente"}),
])
def test_solicitud_firmada(firma, archivos, tipo, operacion, esperados):
    sobre = soap.sobre_solicitar(
        firma, tipo, datetime(2026, 11, 1), datetime(2026, 11, 30, 23, 59, 59))
    nodo = next(n for n in ET.fromstring(sobre).iter() if n.tag.endswith("}solicitud"))
    assert dict(nodo.attrib) == {
        "FechaInicial": "2026-11-01T00:00:00", "FechaFinal": "2026-11-30T23:59:59",
        "RfcSolicitante": RFC, "TipoSolicitud": "CFDI", **esperados}
    attrs = re.search(r"<des:solicitud ([^>]*)>", sobre)[1]
    _comprobar_sello(
        sobre, f'<des:{operacion} xmlns:des="{soap.NS_DESCARGA}"><des:solicitud {attrs}>'
               f"</des:solicitud></des:{operacion}>", archivos)


def test_autenticacion_firmada(firma, archivos):
    sobre = soap.sobre_autenticar(
        firma, datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 10, 5), "uuid-x-1")
    ET.fromstring(sobre)
    _comprobar_sello(
        sobre, f'<u:Timestamp xmlns:u="{soap._NS_UTILIDAD}" u:Id="_0">'
               "<u:Created>2026-12-01T10:00:00.000Z</u:Created>"
               "<u:Expires>2026-12-01T10:05:00.000Z</u:Expires></u:Timestamp>", archivos)


def test_rfc_con_ampersand_se_escapa():
    assert soap._atributos({"b": 'X&"Y', "a": "1", "c": ""}) == 'a="1" b="X&amp;&quot;Y"'


# --- Cliente --------------------------------------------------------------------

def test_token_se_reutiliza_y_se_renueva_al_vencer(firma):
    sat, reloj = SatFalso(), [0.0]
    c = cliente.ClienteSat(firma, transporte=sat, reloj=lambda: reloj[0])
    c.verificar("f"), c.verificar("f")
    assert sat.operaciones().count("Autentica") == 1
    reloj[0] = 280.0
    c.verificar("f")
    assert sat.operaciones().count("Autentica") == 2


def test_reintenta_verificar_pero_nunca_solicitar(firma):
    sat, fallas = SatFalso(), []

    def inestable(url, accion, cuerpo, token=None):
        if not accion.endswith("Autentica") and not fallas.count(accion):
            fallas.append(accion)
            raise cliente.ErrorRed("corte")
        return sat(url, accion, cuerpo, token)
    c = cliente.ClienteSat(firma, transporte=inestable, dormir=lambda _s: None)
    assert c.verificar("f")["codigo"] == 5000
    with pytest.raises(cliente.ErrorRed):
        c.solicitar("Emitidas", datetime(2026, 1, 1), datetime(2026, 1, 31))
    assert "SolicitaDescargaEmitidos" not in sat.operaciones()


def test_transporte_traduce_errores_de_red(monkeypatch):
    def sin_red(*_a, **_k):
        raise urllib.error.URLError("x")
    monkeypatch.setattr("urllib.request.urlopen", sin_red)
    with pytest.raises(cliente.ErrorRed, match="No se pudo conectar"):
        cliente.transporte_http("https://x.sat.gob.mx", "a", "<x/>")


# --- Periodos -------------------------------------------------------------------

AHORA = datetime(2026, 12, 22, 12, 0, 0)


@pytest.mark.parametrize("periodo, variante, esperado", [
    ("2026-11", 0, (datetime(2026, 11, 1), datetime(2026, 11, 30, 23, 59, 59))),
    ("2026-11", 2, (datetime(2026, 11, 1), datetime(2026, 12, 1, 0, 0, 1))),
    ("2026-12", 1, (datetime(2026, 12, 1), datetime(2026, 12, 22, 11, 58, 59))),
    ("2020-12", 0, (datetime(2020, 12, 22), datetime(2020, 12, 31, 23, 59, 59))),
])
def test_ventana(periodo, variante, esperado):
    assert servicio.ventana(periodo, variante, AHORA) == esperado


@pytest.mark.parametrize("periodo", ["2027-01", "2020-11"])
def test_ventana_fuera_de_rango(periodo):
    with pytest.raises(ValueError):
        servicio.ventana(periodo, 0, AHORA)


def test_ventana_en_29_de_febrero():
    assert servicio.ventana("2022-02", 0, datetime(2028, 2, 29))[0] == datetime(2022, 2, 28)


# --- Archivado ------------------------------------------------------------------

def test_archiva_por_fecha_de_emision_no_de_timbrado(tmp_path):
    z = hacer_zip({f"{U1.upper()}.xml": cfdi(
        U1.upper(), "2026-10-31T23:00:00", OTRO, RFC, timbrado="2026-11-01T00:10:00")})
    r = archivador.archivar_zip(z, str(tmp_path), RFC, "Recibidas", set())
    assert r == {"guardados": 1, "existentes": 0, "problemas": []}
    assert (tmp_path / RFC / "Recibidas" / "2026" / "10" / f"{U1}.xml").is_file()
    assert not list(tmp_path.rglob("*.tmp"))


def test_no_duplica_lo_que_ya_existe_en_otro_mes_ni_en_un_zip(tmp_path):
    otra = tmp_path / RFC / "Recibidas" / "2025" / "01"
    otra.mkdir(parents=True)
    (otra / f"{U1.upper()}.xml").write_text("original")
    (otra / "lote.zip").write_bytes(hacer_zip({f"{U2}.xml": "x"}))
    z = hacer_zip({f"{u}.xml": cfdi(u, "2026-11-05T10:00:00", OTRO, RFC) for u in (U1, U2, U3)})
    indice = archivador.indice_uuid(str(tmp_path), RFC, "Recibidas")
    r = archivador.archivar_zip(z, str(tmp_path), RFC, "Recibidas", indice)
    assert (r["guardados"], r["existentes"]) == (1, 2)
    assert (otra / f"{U1.upper()}.xml").read_text() == "original"


def test_xml_raro_no_detiene_al_resto_ni_sale_de_la_boveda(tmp_path):
    boveda = tmp_path / "boveda"
    z = hacer_zip({
        "../../fuera.xml": cfdi(U1, "2026-11-05T10:00:00", OTRO, RFC),
        "roto.xml": "<a", "sin_timbre.xml": '<a Fecha="2026-11-05T10:00:00"/>',
        "ajeno.xml": cfdi(U2, "2026-11-05T10:00:00", OTRO, OTRO),
        "malicioso.xml": cfdi("../../x", "2026-11-05T10:00:00", OTRO, RFC),
        "leeme.txt": "hola"})
    r = archivador.archivar_zip(z, str(boveda), RFC, "Recibidas", set())
    assert r["guardados"] == 1 and len(r["problemas"]) == 4
    assert [p.name for p in tmp_path.rglob("*.xml")] == [f"{U1}.xml"]
    assert (boveda / RFC / "Recibidas" / "2026" / "11" / f"{U1}.xml").is_file()


# --- Flujo completo ---------------------------------------------------------------

def test_flujo_completo_mas_de_500_en_dos_paquetes(armar):
    uuids = [str(uuidlib.UUID(int=i)) for i in range(1, 1201)]
    mitades = {"P_01": uuids[:700], "P_02": uuids[700:]}
    sat = SatFalso(
        paquetes={p: hacer_zip({f"{u}.xml": cfdi(u, "2026-11-05T10:00:00", OTRO, RFC)
                                for u in us}) for p, us in mitades.items()},
        verificaciones=[(1, 5000, 0, []), (2, 5000, 0, []), (3, 5000, 1200, ["P_01", "P_02"])])
    s, bitacora, boveda, _ = armar(sat)
    assert s.solicitar(["Recibidas"], ["2026-11"]) == 1
    assert s.revisar() == 0 and s.revisar() == 0     # el SAT sigue trabajando
    assert bitacora.activas(RFC)[0]["estado"] == sol.EN_PROCESO
    assert s.revisar() == 1200
    fila = bitacora.listar()[0]
    assert (fila["estado"], fila["guardados"], fila["num_cfdi"]) == (sol.COMPLETA, 1200, 1200)
    assert len(list((boveda / RFC / "Recibidas" / "2026" / "11").glob("*.xml"))) == 1200
    assert not os.listdir(s.carpeta_paquetes)        # ZIP archivado = ZIP borrado
    assert bitacora.activas() == [] and s.revisar() == 0


def test_no_repite_un_periodo_en_espera_y_varia_si_ya_termino(armar):
    sat = SatFalso(verificaciones=[(5, 5004, 0, [])])
    s, bitacora, _, _ = armar(sat)
    s.solicitar(["Emitidas"], ["2026-10"])
    assert s.solicitar(["Emitidas"], ["2026-10"]) == 0
    s.revisar()
    assert bitacora.listar()[0]["estado"] == sol.VACIA
    assert s.solicitar(["Emitidas"], ["2026-10"]) == 1
    finales = [re.search('FechaFinal="([^"]+)"', c)[1]
               for c in sat.cuerpos("SolicitaDescargaEmitidos")]
    assert finales == ["2026-10-31T23:59:59", "2026-11-01T00:00:00"]


def test_solicitud_agotada_o_duplicada_se_pide_con_otra_ventana(armar):
    sat = SatFalso(codigos_solicitud=[5002, 5005, 5000])
    s, bitacora, _, _ = armar(sat)
    assert s.solicitar(["Emitidas"], ["2026-10"]) == 1
    assert len(set(sat.cuerpos("SolicitaDescargaEmitidos"))) == 3
    assert len(bitacora.listar()) == 1


def test_efirma_rechazada_por_el_sat_corta_sin_insistir(armar):
    llamadas = []

    def rechaza(url, accion, cuerpo, token=None):
        llamadas.append(accion)
        return (b'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
                b"<s:Fault><faultstring>verifying security</faultstring></s:Fault>"
                b"</s:Body></s:Envelope>")
    s, bitacora, _, log = armar(rechaza)
    assert s.solicitar(["Emitidas", "Recibidas"], ["2026-09", "2026-10"]) == 0
    assert len(llamadas) == 1 and "no aceptó la e.firma" in log[0]
    bitacora.agregar("f1", RFC, "Emitidas", "2026-10")
    bitacora.agregar("f2", RFC, "Emitidas", "2026-09")
    s.revisar()
    assert len(llamadas) == 2 and len(bitacora.activas(RFC)) == 2


def test_rechazo_se_informa_y_queda_en_la_tabla(armar):
    s, bitacora, _, log = armar(SatFalso(codigos_solicitud=[301]))
    assert s.solicitar(["Emitidas"], ["2026-10"]) == 0
    fila = bitacora.listar()[0]
    assert fila["estado"] == sol.RECHAZADA and "301" in fila["mensaje"]
    assert bitacora.activas() == [] and "301" in log[-1]


def test_sin_red_lo_que_falta_queda_anotado_y_se_manda_despues(armar, firma):
    sat, cortes = SatFalso(), [True]

    def inestable(url, accion, cuerpo, token=None):
        if "Solicita" in accion and cortes:
            cortes.pop()
            raise cliente.ErrorRed("Sin conexión.")
        return sat(url, accion, cuerpo, token)
    s, bitacora, _, _ = armar(inestable)
    assert s.solicitar(["Emitidas"], ["2026-10", "2026-09"]) == 0
    assert {f["estado"] for f in bitacora.activas(RFC)} == {sol.POR_PEDIR}
    s.revisar()
    assert {f["estado"] for f in bitacora.activas(RFC)} == {sol.EN_PROCESO}
    assert len(bitacora.listar()) == 2


def test_al_cancelar_lo_que_falta_por_pedir_no_se_pierde(tmp_path, firma):
    bitacora = sol.Bitacora(str(tmp_path / "d.sqlite"))
    s = servicio.ServicioDescarga(
        cliente.ClienteSat(firma, transporte=SatFalso()), bitacora,
        str(tmp_path / "b"), str(tmp_path / "p"), cancelado=lambda: True)
    s.solicitar(["Emitidas", "Recibidas"], ["2025"])
    assert [f["estado"] for f in bitacora.activas(RFC)] == [sol.POR_PEDIR] * 2


def test_lo_que_quedo_a_medio_enviar_se_marca_al_arrancar(tmp_path):
    bitacora = sol.Bitacora(str(tmp_path / "d.sqlite"))
    bitacora.agregar("local-x", RFC, "Emitidas", "2026-10", estado=sol.ENVIANDO)
    bitacora.cerrar_huerfanas()
    fila = bitacora.listar()[0]
    assert fila["estado"] == sol.RECHAZADA and "se cerró" in fila["mensaje"]


@pytest.mark.parametrize("periodo, partes", [
    ("2025", [f"2025-{m:02d}" for m in range(1, 13)]),
    ("2026-11", ["2026-11-01/2026-11-15", "2026-11-16/2026-11-30"])])
def test_si_pasa_del_tope_del_sat_se_pide_en_partes(armar, periodo, partes):
    sat = SatFalso(verificaciones=[(5, 5003, 0, []), (1, 5000, 0, [])])
    s, bitacora, _, _ = armar(sat)
    s.solicitar(["Recibidas"], [periodo])
    s.revisar()
    filas = {f["periodo"]: f["estado"] for f in bitacora.listar()}
    assert filas.pop(periodo) == sol.DIVIDIDA
    assert sorted(filas) == partes and set(filas.values()) == {sol.EN_PROCESO}


# --- Formas de periodo ------------------------------------------------------------

@pytest.mark.parametrize("periodo, texto, ventana", [
    ("2025", "Año 2025", (datetime(2025, 1, 1), datetime(2025, 12, 31, 23, 59, 59))),
    ("2026-11-05/2026-11-05", "5 nov 2026",
     (datetime(2026, 11, 5), datetime(2026, 11, 5, 23, 59, 59))),
    ("2026-12-01/2026-12-15", "1 al 15 dic 2026",
     (datetime(2026, 12, 1), datetime(2026, 12, 15, 23, 59, 59))),
    ("2025-12-28/2026-01-03", "28 dic 2025 al 3 ene 2026",
     (datetime(2025, 12, 28), datetime(2026, 1, 3, 23, 59, 59))),
])
def test_periodos_por_dias_y_por_anio(periodo, texto, ventana):
    assert periodos.texto(periodo) == texto
    assert servicio.ventana(periodo, 0, AHORA) == ventana


def test_todo_de_golpe_es_un_periodo_por_anio():
    todos = periodos.todo(AHORA.date(), servicio.ANIOS_ATRAS)
    assert todos == ["2026", "2025", "2024", "2023", "2022", "2021", "2020"]
    assert servicio.ventana(todos[-1], 0, AHORA)[0] == datetime(2020, 12, 22)
    assert servicio.ventana(todos[0], 0, AHORA)[1] < AHORA


def test_error_de_disco_deja_el_paquete_pendiente_sin_volver_a_bajarlo(armar, monkeypatch):
    sat = SatFalso(paquetes={"P": hacer_zip({"a.xml": cfdi(U1, "2026-11-05T10:00:00", RFC, OTRO)})},
                   verificaciones=[(3, 5000, 1, ["P"])])
    s, bitacora, _, _ = armar(sat)
    s.solicitar(["Emitidas"], ["2026-11"])
    real = archivador.archivar_zip

    def disco_lleno(*_a, **_opciones):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(archivador, "archivar_zip", disco_lleno)
    assert s.revisar() == 0
    assert bitacora.activas(RFC)[0]["estado"] == sol.LISTA
    monkeypatch.setattr(archivador, "archivar_zip", real)
    assert s.revisar() == 1
    assert sat.operaciones().count("Descargar") == 1


def test_paquete_vencido_y_faltantes_se_avisan(armar):
    sat = SatFalso(paquetes={"P": hacer_zip({"a.xml": cfdi(U1, "2026-11-05T10:00:00", RFC, OTRO)})},
                   verificaciones=[(3, 5000, 5, ["P"]), (3, 5000, 1, ["YA_NO_EXISTE"])])
    s, bitacora, _, _ = armar(sat)
    s.solicitar(["Emitidas"], ["2026-11", "2026-10"])
    s.revisar()
    por_mes = {f["periodo"]: f for f in bitacora.listar()}
    assert "faltan 4" in por_mes["2026-11"]["mensaje"]
    assert por_mes["2026-10"]["estado"] == sol.FALLO


def test_nada_secreto_en_log_ni_en_disco(armar, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    sat = SatFalso(paquetes={"P": hacer_zip({"a.xml": cfdi(U1, "2026-11-05T10:00:00", RFC, OTRO)})},
                   verificaciones=[(3, 5000, 1, ["P"])])
    s, bitacora, _, log = armar(sat)
    bitacora.registrar_consentimiento(RFC, "Autorizo")
    s.solicitar(["Emitidas"], ["2026-11"])
    s.revisar()
    texto = caplog.text + "\n".join(log)
    assert "TOKEN" not in texto and "SignatureValue" not in texto
    disco = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    for secreto in (fs.CONTRASENA.encode(), b"TOKEN", b"SignatureValue"):
        assert secreto not in disco


def test_archivar_avisa_el_avance_cada_tanto_y_al_terminar(tmp_path):
    xmls = {f"{i}.xml": cfdi(str(uuidlib.UUID(int=i)), "2026-01-05T10:00:00", OTRO, RFC)
            for i in range(1, 61)}
    avisos = []
    r = archivador.archivar_zip(hacer_zip(xmls), str(tmp_path), RFC, "Recibidas", set(),
                                on_avance=lambda k, n: avisos.append((k, n)))
    assert r["guardados"] == 60
    assert avisos == [(0, 60), (25, 60), (50, 60), (60, 60)]


def test_si_faltan_cfdi_la_solicitud_no_queda_como_archivada(armar):
    sat = SatFalso(paquetes={"P": hacer_zip(
        {"a.xml": cfdi(U1, "2026-01-05T10:00:00", OTRO, RFC)})},
        verificaciones=[(3, 5000, 2, ["P"])])      # anuncia 2, el ZIP trae 1
    s, bitacora, _boveda, _log = armar(sat)
    s.solicitar(["Recibidas"], ["2026-01"])
    assert s.revisar() == 1
    fila = bitacora.listar()[0]
    assert fila["estado"] == sol.INCOMPLETA and "faltan 1" in fila["mensaje"]
    assert bitacora.activas(RFC) == []
