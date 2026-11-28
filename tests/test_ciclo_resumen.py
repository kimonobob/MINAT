"""El ciclo completo del resumen diario: enviar, esperar el ticket, cerrar.

El resumen es lo único asíncrono del sistema, y por eso lo único donde
"enviado" y "aceptado" no son lo mismo. Estas pruebas fijan esa diferencia,
porque confundirlas apagaría la alerta más grave del panel —boletas sin
informar— con un resumen que SUNAT nunca aceptó.
"""

import datetime
import io
import zipfile

from sqlalchemy import select

from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.consultas import alertas_de
from app.tributacion.sunat.cdr import EstadoComprobante
from app.tributacion.sunat.cliente_soap import (
    ClienteSunat,
    EstadoTicket,
    RespuestaTicket,
)
from tests.test_panel import BASE, HOY, guardar

AYER = HOY - datetime.timedelta(days=1)
TICKET = "1787545133341"


def cdr_de_resumen(codigo: str, referencia: str, descripcion: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ar:ApplicationResponse
  xmlns:ar="urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
  <cbc:ID>{TICKET}</cbc:ID>
  <cbc:ResponseDate>2026-08-24</cbc:ResponseDate>
  <cbc:ResponseTime>21:05:10</cbc:ResponseTime>
  <cac:ReceiverParty><cac:PartyIdentification><cbc:ID>20123456789</cbc:ID>
    </cac:PartyIdentification></cac:ReceiverParty>
  <cac:DocumentResponse><cac:Response>
      <cbc:ReferenceID>{referencia}</cbc:ReferenceID>
      <cbc:ResponseCode>{codigo}</cbc:ResponseCode>
      <cbc:Description>{descripcion}</cbc:Description>
  </cac:Response></cac:DocumentResponse>
</ar:ApplicationResponse>""".encode()


def _zip(cdr: bytes) -> bytes:
    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w") as paquete:
        paquete.writestr(f"R-{TICKET}.xml", cdr)
    return bufer.getvalue()


def _sunat_recibe_el_resumen(monkeypatch, ticket: str = TICKET) -> None:
    monkeypatch.setattr(ClienteSunat, "enviar_resumen", lambda self, nombre, datos: ticket)


def _sunat_responde_el_ticket(monkeypatch, codigo: str, referencia: str) -> None:
    contenido = _zip(cdr_de_resumen(codigo, referencia, f"El Resumen {referencia}"))
    estado = EstadoTicket.PROCESADO if codigo == "0" else EstadoTicket.CON_ERRORES
    monkeypatch.setattr(
        ClienteSunat,
        "consultar_ticket",
        lambda self, ticket: RespuestaTicket(estado=estado, contenido_zip=contenido),
    )


def cuerpo_resumen(negocio, numeros: list[int], fecha: datetime.date = AYER) -> dict:
    return {
        # El emisor va porque el modelo lo exige, pero la ruta lo reemplaza
        # por el del negocio autenticado: nadie resume boletas ajenas.
        "emisor": {
            "ruc": negocio.ruc,
            "razon_social": negocio.razon_social,
            "direccion": negocio.direccion,
            "ubigeo": negocio.ubigeo,
            "departamento": negocio.departamento,
            "provincia": negocio.provincia,
            "distrito": negocio.distrito,
        },
        "fecha_emision": fecha.isoformat(),
        "fecha_generacion": HOY.isoformat(),
        "correlativo": 1,
        "lineas": [
            {
                "tipo": "03",
                "serie": "B001",
                "numero": numero,
                "cliente_tipo_documento": "1",
                "cliente_numero_documento": "12345678",
                "importe_total": "118.00",
                "total_gravado": "100.00",
                "total_igv": "18.00",
            }
            for numero in numeros
        ],
    }


def _certificar(negocio, sesion, tmp_path):
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    ruta = tmp_path / "c.pfx"
    ruta.write_bytes(crear_certificado_autofirmado(ruc=negocio.ruc, password="x"))
    negocio.certificado_ruta = str(ruta)
    negocio.certificado_password = "x"
    sesion.commit()


# --- enviar ----------------------------------------------------------------


def test_enviar_el_resumen_anota_el_ticket_en_las_boletas(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    guardar(sesion, negocio, 2, fecha=AYER)

    respuesta = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1, 2])
    )
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["boletas_marcadas"] == 2

    detalle = cliente_api.get(f"{BASE}/comprobantes/B001-1").json()
    assert detalle["resumen_ticket"] == TICKET
    assert detalle["resumen_diario"] is None, "enviado no es lo mismo que aceptado"


def test_enviado_el_resumen_la_alerta_deja_de_pedir_accion(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER, estado=EstadoComprobante.PENDIENTE.value)
    assert [a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar"]

    cliente_api.post("/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1]))

    sesion.expire_all()
    assert not [a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar"]


def test_solo_se_marcan_las_boletas_que_viajaron(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    guardar(sesion, negocio, 2, fecha=AYER)

    cliente_api.post("/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1]))

    assert cliente_api.get(f"{BASE}/comprobantes/B001-1").json()["resumen_ticket"] == TICKET
    assert cliente_api.get(f"{BASE}/comprobantes/B001-2").json()["resumen_ticket"] is None


def test_no_se_marcan_boletas_de_otro_dia(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """El resumen informa un día concreto; el mismo número de otro día no cuenta."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    guardar(sesion, negocio, 9, fecha=HOY)

    cliente_api.post("/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1, 9]))

    assert cliente_api.get(f"{BASE}/comprobantes/B001-9").json()["resumen_ticket"] is None


# --- cerrar el ciclo -------------------------------------------------------


def test_ticket_aceptado_deja_las_boletas_informadas(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    identificador = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1])
    ).json()["resumen"]

    _sunat_responde_el_ticket(monkeypatch, "0", identificador)
    cuerpo = cliente_api.get(f"/api/v1/tributacion/ticket/{TICKET}").json()

    assert cuerpo["aceptado"] is True
    assert cuerpo["boletas_afectadas"] == 1
    assert cliente_api.get(f"{BASE}/comprobantes/B001-1").json()["resumen_diario"] == identificador


def test_ticket_rechazado_devuelve_las_boletas_a_la_bandeja(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Lo que esto impide: dar por informadas boletas que SUNAT no aceptó."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER, estado=EstadoComprobante.PENDIENTE.value)
    identificador = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1])
    ).json()["resumen"]

    _sunat_responde_el_ticket(monkeypatch, "2033", identificador)
    cuerpo = cliente_api.get(f"/api/v1/tributacion/ticket/{TICKET}").json()

    assert cuerpo["aceptado"] is False
    detalle = cliente_api.get(f"{BASE}/comprobantes/B001-1").json()
    assert detalle["resumen_diario"] is None
    assert detalle["resumen_ticket"] is None, "un resumen rechazado no informa nada"

    sesion.expire_all()
    alertas = [a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar"]
    assert alertas, "la alerta debe volver a encenderse"


def test_un_ticket_en_proceso_no_cambia_nada(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    cliente_api.post("/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1]))

    monkeypatch.setattr(
        ClienteSunat,
        "consultar_ticket",
        lambda self, ticket: RespuestaTicket(estado=EstadoTicket.EN_PROCESO, contenido_zip=None),
    )
    cuerpo = cliente_api.get(f"/api/v1/tributacion/ticket/{TICKET}").json()

    assert cuerpo["listo"] is False
    assert cliente_api.get(f"{BASE}/comprobantes/B001-1").json()["resumen_ticket"] == TICKET


def test_un_negocio_no_cierra_el_ticket_de_otro(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """El ticket se resuelve siempre acotado al negocio autenticado."""
    from app.negocios.servicio import crear_negocio

    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    identificador = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1])
    ).json()["resumen"]

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        direccion="Av. Puno 500",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    )
    _sunat_responde_el_ticket(monkeypatch, "0", identificador)
    cliente_api.headers.update({"Authorization": f"Bearer {otro.llave}"})
    r = cliente_api.get(f"/api/v1/tributacion/ticket/{TICKET}")

    assert r.status_code == 404, "el ticket de otro negocio ni se consulta"
    sesion.expire_all()
    (boleta,) = sesion.scalars(select(ComprobanteEmitido)).all()
    assert boleta.resumen_diario is None, "no puede cerrar boletas ajenas"


def test_una_constancia_de_otro_resumen_no_cierra_nada(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    cliente_api.post("/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1]))

    _sunat_responde_el_ticket(monkeypatch, "0", "RC-20260101-9")
    r = cliente_api.get(f"/api/v1/tributacion/ticket/{TICKET}")

    assert r.status_code == 502
    assert "RC-20260101-9" in r.json()["detail"]
    detalle = cliente_api.get(f"{BASE}/comprobantes/B001-1").json()
    assert detalle["resumen_diario"] is None
    assert detalle["resumen_ticket"] == TICKET, "sigue esperando su constancia"


def test_una_constancia_de_otro_ruc_no_cierra_nada(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    identificador = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1])
    ).json()["resumen"]

    contenido = _zip(
        cdr_de_resumen("0", identificador, "aceptado").replace(b"20123456789", b"20987654321")
    )
    monkeypatch.setattr(
        ClienteSunat,
        "consultar_ticket",
        lambda self, ticket: RespuestaTicket(
            estado=EstadoTicket.PROCESADO, contenido_zip=contenido
        ),
    )
    r = cliente_api.get(f"/api/v1/tributacion/ticket/{TICKET}")

    assert r.status_code == 502
    assert "20987654321" in r.json()["detail"]
    assert cliente_api.get(f"{BASE}/comprobantes/B001-1").json()["resumen_diario"] is None


# --- el correlativo lo pone MINAT ------------------------------------------
#
# Apareció probando contra beta: dos resúmenes distintos del mismo día
# salieron llamándose igual, porque el correlativo venía en la petición.


def test_dos_resumenes_del_mismo_dia_no_se_llaman_igual(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    guardar(sesion, negocio, 2, fecha=AYER)

    primero = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1])
    ).json()
    segundo = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [2])
    ).json()

    assert primero["resumen"] == f"RC-{HOY:%Y%m%d}-1"
    assert segundo["resumen"] == f"RC-{HOY:%Y%m%d}-2"


def test_el_correlativo_de_la_peticion_se_ignora(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Quien llama no elige el número, igual que no elige el de la boleta."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)

    cuerpo = cuerpo_resumen(negocio, [1])
    cuerpo["correlativo"] = 4321
    respuesta = cliente_api.post("/api/v1/tributacion/resumen", json=cuerpo).json()

    assert respuesta["resumen"] == f"RC-{HOY:%Y%m%d}-1"


def test_cada_negocio_lleva_su_propia_numeracion_de_resumenes(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    from app.negocios.servicio import crear_negocio

    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    cliente_api.post("/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1]))

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        direccion="Av. Puno 500",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    )
    otro.negocio.certificado_ruta = negocio.certificado_ruta
    otro.negocio.certificado_password = negocio.certificado_password
    guardar(sesion, otro.negocio, 1, fecha=AYER)
    sesion.commit()

    cliente_api.headers.update({"Authorization": f"Bearer {otro.llave}"})
    respuesta = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(otro.negocio, [1])
    ).json()

    assert respuesta["resumen"] == f"RC-{HOY:%Y%m%d}-1", "la numeración no se comparte"


def test_el_resumen_enviado_queda_registrado(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    from app.negocios.resumenes import listar_resumenes

    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    identificador = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1])
    ).json()["resumen"]

    sesion.expire_all()
    registros = listar_resumenes(sesion, negocio)
    assert len(registros) == 1
    assert registros[0].identificador == identificador
    assert registros[0].ticket == TICKET
    assert registros[0].estado == "enviado", "enviado todavía no es aceptado"

    _sunat_responde_el_ticket(monkeypatch, "0", identificador)
    cliente_api.get(f"/api/v1/tributacion/ticket/{TICKET}")

    sesion.expire_all()
    assert listar_resumenes(sesion, negocio)[0].estado == "aceptado"


def test_un_resumen_rechazado_queda_marcado_como_rechazado(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    from app.negocios.resumenes import listar_resumenes

    _certificar(negocio, sesion, tmp_path)
    _sunat_recibe_el_resumen(monkeypatch)
    guardar(sesion, negocio, 1, fecha=AYER)
    identificador = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1])
    ).json()["resumen"]

    _sunat_responde_el_ticket(monkeypatch, "2033", identificador)
    cliente_api.get(f"/api/v1/tributacion/ticket/{TICKET}")

    sesion.expire_all()
    registro = listar_resumenes(sesion, negocio)[0]
    assert registro.estado == "rechazado"
    assert registro.codigo_sunat == "2033"


def test_el_correlativo_se_gasta_aunque_sunat_rechace_el_envio(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Un hueco en la numeración es preferible a un identificador repetido."""
    from app.tributacion.sunat.cliente_soap import RechazoSunat

    _certificar(negocio, sesion, tmp_path)
    guardar(sesion, negocio, 1, fecha=AYER)
    guardar(sesion, negocio, 2, fecha=AYER)

    def rechaza(self, nombre, datos):
        raise RechazoSunat(codigo="2033", mensaje="El documento ya fue presentado")

    monkeypatch.setattr(ClienteSunat, "enviar_resumen", rechaza)
    assert (
        cliente_api.post(
            "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [1])
        ).status_code
        == 422
    )

    _sunat_recibe_el_resumen(monkeypatch)
    segundo = cliente_api.post(
        "/api/v1/tributacion/resumen", json=cuerpo_resumen(negocio, [2])
    ).json()
    assert segundo["resumen"] == f"RC-{HOY:%Y%m%d}-2"
