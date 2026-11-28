"""Lecturas del panel: registro, consultas y alertas.

Aquí se prueba lo que el frontend va a consumir, y sobre todo el aislamiento
entre negocios: un inquilino no puede ver ni por accidente lo del otro.
"""

import datetime
import json
from decimal import Decimal

from app.core.config import settings
from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.consultas import (
    Severidad,
    alertas_de,
    alertas_de_todos,
    listar_comprobantes,
    resumen_del_dia,
)
from app.tributacion.sunat.cdr import EstadoComprobante

HOY = datetime.date(2026, 8, 24)
BASE = "/api/v1/panel"


def guardar(
    sesion,
    negocio,
    numero: int,
    *,
    tipo: str = "03",
    serie: str = "B001",
    estado: str = EstadoComprobante.ACEPTADO.value,
    importe: str = "118.00",
    fecha: datetime.date = HOY,
    resumen: str | None = None,
    codigo: str | None = "0",
    descripcion: str | None = "ha sido aceptada",
    observaciones: list | None = None,
) -> ComprobanteEmitido:
    fila = ComprobanteEmitido(
        negocio_id=negocio.id,
        tipo=tipo,
        serie=serie,
        numero=numero,
        fecha_emision=fecha,
        cliente_tipo_documento="1",
        cliente_numero_documento="12345678",
        cliente_nombre="JUAN PEREZ QUISPE",
        total_gravado=Decimal("100.00"),
        total_igv=Decimal("18.00"),
        importe_total=Decimal(importe),
        estado=estado,
        codigo_sunat=codigo,
        descripcion_sunat=descripcion,
        observaciones_json=json.dumps(observaciones or []),
        resumen_diario=resumen,
    )
    sesion.add(fila)
    sesion.commit()
    return fila


# --- registro --------------------------------------------------------------


def test_lo_emitido_queda_registrado(sesion, negocio):
    guardar(sesion, negocio, 1)
    filas = listar_comprobantes(sesion, negocio)
    assert len(filas) == 1
    assert filas[0].numeracion == "B001-00000001"


def test_no_se_puede_repetir_un_numero(sesion, negocio):
    """La última red bajo el correlativo: la base tampoco lo permite."""
    import pytest
    from sqlalchemy.exc import IntegrityError

    guardar(sesion, negocio, 1)
    with pytest.raises(IntegrityError):
        guardar(sesion, negocio, 1)


def test_dos_negocios_pueden_tener_el_mismo_numero(sesion, negocio):
    """El chifa y la bodega pueden tener ambos la B001-1."""
    from app.negocios.servicio import crear_negocio

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        direccion="Av. Puno 500",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    ).negocio
    guardar(sesion, negocio, 1)
    guardar(sesion, otro, 1)
    assert len(listar_comprobantes(sesion, negocio)) == 1
    assert len(listar_comprobantes(sesion, otro)) == 1


# --- aislamiento -----------------------------------------------------------


def test_un_negocio_no_ve_los_comprobantes_del_otro(cliente_api, sesion, negocio):
    from app.negocios.servicio import crear_negocio

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        direccion="Av. Puno 500",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    ).negocio
    guardar(sesion, negocio, 1)
    guardar(sesion, otro, 99, importe="500.00")

    cuerpo = cliente_api.get(f"{BASE}/comprobantes").json()
    numeros = [c["comprobante"] for c in cuerpo["comprobantes"]]
    assert numeros == ["B001-00000001"]
    assert cuerpo["negocio"]["ruc"] == negocio.ruc


def test_pedir_un_comprobante_ajeno_da_404(cliente_api, sesion, negocio):
    from app.negocios.servicio import crear_negocio

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        direccion="Av. Puno 500",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    ).negocio
    guardar(sesion, otro, 99)
    assert cliente_api.get(f"{BASE}/comprobantes/B001-99").status_code == 404


def test_el_panel_exige_llave(cliente_sin_llave):
    for ruta in ("/hoy", "/comprobantes", "/alertas"):
        assert cliente_sin_llave.get(f"{BASE}{ruta}").status_code == 401


# --- consultas -------------------------------------------------------------


def test_filtrar_por_estado(sesion, negocio):
    guardar(sesion, negocio, 1)
    guardar(sesion, negocio, 2, estado=EstadoComprobante.RECHAZADO.value)
    rechazados = listar_comprobantes(sesion, negocio, estado=EstadoComprobante.RECHAZADO.value)
    assert [c.numero for c in rechazados] == [2]


def test_filtrar_por_tipo(sesion, negocio):
    guardar(sesion, negocio, 1)
    guardar(sesion, negocio, 1, tipo="01", serie="F001")
    facturas = listar_comprobantes(sesion, negocio, tipo="01")
    assert [c.serie for c in facturas] == ["F001"]


def test_filtrar_por_fecha(sesion, negocio):
    ayer = HOY - datetime.timedelta(days=1)
    guardar(sesion, negocio, 1, fecha=ayer)
    guardar(sesion, negocio, 2, fecha=HOY)
    assert len(listar_comprobantes(sesion, negocio, desde=HOY)) == 1


def test_el_detalle_trae_lo_que_dijo_sunat(cliente_api, sesion, negocio):
    guardar(
        sesion,
        negocio,
        1,
        observaciones=[{"codigo": "4252", "descripcion": "atributo incorrecto"}],
        estado=EstadoComprobante.ACEPTADO_CON_OBSERVACIONES.value,
    )
    cuerpo = cliente_api.get(f"{BASE}/comprobantes/B001-1").json()
    assert cuerpo["comprobante"] == "B001-00000001"
    assert cuerpo["estado"] == "aceptado_con_observaciones"
    assert cuerpo["aceptado"] is True
    assert cuerpo["observaciones"][0]["codigo"] == "4252"
    assert cuerpo["totales"]["importe_total"] == "118.00"


# --- cómo va el día --------------------------------------------------------


def test_el_dia_cuenta_lo_emitido_y_lo_facturado(sesion, negocio):
    guardar(sesion, negocio, 1, importe="118.00")
    guardar(sesion, negocio, 2, importe="82.00")
    guardar(sesion, negocio, 3, importe="50.00", estado=EstadoComprobante.RECHAZADO.value)

    dia = resumen_del_dia(sesion, negocio, HOY)
    assert dia["emitidos"] == 3
    assert dia["facturado"] == "200.00", "lo rechazado no se factura"
    assert dia["requieren_accion"] == 1


def test_un_dia_sin_emisiones_no_falla(sesion, negocio):
    dia = resumen_del_dia(sesion, negocio, HOY)
    assert dia["emitidos"] == 0
    assert dia["facturado"] == "0.00"


# --- alertas ---------------------------------------------------------------


def test_boletas_sin_informar_alertan(sesion, negocio):
    """La alerta más grave: pasado el plazo es infracción del cliente."""
    hace_seis = HOY - datetime.timedelta(days=6)
    guardar(sesion, negocio, 1, fecha=hace_seis, estado=EstadoComprobante.PENDIENTE.value)
    guardar(sesion, negocio, 2, fecha=hace_seis, estado=EstadoComprobante.PENDIENTE.value)

    alertas = alertas_de(sesion, negocio, HOY)
    resumen = [a for a in alertas if a.tipo == "resumen_sin_enviar"]
    assert len(resumen) == 1
    assert resumen[0].severidad is Severidad.CRITICA
    assert "2 boleta" in resumen[0].titulo


def test_boletas_ya_informadas_no_alertan(sesion, negocio):
    guardar(
        sesion,
        negocio,
        1,
        fecha=HOY - datetime.timedelta(days=6),
        resumen="RC-20260818-1",
    )
    assert not [a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar"]


def test_el_plazo_vencido_se_dice_sin_rodeos(sesion, negocio):
    guardar(
        sesion,
        negocio,
        1,
        fecha=HOY - datetime.timedelta(days=9),
        estado=EstadoComprobante.PENDIENTE.value,
    )
    alerta = next(a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar")
    assert "venció" in alerta.detalle
    assert "infracción" in alerta.detalle


def test_en_beta_el_plazo_vencido_no_se_presenta_como_real(sesion, negocio, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")
    guardar(
        sesion,
        negocio,
        1,
        fecha=HOY - datetime.timedelta(days=9),
        estado=EstadoComprobante.PENDIENTE.value,
    )
    alerta = next(a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar")
    assert "de prueba (beta)" in alerta.detalle
    assert "Ya es una infracción" not in alerta.detalle


def test_en_produccion_el_plazo_vencido_es_infraccion(sesion, negocio, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    guardar(
        sesion,
        negocio,
        1,
        fecha=HOY - datetime.timedelta(days=9),
        estado=EstadoComprobante.PENDIENTE.value,
    )
    alerta = next(a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar")
    assert "Ya es una infracción del contribuyente." in alerta.detalle
    assert "prueba" not in alerta.detalle


def test_la_alerta_de_boletas_lleva_su_plazo(sesion, negocio):
    guardar(
        sesion,
        negocio,
        1,
        fecha=HOY - datetime.timedelta(days=5),
        estado=EstadoComprobante.PENDIENTE.value,
    )
    alerta = next(a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar")
    assert (alerta.dias_restantes, alerta.plazo_dias) == (2, 7)
    assert alerta.como_dict()["dias_restantes"] == 2


# --- la factura tiene tres días (R.S. 000003-2023/SUNAT) -------------------


def _factura_pendiente(sesion, negocio, numero, dias_atras, *, tipo="01", serie="F001"):
    return guardar(
        sesion,
        negocio,
        numero,
        tipo=tipo,
        serie=serie,
        estado=EstadoComprobante.PENDIENTE.value,
        fecha=HOY - datetime.timedelta(days=dias_atras),
        codigo=None,
        descripcion=None,
    )


def _plazos(sesion, negocio):
    return [a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "factura_por_vencer"]


def test_una_factura_pendiente_avisa_cuanto_le_queda(sesion, negocio):
    _factura_pendiente(sesion, negocio, 1, dias_atras=1)
    (alerta,) = _plazos(sesion, negocio)
    assert (alerta.dias_restantes, alerta.plazo_dias) == (2, 3)
    assert alerta.severidad is Severidad.ALTA
    assert alerta.accion == "Reintentar el envío."


def test_el_ultimo_dia_de_una_factura_es_critico(sesion, negocio):
    _factura_pendiente(sesion, negocio, 1, dias_atras=3)
    (alerta,) = _plazos(sesion, negocio)
    assert alerta.dias_restantes == 0
    assert alerta.severidad is Severidad.CRITICA
    assert "hoy" in alerta.detalle


def test_una_factura_fuera_de_plazo_ya_no_vale(sesion, negocio, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    _factura_pendiente(sesion, negocio, 1, dias_atras=4)
    (alerta,) = _plazos(sesion, negocio)
    assert alerta.dias_restantes == -1
    assert "ya no tiene calidad de factura electrónica" in alerta.detalle
    assert "contador" in alerta.accion


def test_la_nota_de_una_factura_corre_el_mismo_plazo_y_la_de_una_boleta_no(sesion, negocio):
    _factura_pendiente(sesion, negocio, 1, dias_atras=2, tipo="07", serie="F001")
    _factura_pendiente(sesion, negocio, 2, dias_atras=2, tipo="07", serie="B001")
    _factura_pendiente(sesion, negocio, 3, dias_atras=2, tipo="03", serie="B001")
    (alerta,) = _plazos(sesion, negocio)
    assert alerta.titulo.startswith("1 factura(s) o nota(s)")


def test_una_factura_aceptada_no_corre_plazo(sesion, negocio):
    guardar(sesion, negocio, 1, tipo="01", serie="F001", fecha=HOY - datetime.timedelta(days=5))
    assert not _plazos(sesion, negocio)


def test_una_factura_rechazada_avisa_que_el_numero_se_quemo(sesion, negocio):
    guardar(
        sesion,
        negocio,
        247,
        tipo="01",
        serie="F001",
        estado=EstadoComprobante.RECHAZADO.value,
        codigo="2022",
        descripcion="RegistrationName - El dato ingresado no cumple con el estandar",
    )
    alerta = next(a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "comprobante_rechazado")
    assert "NUEVO" in alerta.accion
    assert "ya no se puede reutilizar" in alerta.accion
    assert "2022" in alerta.detalle


def test_una_boleta_rechazada_se_puede_reenviar_igual(sesion, negocio):
    guardar(sesion, negocio, 5, estado=EstadoComprobante.RECHAZADO.value)
    alerta = next(a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "comprobante_rechazado")
    assert "mismo número" in alerta.accion


def test_un_envio_incompleto_es_critico(sesion, negocio):
    """Se le dio el comprobante al cliente pero SUNAT no lo tiene."""
    guardar(sesion, negocio, 1, estado=EstadoComprobante.PENDIENTE.value)
    alerta = next(a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "envio_incompleto")
    assert alerta.severidad is Severidad.CRITICA


def test_un_negocio_que_siempre_factura_y_hoy_no_alerta(sesion, negocio):
    for dias in range(1, 5):
        guardar(sesion, negocio, dias, fecha=HOY - datetime.timedelta(days=dias), resumen="RC-1")
    alerta = [a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "sin_actividad"]
    assert len(alerta) == 1
    assert alerta[0].severidad is Severidad.MEDIA


def test_un_negocio_recien_dado_de_alta_no_alerta_por_inactividad(sesion, negocio):
    """Sin historial no se puede decir que dejó de emitir."""
    assert not [a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "sin_actividad"]


def test_las_alertas_llegan_ordenadas_por_gravedad(sesion, negocio):
    guardar(sesion, negocio, 1, estado=EstadoComprobante.PENDIENTE.value)
    guardar(sesion, negocio, 2, estado=EstadoComprobante.RECHAZADO.value)
    severidades = [a.severidad for a in alertas_de(sesion, negocio, HOY)]
    assert severidades == sorted(
        severidades, key=lambda s: {Severidad.CRITICA: 0, Severidad.ALTA: 1, Severidad.MEDIA: 2}[s]
    )
    assert severidades[0] is Severidad.CRITICA


def test_la_bandeja_maestra_junta_todos_los_negocios(sesion, negocio):
    from app.negocios.servicio import crear_negocio

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        direccion="Av. Puno 500",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    ).negocio
    guardar(sesion, negocio, 1, estado=EstadoComprobante.RECHAZADO.value)
    guardar(sesion, otro, 1, estado=EstadoComprobante.PENDIENTE.value)

    todas = alertas_de_todos(sesion, HOY)
    rucs = {a.negocio_ruc for a in todas}
    assert rucs == {negocio.ruc, otro.ruc}
    assert todas[0].severidad is Severidad.CRITICA


def test_un_negocio_desactivado_no_aparece_en_la_bandeja(sesion, negocio):
    guardar(sesion, negocio, 1, estado=EstadoComprobante.RECHAZADO.value)
    negocio.activo = False
    sesion.commit()
    assert alertas_de_todos(sesion, HOY) == []


def test_las_alertas_dicen_que_hacer(cliente_api, sesion, negocio):
    from app.tributacion.domain.tiempo import fecha_emision_peru

    guardar(
        sesion,
        negocio,
        1,
        estado=EstadoComprobante.RECHAZADO.value,
        fecha=fecha_emision_peru(),
    )
    cuerpo = cliente_api.get(f"{BASE}/alertas").json()
    assert cuerpo["cantidad"] >= 1
    for alerta in cuerpo["alertas"]:
        assert alerta["accion"], "toda alerta debe decir qué hacer"
        assert alerta["severidad"] in {"critica", "alta", "media"}


# --- emitir deja rastro ----------------------------------------------------
#
# Estos tests existen porque la persistencia estuvo rota y la suite no lo
# notó: se emitía a SUNAT correctamente pero no quedaba nada que consultar.


def _sunat_responde(monkeypatch, cdr_xml: bytes):
    """Simula a SUNAT devolviendo un CDR, sin tocar la red.

    Como la SUNAT de verdad, la constancia habla del documento que llegó: su
    serie y número, y el XML se llama "R-" + el archivo enviado. Antes
    devolvía siempre la de B001-00000001, y desde que MINAT exige que la
    constancia sea del comprobante (MIN-04), eso ya no pasa por buena.
    """
    import io
    import zipfile

    from app.tributacion.sunat.cliente_soap import ClienteSunat, RespuestaSunat

    def responde(self, nombre, datos):
        base = nombre.removesuffix(".zip")
        # "20123456789-03-B001-00000002" -> "B001-00000002"
        documento = "-".join(base.split("-")[2:])
        bufer = io.BytesIO()
        with zipfile.ZipFile(bufer, "w") as paquete:
            paquete.writestr(f"R-{base}.xml", cdr_xml.replace(b"B001-00000001", documento.encode()))
        return RespuestaSunat(nombre_zip=f"R-{nombre}", contenido_zip=bufer.getvalue())

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", responde)


def _certificar(negocio, sesion, tmp_path):
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    ruta = tmp_path / "c.pfx"
    ruta.write_bytes(crear_certificado_autofirmado(ruc=negocio.ruc, password="x"))
    negocio.certificado_ruta = str(ruta)
    negocio.certificado_password = "x"
    sesion.commit()


def test_enviar_deja_el_comprobante_registrado(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    from tests.conftest import solicitud_boleta
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    respuesta = cliente_api.post("/api/v1/tributacion/enviar", json=solicitud_boleta())
    assert respuesta.status_code == 200

    guardados = listar_comprobantes(sesion, negocio)
    assert len(guardados) == 1, "emitir debe dejar rastro consultable"
    assert guardados[0].estado == EstadoComprobante.ACEPTADO.value
    assert guardados[0].importe_total == Decimal("118.00")
    assert guardados[0].cdr_archivo


def test_lo_registrado_aparece_en_el_panel(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    from tests.conftest import solicitud_boleta
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    cliente_api.post("/api/v1/tributacion/enviar", json=solicitud_boleta())

    dia = cliente_api.get(f"{BASE}/hoy").json()
    assert dia["emitidos"] == 1
    assert dia["facturado"] == "118.00"

    listado = cliente_api.get(f"{BASE}/comprobantes").json()
    assert listado["cantidad"] == 1
    assert listado["comprobantes"][0]["comprobante"] == "B001-00000001"


def test_un_envio_que_no_llega_queda_pendiente(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """SUNAT caída: el cliente ya tiene su boleta, MINAT no puede olvidarla."""
    from app.tributacion.sunat.cliente_soap import ClienteSunat, ErrorDeEnvio
    from tests.conftest import solicitud_boleta

    _certificar(negocio, sesion, tmp_path)

    def caida(self, nombre, datos):
        raise ErrorDeEnvio("No se pudo contactar a SUNAT")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", caida)

    respuesta = cliente_api.post("/api/v1/tributacion/enviar", json=solicitud_boleta())
    assert respuesta.status_code == 502

    guardados = listar_comprobantes(sesion, negocio)
    assert len(guardados) == 1
    assert guardados[0].estado == EstadoComprobante.PENDIENTE.value

    alertas = cliente_api.get(f"{BASE}/alertas").json()["alertas"]
    assert any(a["tipo"] == "envio_incompleto" for a in alertas)


# --- qué se vendió, no solo cuánto ----------------------------------------
#
# El registro guardaba el importe pero no las líneas ni el XML firmado. Sin
# las líneas no se puede reimprimir un comprobante; sin el XML no hay nada
# que conservar ni que reenviar.


def test_lo_emitido_guarda_sus_lineas(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    from tests.conftest import solicitud_boleta
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    cliente_api.post("/api/v1/tributacion/enviar", json=solicitud_boleta())

    detalle = cliente_api.get(f"{BASE}/comprobantes/B001-1").json()
    assert len(detalle["items"]) == 1
    linea = detalle["items"][0]
    assert linea["descripcion"] == "Lomo Saltado"
    assert linea["importe"] == "118.00"
    assert linea["valor_venta"] == "100.00"
    assert linea["igv"] == "18.00"


def test_lo_emitido_guarda_el_xml_firmado(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    import pathlib

    from tests.conftest import solicitud_boleta
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    cuerpo = cliente_api.post("/api/v1/tributacion/enviar", json=solicitud_boleta()).json()

    guardado = pathlib.Path(cuerpo["xml"]["guardado_en"])
    assert guardado.exists()
    contenido = guardado.read_bytes()
    assert b"ISO-8859-1" in contenido[:120], "debe ser el archivo tal como viaja"
    assert b"<ds:Signature" in contenido or b"Signature" in contenido
    assert cliente_api.get(f"{BASE}/comprobantes/B001-1").json()["tiene_xml"] is True


def test_un_envio_caido_igual_conserva_el_xml(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """El comprobante ya existe aunque SUNAT no lo haya recibido."""
    from app.tributacion.sunat.cliente_soap import ClienteSunat, ErrorDeEnvio
    from tests.conftest import solicitud_boleta

    _certificar(negocio, sesion, tmp_path)

    def caida(self, nombre, datos):
        raise ErrorDeEnvio("No se pudo contactar a SUNAT")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", caida)
    cliente_api.post("/api/v1/tributacion/enviar", json=solicitud_boleta())

    detalle = cliente_api.get(f"{BASE}/comprobantes/B001-1").json()
    assert detalle["estado"] == EstadoComprobante.PENDIENTE.value
    assert detalle["tiene_xml"] is True
    assert detalle["tiene_cdr"] is False


def test_la_caja_pregunta_por_sus_series_sin_simular_una_emision(cliente_api, sesion, negocio):
    """Saber el folio que sigue no debería costar un cálculo completo."""
    from app.negocios.servicio import fijar_correlativo
    from app.tributacion.domain.enums import TipoComprobante

    fijar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001", 10)

    cuerpo = cliente_api.get(f"{BASE}/series").json()
    assert cuerpo["negocio"]["ruc"] == negocio.ruc
    assert cuerpo["negocio"]["direccion"]
    assert cuerpo["series"][0]["serie"] == "B001"
    assert cuerpo["series"][0]["siguiente"] == "00000011"


def test_un_negocio_solo_ve_sus_propias_series(cliente_api, sesion, negocio):
    from app.negocios.servicio import crear_negocio, fijar_correlativo
    from app.tributacion.domain.enums import TipoComprobante

    fijar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001", 10)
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
    cliente_api.headers.update({"Authorization": f"Bearer {otro.llave}"})

    cuerpo = cliente_api.get(f"{BASE}/series").json()
    assert cuerpo["negocio"]["ruc"] == otro.negocio.ruc
    assert cuerpo["series"] == []
