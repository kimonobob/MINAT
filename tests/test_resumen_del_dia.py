"""Cerrar el día: informar las boletas sin que nadie las liste a mano.

MINAT manda cada boleta sola; las que no llegaron (pendientes) van en el
resumen diario, con plazo, y esa es la obligación más fácil de olvidar
de todo el sistema: emitir se ve
—sale un papel—, informar no se ve. Si nadie manda el resumen, no pasa nada
visible hasta que pasa.

Este endpoint existe para que la caja no tenga que reconstruir nada:
reconstruir la lista de boletas desde el punto de venta es la forma más
sencilla de informarle a SUNAT un importe distinto al que se emitió.
"""

import datetime

from app.negocios.comprobantes import ComprobanteEmitido
from app.tributacion.sunat.cdr import EstadoComprobante
from app.tributacion.sunat.cliente_soap import ClienteSunat, ErrorDeEnvio
from tests.test_panel import HOY, _certificar
from tests.test_panel import guardar as _guardar

BASE = "/api/v1/tributacion"
TICKET = "1787545133341"


def guardar(*args, **kwargs):
    """Una boleta que no llegó a SUNAT: la única que el resumen informa."""
    kwargs.setdefault("estado", EstadoComprobante.PENDIENTE.value)
    kwargs.setdefault("codigo", None)
    kwargs.setdefault("descripcion", None)
    return _guardar(*args, **kwargs)


def _sunat_recibe(monkeypatch, ticket=TICKET):
    monkeypatch.setattr(ClienteSunat, "enviar_resumen", lambda self, nombre, datos: ticket)


def cerrar(cliente_api, dia=HOY):
    return cliente_api.post(f"{BASE}/resumen/dia?dia={dia.isoformat()}")


# --- el caso normal --------------------------------------------------------


def test_cerrar_el_dia_informa_las_boletas_emitidas(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)
    guardar(sesion, negocio, numero=1)
    guardar(sesion, negocio, numero=2)

    respuesta = cerrar(cliente_api)

    assert respuesta.status_code == 200
    assert respuesta.json()["informadas"] == 2
    assert respuesta.json()["ticket"] == TICKET


def test_las_boletas_informadas_quedan_marcadas(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Sin la marca, el siguiente cierre las volvería a informar."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)
    guardar(sesion, negocio, numero=1)

    cerrar(cliente_api)

    fila = sesion.query(ComprobanteEmitido).filter_by(numero=1).one()
    assert fila.resumen_ticket == TICKET


def test_cerrar_dos_veces_no_informa_lo_mismo_dos_veces(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """El agujero: informar la misma venta dos veces la duplica ante SUNAT."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)
    guardar(sesion, negocio, numero=1)

    primera = cerrar(cliente_api)
    segunda = cerrar(cliente_api)

    assert primera.json()["informadas"] == 1
    assert segunda.json()["informadas"] == 0
    assert "No hay boletas pendientes" in segunda.json()["detalle"]


def test_un_dia_sin_ventas_no_manda_nada(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """Un resumen vacío gastaría un correlativo para nada."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)

    respuesta = cerrar(cliente_api, HOY - datetime.timedelta(days=3))

    assert respuesta.status_code == 200
    assert respuesta.json()["informadas"] == 0
    assert "ticket" not in respuesta.json()


# --- lo que no debe entrar en el resumen -----------------------------------


def test_una_boleta_rechazada_no_se_informa(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """Nunca existió como comprobante: informarla sería inventar una venta."""
    from app.tributacion.sunat.cdr import EstadoComprobante

    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)
    guardar(sesion, negocio, numero=1)
    guardar(sesion, negocio, numero=2, estado=EstadoComprobante.RECHAZADO.value)

    assert cerrar(cliente_api).json()["informadas"] == 1


def test_las_facturas_no_van_en_el_resumen(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """La factura ya viajó sola con su propio CDR."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)
    guardar(sesion, negocio, numero=1)
    guardar(sesion, negocio, numero=1, tipo="01", serie="F001")

    assert cerrar(cliente_api).json()["informadas"] == 1


def test_no_se_informan_boletas_de_otro_dia(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)
    guardar(sesion, negocio, numero=1)
    guardar(sesion, negocio, numero=2, fecha=HOY - datetime.timedelta(days=1))

    assert cerrar(cliente_api).json()["informadas"] == 1


def test_no_se_informan_boletas_de_otro_negocio(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    from app.negocios.servicio import crear_negocio

    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)
    guardar(sesion, negocio, numero=1)

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        direccion="Jr. Deustua 610",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    ).negocio
    guardar(sesion, otro, numero=1)

    assert cerrar(cliente_api).json()["informadas"] == 1


# --- cuando falla ----------------------------------------------------------


def test_si_el_envio_no_llega_las_boletas_siguen_pendientes(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Marcarlas sin haberlas enviado apagaría la alerta más grave del panel."""
    _certificar(negocio, sesion, tmp_path)

    def caida(self, nombre, datos):
        raise ErrorDeEnvio("SUNAT no responde")

    monkeypatch.setattr(ClienteSunat, "enviar_resumen", caida)
    guardar(sesion, negocio, numero=1)

    assert cerrar(cliente_api).status_code == 502

    fila = sesion.query(ComprobanteEmitido).filter_by(numero=1).one()
    assert fila.resumen_ticket is None


def test_una_boleta_aceptada_sola_no_vuelve_a_informarse(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """RS 114-2019: el resumen o, en su lugar, la boleta sola. No las dos (AUD-03)."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe(monkeypatch)
    guardar(sesion, negocio, numero=1, estado=EstadoComprobante.ACEPTADO.value, codigo="0")
    guardar(sesion, negocio, numero=2)

    respuesta = cerrar(cliente_api)

    assert respuesta.json()["informadas"] == 1
    aceptada = sesion.query(ComprobanteEmitido).filter_by(numero=1).one()
    assert aceptada.resumen_ticket is None
