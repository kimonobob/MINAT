"""Notas de crédito: la única forma de deshacer algo que SUNAT ya aceptó.

Un comprobante electrónico aceptado no se borra ni se edita. Si el mozo
marcó el plato equivocado o el cliente devolvió la comida, lo que
corresponde es emitir otro documento que apunte al primero y diga qué le
pasó.

Lo que más se prueba acá no es que la nota salga, sino lo que **no** deja
hacer: anular dos veces la misma boleta, anular algo que SUNAT rechazó,
anular un comprobante de otro negocio o cambiarle el cliente por el camino.
Cada una de esas es una devolución informada a SUNAT que nunca ocurrió.
"""

import pathlib
from decimal import Decimal

from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.servicio import ultimo_correlativo
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.sunat.cliente_soap import ClienteSunat, ErrorDeEnvio
from tests.conftest import solicitud_boleta
from tests.test_panel import _certificar, _sunat_responde

BASE = "/api/v1/tributacion"


def _acepta(monkeypatch, texto="ha sido aceptada"):
    from tests.test_cdr import construir_cdr

    _sunat_responde(monkeypatch, construir_cdr("0", texto))


def _emitir_boleta(cliente_api, monkeypatch, **cambios):
    _acepta(monkeypatch)
    respuesta = cliente_api.post(f"{BASE}/enviar", json=solicitud_boleta(**cambios))
    assert respuesta.status_code == 200
    return respuesta.json()["comprobante"]


def anular(cliente_api, folio, **cambios):
    serie, numero = folio.split("-")
    cuerpo = {
        "serie": serie,
        "motivo": "ANULACION DE LA OPERACION - el mozo marco el plato equivocado",
        "afectado": {"tipo": "03", "serie": serie, "numero": int(numero)},
    }
    cuerpo.update(cambios)
    return cliente_api.post(f"{BASE}/nota-credito", json=cuerpo)


# --- el caso de todos los días ---------------------------------------------


def test_anular_una_boleta_emite_su_nota_de_credito(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)

    respuesta = anular(cliente_api, folio)
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["aceptado"] is True

    nota = sesion.query(ComprobanteEmitido).filter_by(tipo="07").one()
    assert nota.serie == "B001"
    assert nota.afecta_a == f"03-{folio}"
    # La nota anula exactamente lo que se cobró.
    original = sesion.query(ComprobanteEmitido).filter_by(tipo="03").one()
    assert nota.importe_total == original.importe_total


def test_la_nota_lleva_su_propia_numeracion(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """El correlativo de las notas es independiente del de las ventas."""
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)
    ventas_antes = ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")

    anular(cliente_api, folio)

    assert ultimo_correlativo(sesion, negocio, TipoComprobante.NOTA_CREDITO, "B001") == 1
    assert ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") == ventas_antes


def test_la_nota_copia_las_lineas_del_original(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """Se anula lo que se emitió, no lo que la caja crea recordar."""
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)
    anular(cliente_api, folio)

    original = sesion.query(ComprobanteEmitido).filter_by(tipo="03").one()
    nota = sesion.query(ComprobanteEmitido).filter_by(tipo="07").one()
    assert [i["descripcion"] for i in nota.items] == [i["descripcion"] for i in original.items]
    assert Decimal(nota.items[0]["importe"]) == Decimal(original.items[0]["importe"])


def test_la_nota_va_a_nombre_del_mismo_cliente(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """Una nota a nombre de otro no corrige nada."""
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)
    anular(cliente_api, folio)

    original = sesion.query(ComprobanteEmitido).filter_by(tipo="03").one()
    nota = sesion.query(ComprobanteEmitido).filter_by(tipo="07").one()
    assert nota.cliente_numero_documento == original.cliente_numero_documento
    assert nota.cliente_nombre == original.cliente_nombre


# --- lo que no deja hacer --------------------------------------------------


def test_no_se_puede_anular_dos_veces_la_misma_boleta(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """El agujero real: la cajera aprieta anular dos veces."""
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)

    assert anular(cliente_api, folio).status_code == 200
    segunda = anular(cliente_api, folio)

    assert segunda.status_code == 409
    assert "ya fue anulado" in segunda.json()["detail"]
    assert sesion.query(ComprobanteEmitido).filter_by(tipo="07").count() == 1


def test_no_se_puede_anular_lo_que_no_existe(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    _certificar(negocio, sesion, tmp_path)
    respuesta = anular(cliente_api, "B001-00009999")
    assert respuesta.status_code == 404


def test_no_se_puede_anular_algo_que_sunat_rechazo(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Un rechazado nunca existió: no hay nada que anular."""
    from app.tributacion.sunat.cliente_soap import RechazoSunat

    _certificar(negocio, sesion, tmp_path)

    def rechaza(self, nombre, datos):
        raise RechazoSunat("2335", "El dato ingresado no cumple con el formato")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", rechaza)
    cliente_api.post(f"{BASE}/enviar", json=solicitud_boleta())

    respuesta = anular(cliente_api, "B001-00000001")
    assert respuesta.status_code == 422
    assert "rechazado" in respuesta.json()["detail"]


def test_no_se_puede_anular_algo_que_todavia_no_llego_a_sunat(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Pendiente significa que SUNAT no lo recibió. Primero se reintenta."""
    _certificar(negocio, sesion, tmp_path)

    def caida(self, nombre, datos):
        raise ErrorDeEnvio("SUNAT no responde")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", caida)
    assert cliente_api.post(f"{BASE}/enviar", json=solicitud_boleta()).status_code == 502

    respuesta = anular(cliente_api, "B001-00000001")
    assert respuesta.status_code == 409
    assert "pendiente" in respuesta.json()["detail"]


def test_no_se_puede_anular_la_boleta_de_otro_negocio(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """El aislamiento entre inquilinos también vale para anular."""
    from app.negocios.servicio import crear_negocio

    _certificar(negocio, sesion, tmp_path)
    _emitir_boleta(cliente_api, monkeypatch)

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="POLLERIA EL BRASERO EIRL",
        direccion="Av. Huancane 455",
        ubigeo="211101",
        departamento="PUNO",
        provincia="SAN ROMAN",
        distrito="JULIACA",
    )
    cliente_api.headers.update({"Authorization": f"Bearer {otro.llave}"})

    respuesta = anular(cliente_api, "B001-00000001")
    assert respuesta.status_code == 404


def test_la_serie_de_la_nota_sigue_al_documento_que_corrige(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Una nota en serie F sobre una boleta es un documento incoherente."""
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)

    respuesta = anular(cliente_api, folio, serie="F001")
    assert respuesta.status_code == 422
    assert "B###" in respuesta.json()["detail"]


def test_un_motivo_vacio_no_pasa(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """El sustento va impreso y en el XML: es lo único que explica la anulación."""
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)
    assert anular(cliente_api, folio, motivo="").status_code == 422


# --- el XML que se firma ---------------------------------------------------


def test_el_xml_de_la_nota_apunta_al_documento_correcto(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Lo que SUNAT lee para saber qué se está corrigiendo."""
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)
    anular(cliente_api, folio)

    nota = sesion.query(ComprobanteEmitido).filter_by(tipo="07").one()
    xml = pathlib.Path(nota.xml_archivo).read_text(encoding="ISO-8859-1")

    assert "<CreditNote" in xml
    assert f"<cbc:ReferenceID>{folio}</cbc:ReferenceID>" in xml
    assert "<cbc:ResponseCode" in xml and ">01<" in xml
    assert "<cbc:DocumentTypeCode" in xml
    assert "cac:CreditNoteLine" in xml
    assert "cbc:CreditedQuantity" in xml
    # La nota no es una factura: no lleva el tipo de la venta ni forma de pago.
    assert "InvoiceTypeCode" not in xml
    assert "PaymentTerms" not in xml


def test_reintentar_la_anulacion_no_emite_dos_notas(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """La misma protección que en las ventas, por la misma razón."""
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)

    primera = anular(cliente_api, folio, referencia_externa="anula-V123")
    segunda = anular(cliente_api, folio, referencia_externa="anula-V123")

    assert primera.status_code == 200
    assert segunda.status_code == 200
    assert segunda.json()["repetida"] is True
    assert sesion.query(ComprobanteEmitido).filter_by(tipo="07").count() == 1


# --- lo que ve el dueño ----------------------------------------------------


def test_lo_facturado_del_dia_descuenta_lo_anulado(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Anular una venta de S/118 no puede subir la venta del día en S/118.

    Es el número que mira el dueño para saber cuánto entró. Antes de que
    existieran las notas de crédito, sumar todo era correcto; con notas,
    sumarlas invierte el signo de lo que informa.
    """
    _certificar(negocio, sesion, tmp_path)
    folio = _emitir_boleta(cliente_api, monkeypatch)
    _emitir_boleta(cliente_api, monkeypatch, referencia_externa="otra-venta")

    antes = cliente_api.get("/api/v1/panel/hoy").json()
    assert Decimal(antes["facturado"]) == Decimal("236.00")

    anular(cliente_api, folio)

    despues = cliente_api.get("/api/v1/panel/hoy").json()
    assert Decimal(despues["vendido"]) == Decimal("236.00")
    assert Decimal(despues["anulado"]) == Decimal("118.00")
    assert Decimal(despues["facturado"]) == Decimal("118.00")
    assert despues["notas_credito"] == 1
