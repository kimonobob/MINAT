"""Lo que tiene que aguantar una emisión cuando SUNAT o el equipo fallan.

Cada prueba de acá describe un caso que en la auditoría de MINAT 1.0 salía
mal, y falló antes de su arreglo:

- Una excepción de SUNAT (0100-0999: su sistema no pudo) se registraba como
  RECHAZO. En una factura eso le dice a la caja que gaste otro número, para
  un comprobante que no tenía nada malo.
- Una venta rechazada en la constancia conservaba su referencia, así que la
  caja no podía volver a cobrar esa cuenta con los datos corregidos.
- Si el programa se caía mientras esperaba a SUNAT, el comprobante no quedaba
  en el registro: el número estaba gastado y el XML firmado en disco, pero
  nada lo reintentaba porque no había fila. Ahora la fila se escribe ANTES
  de enviar.
"""

import io
import zipfile

import pytest
from sqlalchemy import select

from app.negocios.comprobantes import ComprobanteEmitido
from app.tributacion.sunat.cdr import EstadoComprobante
from app.tributacion.sunat.cliente_soap import ClienteSunat, RechazoSunat, RespuestaSunat
from tests.conftest import solicitud_boleta
from tests.test_cdr import construir_cdr
from tests.test_panel import _certificar, _sunat_responde

ENVIAR = "/api/v1/tributacion/enviar"


@pytest.fixture(autouse=True)
def en_carpeta_propia(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def _filas(sesion):
    return sesion.scalars(select(ComprobanteEmitido).order_by(ComprobanteEmitido.id)).all()


def _sunat_falla(monkeypatch, codigo, mensaje):
    def falla(self, nombre, datos):
        raise RechazoSunat(codigo=codigo, mensaje=mensaje)

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", falla)


# --- una excepción de SUNAT no es un rechazo -------------------------------


def test_una_excepcion_de_sunat_deja_el_comprobante_pendiente(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_falla(monkeypatch, "0109", "El sistema no puede responder su solicitud")

    r = cliente_api.post(ENVIAR, json=solicitud_boleta(referencia_externa="V-1"))

    assert r.status_code == 502
    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.PENDIENTE.value
    assert fila.codigo_sunat == "0109", "queda anotado por qué no llegó"
    assert fila.referencia_externa == "V-1", "un reintento de la caja devuelve este mismo"


def test_la_caja_que_reintenta_tras_una_excepcion_recibe_el_mismo(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_falla(monkeypatch, "0130", "El sistema no puede responder su solicitud")

    cliente_api.post(ENVIAR, json=solicitud_boleta(referencia_externa="V-2"))
    segunda = cliente_api.post(ENVIAR, json=solicitud_boleta(referencia_externa="V-2"))

    assert segunda.json()["repetida"] is True
    assert len(_filas(sesion)) == 1


def test_un_rechazo_de_verdad_sigue_siendo_rechazo(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_falla(monkeypatch, "2335", "El dato ingresado no cumple con el formato")

    r = cliente_api.post(ENVIAR, json=solicitud_boleta(referencia_externa="V-3"))

    assert r.status_code == 422
    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.RECHAZADO.value
    assert fila.referencia_externa is None


# --- un rechazo en la constancia libera la venta ---------------------------


def test_una_venta_rechazada_en_la_constancia_se_puede_volver_a_cobrar(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """El rechazo de sendBill llega casi siempre como CDR, no como Fault."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("2335", "El dato no cumple con el formato"))
    primera = cliente_api.post(ENVIAR, json=solicitud_boleta(referencia_externa="V-4"))
    assert primera.status_code == 422

    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    segunda = cliente_api.post(ENVIAR, json=solicitud_boleta(referencia_externa="V-4"))

    assert segunda.status_code == 200
    assert "repetida" not in segunda.json()
    rechazada, aceptada = _filas(sesion)
    assert rechazada.estado == EstadoComprobante.RECHAZADO.value
    assert rechazada.referencia_externa is None
    assert aceptada.referencia_externa == "V-4"


# --- el registro se escribe antes de hablar con SUNAT ----------------------


class Apagon(Exception):
    """Lo que pasa cuando el proceso muere a mitad del envío."""


def test_si_el_programa_cae_durante_el_envio_el_comprobante_queda_pendiente(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)

    def se_va_la_luz(self, nombre, datos):
        raise Apagon()

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", se_va_la_luz)

    with pytest.raises(Apagon):
        cliente_api.post(ENVIAR, json=solicitud_boleta(referencia_externa="V-5"))

    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.PENDIENTE.value
    assert fila.referencia_externa == "V-5"
    assert fila.xml_archivo and (tmp_path / fila.xml_archivo).is_file()


def test_una_respuesta_ilegible_deja_el_comprobante_pendiente(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """SUNAT contestó, pero no algo que se pueda leer: no se sabe qué pasó."""
    _certificar(negocio, sesion, tmp_path)
    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w") as paquete:
        paquete.writestr("R-doc.xml", b"<esto no es un cdr")
    monkeypatch.setattr(
        ClienteSunat,
        "enviar_comprobante",
        lambda self, nombre, datos: RespuestaSunat(f"R-{nombre}", bufer.getvalue()),
    )

    r = cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert r.status_code == 502
    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.PENDIENTE.value


def test_lo_aceptado_queda_igual_que_antes(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """El camino feliz no cambia: una fila, aceptada, con su constancia."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    r = cliente_api.post(ENVIAR, json=solicitud_boleta(referencia_externa="V-6"))

    assert r.status_code == 200
    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.ACEPTADO.value
    assert fila.referencia_externa == "V-6"
    assert fila.cdr_archivo


# --- fallos controlados del caso E -----------------------------------------


@pytest.mark.parametrize(
    ("codigo", "que_es"),
    [
        ("0102", "usuario o contraseña incorrectos"),
        ("0109", "el servicio de autenticación no está disponible"),
        ("0130", "el sistema no puede responder su solicitud"),
        ("desconocido", "un código que no se entiende"),
    ],
)
def test_lo_que_no_es_culpa_del_comprobante_lo_deja_pendiente(
    cliente_api, negocio, sesion, tmp_path, monkeypatch, codigo, que_es
):
    """Con credenciales malas el comprobante no está mal: se arreglan y se reintenta."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_falla(monkeypatch, codigo, que_es)

    r = cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert r.status_code == 502
    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.PENDIENTE.value


def test_si_no_se_puede_guardar_el_xml_no_se_envia_nada(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Lo que no quedó guardado no sale: no habría cómo reenviarlo ni entregarlo."""
    from app.tributacion import emision

    _certificar(negocio, sesion, tmp_path)
    enviados = []
    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", lambda self, n, d: enviados.append(n))

    def disco_lleno(*_a, **_k):
        raise OSError("No queda espacio en el disco")

    monkeypatch.setattr(emision, "guardar_xml", disco_lleno)

    with pytest.raises(OSError):
        cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert enviados == []
    assert _filas(sesion) == []
