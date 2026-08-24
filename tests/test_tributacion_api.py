from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def payload_base() -> dict:
    return {
        "tipo": "03",
        "serie": "B001",
        "numero": 1,
        "moneda": "PEN",
        "emisor": {
            "ruc": "20123456789",
            "razon_social": "Restaurant El Sabor SAC",
            "nombre_comercial": "El Sabor",
            "direccion": "Av. Los Proceres 123",
            "ubigeo": "150101",
            "departamento": "LIMA",
            "provincia": "LIMA",
            "distrito": "SAN ISIDRO",
        },
        "establecimiento": {
            "codigo": "0001",
            "nombre": "Local Principal",
            "direccion": "Av. Los Proceres 123",
            "ubigeo": "150101",
            "departamento": "LIMA",
            "provincia": "LIMA",
            "distrito": "SAN ISIDRO",
        },
        "cliente": {
            "tipo_documento": "1",
            "numero_documento": "12345678",
            "nombre_razon_social": "Cliente General",
        },
        "items": [
            {
                "codigo": "P001",
                "descripcion": "Lomo Saltado",
                "unidad_medida": "NIU",
                "cantidad": "1",
                "precio_unitario": "118.00",
                "afectacion_igv": "10",
                "tasa_igv": "18.00",
                "descuento": "0.00",
            }
        ],
    }


def test_17_endpoint_calcular_responde_200():
    response = client.post("/api/v1/tributacion/calcular", json=payload_base())
    assert response.status_code == 200
    data = response.json()
    assert data["totales"]["total_gravado"] == "100.00"
    assert data["totales"]["total_igv"] == "18.00"
    assert data["totales"]["importe_total"] == "118.00"
    assert data["items"][0]["valor_venta"] == "100.00"


def test_endpoint_serializa_decimal_como_string():
    response = client.post("/api/v1/tributacion/calcular", json=payload_base())
    data = response.json()
    assert isinstance(data["totales"]["importe_total"], str)
    assert isinstance(data["items"][0]["igv"], str)


def test_totales_enviados_son_rechazados():
    """MINAT nunca acepta totales del exterior: los recalcula siempre.

    Antes se ignoraban en silencio; ahora se rechazan, que es la garantía
    más fuerte de la misma regla.
    """
    payload = payload_base()
    payload["totales"] = {"importe_total": "9999.99", "total_igv": "1.00"}
    response = client.post("/api/v1/tributacion/calcular", json=payload)
    assert response.status_code == 422
    assert "totales" in response.text


def test_campo_mal_escrito_no_pasa_en_silencio():
    """'descuentos' en vez de 'descuento' aplicaría cero rebaja sin avisar."""
    payload = payload_base()
    payload["items"][0]["descuentos"] = "5.00"
    response = client.post("/api/v1/tributacion/calcular", json=payload)
    assert response.status_code == 422
    assert "descuentos" in response.text


def test_endpoint_serie_incorrecta_responde_422():
    payload = payload_base()
    payload["serie"] = "F001"
    response = client.post("/api/v1/tributacion/calcular", json=payload)
    assert response.status_code == 422


def test_endpoint_items_vacios_responde_422():
    payload = payload_base()
    payload["items"] = []
    response = client.post("/api/v1/tributacion/calcular", json=payload)
    assert response.status_code == 422


def test_endpoint_rechaza_precio_como_float_json():
    """Un JSON number arrastra el error binario del punto flotante."""
    payload = payload_base()
    payload["items"][0]["precio_unitario"] = 0.30000000000000004
    response = client.post("/api/v1/tributacion/calcular", json=payload)
    assert response.status_code == 422
    assert "punto flotante" in response.text


def test_endpoint_acepta_entero_json():
    payload = payload_base()
    payload["items"][0]["cantidad"] = 2
    payload["items"][0]["precio_unitario"] = "118.00"
    response = client.post("/api/v1/tributacion/calcular", json=payload)
    assert response.status_code == 200
    assert response.json()["totales"]["importe_total"] == "236.00"


def test_endpoint_rechaza_descuento_que_anula_el_item():
    payload = payload_base()
    payload["items"][0]["precio_unitario"] = "50.00"
    payload["items"][0]["descuento"] = "50.00"
    response = client.post("/api/v1/tributacion/calcular", json=payload)
    assert response.status_code == 422
    assert "gratuita" in response.text


def test_endpoint_xml_devuelve_ubl_firmable():
    response = client.post("/api/v1/tributacion/xml", json=payload_base())
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    assert "20123456789-03-B001-00000001.xml" in response.headers["content-disposition"]
    cuerpo = response.text
    assert cuerpo.startswith('<?xml version="1.0" encoding="UTF-8" standalone="no"?>')
    assert "<cbc:UBLVersionID>2.1</cbc:UBLVersionID>" in cuerpo
    assert "<cbc:ID>B001-00000001</cbc:ID>" in cuerpo


def test_endpoint_xml_rechaza_comprobante_invalido():
    payload = payload_base()
    payload["serie"] = "F001"
    assert client.post("/api/v1/tributacion/xml", json=payload).status_code == 422


def test_endpoint_xml_firmado_sin_certificado_avisa_claro(monkeypatch):
    """Sin certificado configurado no se inventa nada: se explica qué hacer."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "CERTIFICATE_PATH", "")
    response = client.post("/api/v1/tributacion/xml/firmado", json=payload_base())
    assert response.status_code == 503
    assert "scripts.certificado_pruebas" in response.text


def test_endpoint_xml_firmado_devuelve_comprobante_firmado(tmp_path, monkeypatch):
    from app.core.config import settings
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    ruta = tmp_path / "pruebas.pfx"
    ruta.write_bytes(crear_certificado_autofirmado(ruc="20123456789", password="clave"))
    monkeypatch.setattr(settings, "CERTIFICATE_PATH", str(ruta))
    monkeypatch.setattr(settings, "CERTIFICATE_PASSWORD", "clave")

    response = client.post("/api/v1/tributacion/xml/firmado", json=payload_base())
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    assert "20123456789-03-B001-00000001.xml" in response.headers["content-disposition"]

    from app.tributacion.sunat.firma import verificar_firma

    assert "<ds:Signature" in response.text
    assert verificar_firma(response.text) is True
