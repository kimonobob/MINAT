"""La API, ya con identidad de negocio.

El cambio de fondo respecto a antes: la petición ya no trae el emisor ni el
número. Los pone MINAT a partir de quién está autenticado.
"""

from tests.conftest import RUC_FICTICIO, solicitud_boleta

BASE = "/api/v1/tributacion"


def test_health_sigue_abierto(cliente_sin_llave):
    """El chequeo de salud no debe exigir llave."""
    assert cliente_sin_llave.get("/api/v1/health").status_code == 200


# --- puerta de entrada -----------------------------------------------------


def test_sin_llave_no_se_emite_nada(cliente_sin_llave):
    respuesta = cliente_sin_llave.post(f"{BASE}/calcular", json=solicitud_boleta())
    assert respuesta.status_code == 401
    assert "llave de acceso" in respuesta.text


def test_una_llave_inventada_no_entra(cliente_sin_llave):
    respuesta = cliente_sin_llave.post(
        f"{BASE}/calcular",
        json=solicitud_boleta(),
        headers={"Authorization": "Bearer minat_inventada"},
    )
    assert respuesta.status_code == 401


def test_una_cabecera_mal_formada_no_entra(cliente_sin_llave):
    respuesta = cliente_sin_llave.post(
        f"{BASE}/calcular",
        json=solicitud_boleta(),
        headers={"Authorization": "minat_sin_bearer"},
    )
    assert respuesta.status_code == 401


def test_un_negocio_desactivado_no_puede_emitir(cliente_api, negocio, sesion):
    negocio.activo = False
    sesion.commit()
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta())
    assert respuesta.status_code == 401
    assert "desactivado" in respuesta.text


# --- el emisor ya no lo elige quien llama ----------------------------------


def test_el_emisor_sale_del_negocio_autenticado(cliente_api):
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta())
    assert respuesta.status_code == 200
    emisor = respuesta.json()["comprobante"]["emisor"]
    assert emisor["ruc"] == RUC_FICTICIO
    assert emisor["razon_social"] == "Restaurant El Sabor SAC"


def test_no_se_puede_mandar_un_emisor_en_la_peticion(cliente_api):
    """Antes se podía emitir a nombre de cualquier RUC. Ya no."""
    respuesta = cliente_api.post(
        f"{BASE}/calcular",
        json=solicitud_boleta(emisor={"ruc": "20987654321", "razon_social": "OTRA SAC"}),
    )
    assert respuesta.status_code == 422
    assert "emisor" in respuesta.text


def test_no_se_puede_elegir_el_numero(cliente_api):
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta(numero=500))
    assert respuesta.status_code == 422
    assert "numero" in respuesta.text


# --- numeración ------------------------------------------------------------


def test_calcular_muestra_el_siguiente_numero_sin_consumirlo(cliente_api):
    """Recalcular un pedido no debe dejar huecos en la numeración."""
    for _ in range(3):
        respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta())
        assert respuesta.json()["comprobante"]["numero"] == 1


def test_el_nombre_del_archivo_lleva_el_ruc_del_negocio(cliente_api):
    respuesta = cliente_api.post(f"{BASE}/xml", json=solicitud_boleta())
    assert respuesta.status_code == 200
    disposicion = respuesta.headers["content-disposition"]
    assert f"{RUC_FICTICIO}-03-B001-00000001.xml" in disposicion


# --- validaciones que ya existían ------------------------------------------


def test_float_en_el_precio_se_rechaza(cliente_api):
    cuerpo = solicitud_boleta()
    cuerpo["items"][0]["precio_unitario"] = 0.30000000000000004
    respuesta = cliente_api.post(f"{BASE}/calcular", json=cuerpo)
    assert respuesta.status_code == 422
    assert "punto flotante" in respuesta.text


def test_un_campo_mal_escrito_no_pasa_en_silencio(cliente_api):
    cuerpo = solicitud_boleta()
    cuerpo["items"][0]["descuentos"] = "5.00"
    respuesta = cliente_api.post(f"{BASE}/calcular", json=cuerpo)
    assert respuesta.status_code == 422
    assert "descuentos" in respuesta.text


def test_los_totales_enviados_se_rechazan(cliente_api):
    respuesta = cliente_api.post(
        f"{BASE}/calcular", json=solicitud_boleta(totales={"importe_total": "1.00"})
    )
    assert respuesta.status_code == 422


def test_una_serie_que_no_corresponde_al_tipo_se_rechaza(cliente_api):
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta(serie="F001"))
    assert respuesta.status_code == 422


def test_sin_items_se_rechaza(cliente_api):
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta(items=[]))
    assert respuesta.status_code == 422


def test_un_descuento_que_anula_el_item_se_rechaza(cliente_api):
    cuerpo = solicitud_boleta()
    cuerpo["items"][0]["precio_unitario"] = "50.00"
    cuerpo["items"][0]["descuento"] = "50.00"
    respuesta = cliente_api.post(f"{BASE}/calcular", json=cuerpo)
    assert respuesta.status_code == 422
    assert "gratuita" in respuesta.text


# --- cálculo ---------------------------------------------------------------


def test_los_decimales_viajan_como_texto(cliente_api):
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta())
    totales = respuesta.json()["totales"]
    assert totales["importe_total"] == "118.00"
    assert isinstance(totales["importe_total"], str)


def test_el_xml_sale_bien_formado(cliente_api):
    respuesta = cliente_api.post(f"{BASE}/xml", json=solicitud_boleta())
    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith("application/xml")
    assert "<cbc:UBLVersionID>2.1</cbc:UBLVersionID>" in respuesta.text
    assert "<cbc:ID>B001-00000001</cbc:ID>" in respuesta.text


# --- firma -----------------------------------------------------------------


def test_sin_certificado_se_explica_que_hacer(cliente_api, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "CERTIFICATE_PATH", "")
    respuesta = cliente_api.post(f"{BASE}/xml/firmado", json=solicitud_boleta())
    assert respuesta.status_code == 503
    assert "scripts.certificado_pruebas" in respuesta.text


def test_cada_negocio_firma_con_su_propio_certificado(cliente_api, negocio, sesion, tmp_path):
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    ruta = tmp_path / "delnegocio.pfx"
    ruta.write_bytes(crear_certificado_autofirmado(ruc=RUC_FICTICIO, password="clave"))
    negocio.certificado_ruta = str(ruta)
    negocio.certificado_password = "clave"
    sesion.commit()

    respuesta = cliente_api.post(f"{BASE}/xml/firmado", json=solicitud_boleta())
    assert respuesta.status_code == 200
    assert "<ds:Signature" in respuesta.text

    from app.tributacion.sunat.firma import verificar_firma

    assert verificar_firma(respuesta.text) is True
