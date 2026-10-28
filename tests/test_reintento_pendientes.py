"""Un comprobante que no llegó a SUNAT tiene que poder llegar después.

El caso real: el chifa cobra, la boleta sale impresa, y justo en ese momento
se cae el internet. El comprobante existe (el cliente se lo llevó y gastó su
número), pero SUNAT no lo tiene. Queda pendiente.

Lo que se prueba acá es que salga de ese estado sin que nadie tenga que
editar un archivo a mano, y sin que el arreglo invente un problema nuevo:
otro número, otra firma, o un "rechazado" para algo que solo estaba
esperando.
"""

import base64
import io
import zipfile
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.consultas import alertas_de
from app.negocios.servicio import ultimo_correlativo
from app.tributacion import reintento
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.sunat.cdr import EstadoComprobante
from app.tributacion.sunat.cliente_soap import (
    URL_CONSULTA_PRODUCCION,
    ClienteSunat,
    Credenciales,
    ErrorDeEnvio,
    RechazoSunat,
    RespuestaConsultaCdr,
    RespuestaSunat,
)
from tests.conftest import solicitud_boleta
from tests.test_cdr import construir_cdr
from tests.test_maestro import admin  # noqa: F401 - fixture
from tests.test_panel import _certificar

BASE = "/api/v1"
REINTENTAR = f"{BASE}/tributacion/pendientes/reintentar"
ACEPTADA = construir_cdr("0", "La Boleta numero B001-00000001, ha sido aceptada")


@pytest.fixture(autouse=True)
def en_carpeta_propia(tmp_path, monkeypatch):
    """El XML firmado se guarda en `storage/` relativo: que sea el de esta prueba."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def sin_margen_en_vuelo(monkeypatch):
    """Acá los pendientes se crean y se reintentan en el mismo segundo.

    En la vida real el reintento espera a que un pendiente deje de estar en
    vuelo; eso tiene su propia prueba, que vuelve a poner el margen.
    """
    from datetime import timedelta

    monkeypatch.setattr(reintento, "margen_en_vuelo", lambda: timedelta(0))


def _zip(cdr: bytes) -> bytes:
    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w") as paquete:
        paquete.writestr("R-doc.xml", cdr)
    return bufer.getvalue()


def _sunat_caida(monkeypatch) -> list:
    envios = []

    def caida(self, nombre, datos):
        envios.append((nombre, datos))
        raise ErrorDeEnvio("SUNAT no responde")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", caida)
    return envios


def _sunat_contesta(monkeypatch, cdr: bytes | None = None) -> list:
    """SUNAT responde. Sin un CDR dado, acepta lo que le llegó, con su número."""
    envios = []

    def responde(self, nombre, datos):
        envios.append((nombre, datos))
        constancia = cdr
        if constancia is None:
            # "20123456789-03-B001-00000002.zip" -> "B001-00000002"
            documento = "-".join(nombre.removesuffix(".zip").split("-")[2:])
            constancia = ACEPTADA.replace(b"B001-00000001", documento.encode())
        return RespuestaSunat(nombre_zip=f"R-{nombre}", contenido_zip=_zip(constancia))

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", responde)
    return envios


def _sunat_falla(monkeypatch, codigo: str, mensaje: str) -> list:
    envios = []

    def falla(self, nombre, datos):
        envios.append((nombre, datos))
        raise RechazoSunat(codigo=codigo, mensaje=mensaje)

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", falla)
    return envios


def _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch, cuantos=1, **cambios):
    """Emite con SUNAT caída: quedan comprobantes pendientes, como en el chifa."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_caida(monkeypatch)
    for _ in range(cuantos):
        r = cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta(**cambios))
        assert r.status_code == 502
    filas = sesion.scalars(select(ComprobanteEmitido).order_by(ComprobanteEmitido.id)).all()
    assert all(f.estado == EstadoComprobante.PENDIENTE.value for f in filas)
    return filas


def _en_produccion(monkeypatch, negocio, sesion):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "SUNAT_ALLOW_PRODUCTION", True)
    negocio.sunat_usuario = "CHIFA01"
    negocio.sunat_password = "clave-sol"
    sesion.commit()


# --- el camino feliz -------------------------------------------------------


def test_un_pendiente_queda_aceptado_al_reintentar(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_contesta(monkeypatch)

    r = cliente_api.post(REINTENTAR)

    assert r.status_code == 200
    assert r.json()["resueltos"] == 1
    assert r.json()["siguen_pendientes"] == 0
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.ACEPTADO.value
    assert fila.codigo_sunat == "0"
    assert Path(fila.cdr_archivo).is_file(), "la constancia tiene que quedar guardada"


def test_se_reenvia_el_mismo_archivo_firmado_con_el_mismo_numero(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Ni se vuelve a firmar ni se vuelve a numerar: es el mismo comprobante."""
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    antes = ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")
    envios = _sunat_contesta(monkeypatch)

    cliente_api.post(REINTENTAR)

    ((nombre, paquete),) = envios
    guardado = Path(fila.xml_archivo)
    assert nombre == guardado.with_suffix(".zip").name
    with zipfile.ZipFile(io.BytesIO(paquete)) as archivo:
        assert archivo.namelist() == [guardado.name]
        assert archivo.read(guardado.name) == guardado.read_bytes()
    assert ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") == antes


def test_la_alerta_se_apaga_cuando_llega(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    assert "envio_incompleto" in {a.tipo for a in alertas_de(sesion, negocio)}

    _sunat_contesta(monkeypatch)
    cliente_api.post(REINTENTAR)

    assert "envio_incompleto" not in {a.tipo for a in alertas_de(sesion, negocio)}


def test_sin_pendientes_no_se_habla_con_sunat(cliente_api, monkeypatch):
    envios = _sunat_contesta(monkeypatch)

    r = cliente_api.post(REINTENTAR)

    assert r.status_code == 200
    assert r.json()["intentados"] == 0
    assert envios == []


# --- SUNAT sigue sin contestar ---------------------------------------------


def test_si_sunat_sigue_caida_queda_pendiente(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)

    r = cliente_api.post(REINTENTAR)

    assert r.status_code == 200
    assert r.json()["resueltos"] == 0
    assert r.json()["siguen_pendientes"] == 1
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.PENDIENTE.value


def test_sin_conexion_no_se_insiste_con_los_demas(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Cada intento sin red cuesta la espera entera. Si el primero no llegó, los demás tampoco."""
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch, cuantos=3)
    envios = _sunat_caida(monkeypatch)

    r = cliente_api.post(REINTENTAR)

    assert len(envios) == 1
    assert r.json()["intentados"] == 1
    assert r.json()["siguen_pendientes"] == 3


# --- lo que contesta SUNAT se lee con cuidado ------------------------------


def test_un_rechazo_en_la_constancia_lo_deja_rechazado(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Y suelta la referencia: la caja tiene que poder cobrar esa cuenta corregida."""
    (fila,) = _pendientes(
        cliente_api, negocio, sesion, tmp_path, monkeypatch, referencia_externa="V-mesa3"
    )
    _sunat_contesta(monkeypatch, construir_cdr("2335", "El dato no cumple con el formato"))

    r = cliente_api.post(REINTENTAR)

    assert r.json()["resueltos"] == 1
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.RECHAZADO.value
    assert fila.codigo_sunat == "2335"
    assert fila.referencia_externa is None


def test_un_fault_de_rechazo_lo_deja_rechazado(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_falla(monkeypatch, "2335", "El dato ingresado no cumple con el formato")

    cliente_api.post(REINTENTAR)

    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.RECHAZADO.value


def test_una_excepcion_de_sunat_no_es_un_rechazo(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """0100-0999 es el sistema de SUNAT que no pudo, no el comprobante que esté mal."""
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_falla(monkeypatch, "0109", "El sistema no puede responder su solicitud")

    r = cliente_api.post(REINTENTAR)

    assert r.json()["resueltos"] == 0
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.PENDIENTE.value
    assert fila.codigo_sunat == "0109", "queda anotado por qué sigue pendiente"


# --- lo que reenviar solo no arregla ----------------------------------------


def test_con_la_clave_sol_mal_no_se_reintenta_solo(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Cada reenvío con la clave mal es un ingreso fallido: puede trabar al usuario SOL."""
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    envios = _sunat_falla(monkeypatch, "0102", "Usuario o contraseña incorrectos")
    cliente_api.post(REINTENTAR)
    assert len(envios) == 1

    reintento.reintentar_todos(sesion)
    reintento.reintentar_todos(sesion)

    assert len(envios) == 1, "la ronda automática lo deja quieto"
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.PENDIENTE.value, "sigue sin informar: no es rechazo"
    assert fila.requiere_revision
    assert fila.como_dict()["requiere_revision"] is True


def test_corregida_la_clave_se_reintenta_a_pedido(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_falla(monkeypatch, "0102", "Usuario o contraseña incorrectos")
    cliente_api.post(REINTENTAR)
    _sunat_contesta(monkeypatch)

    r = cliente_api.post(REINTENTAR)

    assert r.json()["resueltos"] == 1
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.ACEPTADO.value
    assert not fila.requiere_revision


def test_con_la_clave_sol_mal_no_se_manda_el_resto(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Los demás saldrían con el mismo usuario: un intento fallido alcanza."""
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch, cuantos=3)
    envios = _sunat_falla(monkeypatch, "0102", "Usuario o contraseña incorrectos")

    r = cliente_api.post(REINTENTAR)

    assert len(envios) == 1
    assert r.json()["siguen_pendientes"] == 3


def test_un_archivo_que_sunat_no_puede_leer_no_corta_a_los_demas(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Es de ese comprobante: los demás se intentan igual."""
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch, cuantos=2)
    envios = _sunat_falla(monkeypatch, "0306", "No se puede leer (parsear) el archivo XML")

    cliente_api.post(REINTENTAR)
    reintento.reintentar_todos(sesion)

    assert len(envios) == 2, "uno por comprobante, y la ronda automática ninguno más"


def test_una_excepcion_pasajera_se_sigue_reintentando_sola(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    envios = _sunat_falla(monkeypatch, "0109", "El sistema no puede responder su solicitud")

    reintento.reintentar_todos(sesion)
    reintento.reintentar_todos(sesion)

    assert len(envios) == 2


def test_la_alerta_dice_que_corregir(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch, cuantos=2)
    _sunat_falla(monkeypatch, "0102", "Usuario o contraseña incorrectos")
    cliente_api.post(REINTENTAR)

    alertas = {a.tipo: a for a in alertas_de(sesion, negocio)}

    assert "Clave SOL" in alertas["clave_sol_rechazada"].accion
    assert "0102" in alertas["clave_sol_rechazada"].detalle
    # El primero quedó a revisar; el segundo no se llegó a mandar y se sigue
    # reintentando solo.
    assert alertas["clave_sol_rechazada"].titulo.startswith("SUNAT no acepta el usuario SOL: 1")
    assert alertas["envio_incompleto"].titulo.startswith("1 comprobante")


@pytest.mark.parametrize(
    ("codigo", "revisar", "de_credenciales"),
    [
        ("0102", True, True),
        ("102", True, True),
        (111, True, True),
        ("0156", True, False),
        ("0306", True, False),
        ("0109", False, False),
        ("0130", False, False),
        ("1033", False, False),
        (None, False, False),
    ],
)
def test_que_codigos_esperan_revision(codigo, revisar, de_credenciales):
    from app.tributacion.sunat.cdr import es_de_credenciales, requiere_revision

    assert requiere_revision(codigo) is revisar
    assert es_de_credenciales(codigo) is de_credenciales


def test_ya_registrado_no_se_vuelve_a_mandar(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """1033 dice que la primera vez sí llegó. Insistir daría 1033 para siempre."""
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    envios = _sunat_falla(monkeypatch, "1033", "El comprobante fue registrado previamente")

    cliente_api.post(REINTENTAR)
    cliente_api.post(REINTENTAR)

    assert len(envios) == 1
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.PENDIENTE.value
    assert fila.codigo_sunat == "1033"


def test_una_constancia_de_otro_comprobante_no_se_anota(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_contesta(monkeypatch, ACEPTADA.replace(b"B001-00000001", b"B001-00000007"))

    r = cliente_api.post(REINTENTAR)

    assert r.json()["resueltos"] == 0
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.PENDIENTE.value


def test_la_constancia_puede_nombrarlo_sin_ceros(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_contesta(monkeypatch, ACEPTADA.replace(b"B001-00000001", b"B001-1"))

    cliente_api.post(REINTENTAR)

    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.ACEPTADO.value


# --- en producción, primero se pregunta ------------------------------------


def _consulta(monkeypatch, respuesta) -> list:
    consultas = []

    def consultar(self, tipo, serie, numero):
        consultas.append((self.url, tipo, serie, numero))
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    monkeypatch.setattr(ClienteSunat, "consultar_cdr", consultar)
    return consultas


def test_en_produccion_si_sunat_ya_lo_tenia_no_se_reenvia(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """El envío llegó y lo que se perdió fue la respuesta: se recupera la constancia."""
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _en_produccion(monkeypatch, negocio, sesion)
    consultas = _consulta(
        monkeypatch, RespuestaConsultaCdr("0004", "La constancia existe", _zip(ACEPTADA))
    )
    envios = _sunat_contesta(monkeypatch)

    r = cliente_api.post(REINTENTAR)

    assert consultas == [(URL_CONSULTA_PRODUCCION, "03", "B001", 1)]
    assert envios == []
    assert r.json()["resultados"][0]["como"] == "consulta"
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.ACEPTADO.value


def test_en_produccion_si_no_lo_tiene_se_reenvia(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _en_produccion(monkeypatch, negocio, sesion)
    _consulta(monkeypatch, RespuestaConsultaCdr("0011", "El comprobante no existe", None))
    envios = _sunat_contesta(monkeypatch)

    cliente_api.post(REINTENTAR)

    assert len(envios) == 1
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.ACEPTADO.value


def test_en_produccion_si_la_consulta_falla_igual_se_reenvia(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Reenviar es seguro aunque no se haya podido preguntar: lo peor es un 1033."""
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _en_produccion(monkeypatch, negocio, sesion)
    _consulta(monkeypatch, ErrorDeEnvio("billConsultService no responde"))
    envios = _sunat_contesta(monkeypatch)

    cliente_api.post(REINTENTAR)

    assert len(envios) == 1
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.ACEPTADO.value


def test_en_beta_no_se_consulta(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """Beta no tiene servicio de consulta: preguntarle sería esperar en vano."""
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    consultas = _consulta(monkeypatch, ErrorDeEnvio("no debería llamarse"))
    _sunat_contesta(monkeypatch)

    cliente_api.post(REINTENTAR)

    assert consultas == []


# --- lo que todavía está en vuelo no se toca -------------------------------


def test_un_pendiente_recien_emitido_no_se_reintenta(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """La emisión lo registra como pendiente antes de mandarlo: puede estar en camino."""
    from datetime import timedelta

    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    monkeypatch.setattr(reintento, "margen_en_vuelo", lambda: timedelta(minutes=1))
    envios = _sunat_contesta(monkeypatch)

    r = cliente_api.post(REINTENTAR)

    assert envios == []
    assert r.json()["intentados"] == 0
    assert r.json()["siguen_pendientes"] == 1, "se cuenta igual: sigue sin llegar"

    fila.emitido_en -= timedelta(minutes=2)
    sesion.commit()
    cliente_api.post(REINTENTAR)

    assert len(envios) == 1, "pasado el margen, sí"


def test_el_margen_cubre_la_espera_maxima_a_sunat(monkeypatch):
    from app.core.config import settings as ajustes

    monkeypatch.undo()  # el margen de verdad, sin el atajo de las demás pruebas
    monkeypatch.setattr(ajustes, "SUNAT_ESPERA", 45.0)

    assert reintento.margen_en_vuelo().total_seconds() >= 3 * 45


# --- uno a la vez, y quién puede -------------------------------------------


def test_dos_reintentos_a_la_vez_no_se_pisan(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    envios = _sunat_contesta(monkeypatch)

    with reintento._turno_del(negocio):
        r = cliente_api.post(REINTENTAR)

    assert r.status_code == 409
    assert envios == []


def test_desde_la_consola_se_reintenta(
    cliente_api,
    admin,  # noqa: F811
    negocio,
    sesion,
    tmp_path,
    monkeypatch,
):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_contesta(monkeypatch)

    r = admin.post(f"{BASE}/maestro/negocios/{negocio.ruc}/pendientes/reintentar")

    assert r.status_code == 200
    assert r.json()["resueltos"] == 1
    sesion.refresh(fila)
    assert fila.estado == EstadoComprobante.ACEPTADO.value


def test_un_contador_no_puede_reintentar(cliente_sin_llave, negocio, sesion):
    from app.core.usuarios import Rol, crear_usuario

    crear_usuario(
        sesion,
        correo="conta@minat.pe",
        nombre="Contador",
        contrasena="clave larga",
        rol=Rol.CONTADOR,
    )
    cliente_sin_llave.post(
        f"{BASE}/sesion", json={"correo": "conta@minat.pe", "contrasena": "clave larga"}
    )

    r = cliente_sin_llave.post(f"{BASE}/maestro/negocios/{negocio.ruc}/pendientes/reintentar")

    assert r.status_code == 403


# --- solo, cada tantos minutos ---------------------------------------------


def test_la_ronda_automatica_los_resuelve(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch, cuantos=2)
    _sunat_contesta(monkeypatch)

    assert reintento.reintentar_todos(sesion) == 2
    assert reintento.pendientes_de(sesion, negocio) == []


def test_la_ronda_automatica_no_toca_negocios_dados_de_baja(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    negocio.activo = False
    sesion.commit()
    envios = _sunat_contesta(monkeypatch)

    assert reintento.reintentar_todos(sesion) == 0
    assert envios == []


def test_la_ronda_automatica_sigue_si_un_negocio_no_tiene_clave_sol(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """En producción sin clave SOL no hay cómo enviar; la ronda no revienta por eso."""
    _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "SUNAT_ALLOW_PRODUCTION", True)
    monkeypatch.setattr(settings, "SUNAT_USER", "")
    monkeypatch.setattr(settings, "SUNAT_PASSWORD", "")

    assert reintento.reintentar_todos(sesion) == 0


# --- el cliente SOAP de la consulta ----------------------------------------


def _respuesta_consulta(estado: str) -> httpx.Response:
    sobre = f"""<?xml version="1.0" encoding="UTF-8"?>
<soap-env:Envelope xmlns:soap-env="http://schemas.xmlsoap.org/soap/envelope/">
  <soap-env:Body>
    <ns2:getStatusCdrResponse xmlns:ns2="http://service.sunat.gob.pe">
      <statusCdr>{estado}</statusCdr>
    </ns2:getStatusCdrResponse>
  </soap-env:Body>
</soap-env:Envelope>"""
    return httpx.Response(200, content=sobre.encode())


def test_la_consulta_pide_el_comprobante_y_trae_la_constancia(monkeypatch):
    pedidos = []
    contenido = base64.b64encode(_zip(ACEPTADA)).decode()

    def post(url, content, headers, timeout):
        pedidos.append((url, content, headers))
        return _respuesta_consulta(
            f"<content>{contenido}</content><statusCode>0004</statusCode>"
            "<statusMessage>La constancia existe</statusMessage>"
        )

    monkeypatch.setattr(httpx, "post", post)
    cliente = ClienteSunat(
        Credenciales(ruc="20123456789", usuario="CHIFA01", password="x"),
        url=URL_CONSULTA_PRODUCCION,
    )

    respuesta = cliente.consultar_cdr("01", "F001", 25)

    ((url, cuerpo, cabeceras),) = pedidos
    assert url == URL_CONSULTA_PRODUCCION
    assert cabeceras["SOAPAction"] == "urn:getStatusCdr"
    for pedazo in (
        b"<rucComprobante>20123456789</rucComprobante>",
        b"<tipoComprobante>01</tipoComprobante>",
        b"<serieComprobante>F001</serieComprobante>",
        b"<numeroComprobante>25</numeroComprobante>",
    ):
        assert pedazo in cuerpo
    assert respuesta.codigo == "0004"
    assert respuesta.contenido_zip == _zip(ACEPTADA)


def test_la_consulta_sin_constancia_no_es_un_error(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *a, **k: _respuesta_consulta(
            "<statusCode>0011</statusCode><statusMessage>No existe</statusMessage>"
        ),
    )
    cliente = ClienteSunat(Credenciales(ruc="20123456789", usuario="U", password="x"))

    respuesta = cliente.consultar_cdr("03", "B001", 1)

    assert respuesta.codigo == "0011"
    assert respuesta.contenido_zip is None
