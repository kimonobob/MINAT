"""La representación impresa: el valor resumen y el código QR.

Lo que se fija aquí es la estructura del numeral 6.4.3 de la RS 113-2018,
anexo A: diez campos, en un orden exacto, separados por pipe. Es de esas
cosas que "funcionan" mal en silencio —el QR se imprime igual de bonito con
los campos cambiados de sitio— y solo se descubre cuando alguien lo escanea
en una fiscalización.
"""

import datetime
from decimal import Decimal

import pytest

from app.tributacion.sunat.representacion import (
    ErrorDeRepresentacion,
    cadena_qr,
    qr_svg,
    resumen_de_firma,
)
from tests.test_panel import BASE, guardar

FECHA = datetime.date(2026, 8, 24)
RESUMEN = "xF9k2QhT8m1a5Zp0LcVdRwEyNbGjHsUt3IoP7Q="


def cadena_de_ejemplo(**cambios) -> str:
    datos = {
        "ruc_emisor": "20123456789",
        "tipo_comprobante": "03",
        "serie": "B001",
        "numero": 3,
        "total_igv": Decimal("10.37"),
        "importe_total": Decimal("83.00"),
        "fecha_emision": FECHA,
        "tipo_documento_cliente": "1",
        "numero_documento_cliente": "41235678",
        "valor_resumen": RESUMEN,
    }
    datos.update(cambios)
    return cadena_qr(**datos)


# --- la estructura del QR --------------------------------------------------


def test_el_qr_lleva_los_diez_campos_en_su_orden():
    campos = cadena_de_ejemplo().split("|")
    assert campos == [
        "20123456789",
        "03",
        "B001",
        "00000003",
        "10.37",
        "83.00",
        "2026-08-24",
        "1",
        "41235678",
        RESUMEN,
    ]


def test_el_correlativo_va_con_sus_ocho_digitos():
    """Igual que en el XML: el formato del QR es el del comprobante."""
    assert cadena_de_ejemplo(numero=3).split("|")[3] == "00000003"
    assert cadena_de_ejemplo(numero=12345678).split("|")[3] == "12345678"


def test_los_importes_van_con_dos_decimales():
    campos = cadena_de_ejemplo(total_igv=Decimal("0"), importe_total=Decimal("1200.5")).split("|")
    assert campos[4] == "0.00"
    assert campos[5] == "1200.50"


def test_un_campo_vacio_se_mantiene_como_campo():
    """La cantidad de campos es parte de la estructura: no se omiten."""
    campos = cadena_de_ejemplo(tipo_documento_cliente="", numero_documento_cliente="").split("|")
    assert len(campos) == 10
    assert campos[7] == ""
    assert campos[8] == ""


def test_la_fecha_va_en_el_mismo_formato_que_el_xml():
    assert cadena_de_ejemplo().split("|")[6] == "2026-08-24"


# --- el valor resumen ------------------------------------------------------


def test_el_valor_resumen_sale_del_xml_firmado(comprobante_factory, cliente_dni, tmp_path):
    """Se lee del documento, no se recalcula: el que vale es el que viajó."""
    from lxml import etree

    from app.tributacion.domain.enums import TipoComprobante
    from app.tributacion.services.tax_calculator import TaxCalculator
    from app.tributacion.sunat import catalogos as cat
    from app.tributacion.sunat.firma import CertificadoDigital, firmar_xml
    from app.tributacion.sunat.xml_builder import generar_xml
    from scripts.certificado_pruebas import crear_certificado_autofirmado
    from tests.conftest import construir_item

    ruta = tmp_path / "c.pfx"
    ruta.write_bytes(crear_certificado_autofirmado(ruc="20123456789", password="x"))
    certificado = CertificadoDigital.desde_pfx(ruta, "x")

    comprobante = comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item()]
    )
    firmado = firmar_xml(generar_xml(TaxCalculator().calcular(comprobante)), certificado)

    resumen = resumen_de_firma(firmado)
    en_el_xml = etree.fromstring(firmado.encode("utf-8")).find(f".//{{{cat.NS_DS}}}DigestValue")
    assert resumen == en_el_xml.text.strip()


def test_un_xml_sin_firmar_no_tiene_valor_resumen():
    with pytest.raises(ErrorDeRepresentacion, match="DigestValue"):
        resumen_de_firma('<?xml version="1.0"?><Invoice><a>1</a></Invoice>')


def test_algo_que_no_es_xml_se_reporta_claro():
    with pytest.raises(ErrorDeRepresentacion, match="no se puede leer"):
        resumen_de_firma("esto no es un comprobante")


# --- el dibujo -------------------------------------------------------------


def test_el_qr_sale_como_svg():
    svg = qr_svg(cadena_de_ejemplo())
    assert svg.startswith("<svg")
    assert "<path" in svg


# --- el ticket que consume la caja ----------------------------------------


def test_el_ticket_trae_todo_lo_que_va_en_el_papel(cliente_api, sesion, negocio):
    fila = guardar(sesion, negocio, 3)
    fila.hash_firma = RESUMEN
    sesion.commit()

    cuerpo = cliente_api.get(f"{BASE}/comprobantes/B001-3/ticket").json()

    assert cuerpo["emisor"]["ruc"] == negocio.ruc
    assert cuerpo["emisor"]["razon_social"] == negocio.razon_social
    assert cuerpo["denominacion"] == "BOLETA DE VENTA ELECTRONICA"
    assert cuerpo["comprobante"]["comprobante"] == "B001-00000003"
    assert cuerpo["leyenda"].startswith("SON ")
    assert cuerpo["qr"]["cadena"].split("|")[9] == RESUMEN
    assert cuerpo["qr"]["svg"].startswith("<svg")


def test_una_factura_se_titula_factura(cliente_api, sesion, negocio):
    fila = guardar(sesion, negocio, 1, tipo="01", serie="F001")
    fila.hash_firma = RESUMEN
    sesion.commit()

    cuerpo = cliente_api.get(f"{BASE}/comprobantes/F001-1/ticket").json()
    assert cuerpo["denominacion"] == "FACTURA ELECTRONICA"


def test_sin_valor_resumen_no_se_imprime_un_qr_invalido(cliente_api, sesion, negocio):
    """Antes un QR al que le falta el hash que un QR que no dice nada."""
    guardar(sesion, negocio, 4)

    cuerpo = cliente_api.get(f"{BASE}/comprobantes/B001-4/ticket").json()
    assert cuerpo["qr"]["cadena"] == ""
    assert cuerpo["qr"]["svg"] == ""


def test_el_ticket_de_un_comprobante_que_no_existe_da_404(cliente_api):
    respuesta = cliente_api.get(f"{BASE}/comprobantes/B001-999/ticket")
    assert respuesta.status_code == 404


def test_un_negocio_no_imprime_el_ticket_de_otro(cliente_api, sesion, negocio):
    from app.negocios.servicio import crear_negocio

    fila = guardar(sesion, negocio, 5)
    fila.hash_firma = RESUMEN
    sesion.commit()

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
    assert cliente_api.get(f"{BASE}/comprobantes/B001-5/ticket").status_code == 404


def test_un_lector_de_verdad_recupera_los_diez_campos():
    """El QR se dibuja bien y además se lee bien: no es lo mismo.

    Un QR con los campos en otro orden se imprime igual de nítido. Esto
    lo rasteriza y lo decodifica con un lector real, que es lo que hará
    el celular de quien fiscalice.
    """
    import io

    segno = pytest.importorskip("segno")
    zxingcpp = pytest.importorskip("zxingcpp")
    imagen = pytest.importorskip("PIL.Image")

    from app.tributacion.sunat.representacion import CODIFICACION_QR, CORRECCION_QR

    cadena = cadena_de_ejemplo()
    codigo = segno.make(cadena, error=CORRECCION_QR, encoding=CODIFICACION_QR)
    bufer = io.BytesIO()
    codigo.save(bufer, kind="png", scale=6, border=4)

    leidos = zxingcpp.read_barcodes(imagen.open(io.BytesIO(bufer.getvalue())).convert("RGB"))
    assert len(leidos) == 1
    assert leidos[0].text == cadena
    # Nivel Q, exigido por el numeral 6.4.2.a.
    assert codigo.error == "Q"
