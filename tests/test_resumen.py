"""Resumen diario de boletas: dominio, XML y envío asíncrono.

Sin red: las respuestas de SUNAT se simulan. El envío real está en
`tests/test_beta_real.py`, marcado como `beta`.
"""

import datetime
from decimal import Decimal
from xml.etree import ElementTree as ET

import httpx
import pytest
from pydantic import ValidationError

from app.tributacion.domain.enums import (
    Moneda,
    TipoAfectacionIGV,
    TipoComprobante,
    TipoDocumentoIdentidad,
)
from app.tributacion.domain.resumen import EstadoResumen, LineaResumen, ResumenDiario
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat import catalogos as cat
from app.tributacion.sunat.cliente_soap import (
    NS_SERVICIO,
    NS_SOAP,
    ClienteSunat,
    Credenciales,
    ErrorDeEnvio,
    EstadoTicket,
)
from app.tributacion.sunat.resumen_builder import (
    CUSTOMIZATION_RESUMEN,
    NS_RESUMEN,
    NS_SAC,
    UBL_VERSION_RESUMEN,
    generar_resumen_xml,
    totales_del_resumen,
)
from tests.conftest import construir_item

CBC = f"{{{cat.NS_CBC}}}"
CAC = f"{{{cat.NS_CAC}}}"
SAC = f"{{{NS_SAC}}}"

HOY = datetime.date(2026, 8, 23)


def boleta(comprobante_factory, cliente_dni, numero: int, **cambios):
    comprobante = comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item(**cambios)]
    )
    comprobante.numero = numero
    comprobante.fecha_emision = HOY
    return TaxCalculator().calcular(comprobante)


@pytest.fixture
def resumen(comprobante_factory, cliente_dni, empresa) -> ResumenDiario:
    return ResumenDiario(
        emisor=empresa,
        fecha_emision=HOY,
        fecha_generacion=HOY,
        correlativo=1,
        lineas=[
            LineaResumen.desde_comprobante(
                boleta(comprobante_factory, cliente_dni, 1, precio_unitario="118.00")
            ),
            LineaResumen.desde_comprobante(
                boleta(
                    comprobante_factory,
                    cliente_dni,
                    2,
                    precio_unitario="50.00",
                    afectacion_igv=TipoAfectacionIGV.EXONERADO,
                )
            ),
        ],
    )


# --- dominio ---------------------------------------------------------------


def test_el_identificador_sigue_el_formato_oficial(resumen):
    """[R][C]-[0-9]{8}-[0-9]{1,5}, y debe coincidir con el nombre del archivo."""
    assert resumen.identificador == "RC-20260823-1"
    assert resumen.nombre_archivo == "20123456789-RC-20260823-1.xml"


def test_la_linea_se_arma_desde_el_comprobante_calculado(comprobante_factory, cliente_dni):
    linea = LineaResumen.desde_comprobante(
        boleta(comprobante_factory, cliente_dni, 7, precio_unitario="118.00")
    )
    assert linea.numeracion == "B001-00000007"
    assert linea.importe_total == Decimal("118.00")
    assert linea.total_gravado == Decimal("100.00")
    assert linea.total_igv == Decimal("18.00")
    assert linea.estado is EstadoResumen.ADICIONAR


def test_una_boleta_en_dolares_no_entra_al_resumen(comprobante_factory, cliente_dni):
    """El resumen diario se expresa en soles (guía, sección 1.1)."""
    calculado = boleta(comprobante_factory, cliente_dni, 1)
    calculado.comprobante.moneda = Moneda.USD
    with pytest.raises(ValueError, match="soles"):
        LineaResumen.desde_comprobante(calculado)


def test_no_se_admiten_comprobantes_repetidos(empresa, comprobante_factory, cliente_dni):
    linea = LineaResumen.desde_comprobante(boleta(comprobante_factory, cliente_dni, 5))
    with pytest.raises(ValidationError, match="repetidos"):
        ResumenDiario(
            emisor=empresa, fecha_emision=HOY, fecha_generacion=HOY, lineas=[linea, linea]
        )


def test_el_resumen_no_puede_ser_anterior_a_lo_que_informa(
    empresa, comprobante_factory, cliente_dni
):
    linea = LineaResumen.desde_comprobante(boleta(comprobante_factory, cliente_dni, 1))
    with pytest.raises(ValidationError, match="antes del día"):
        ResumenDiario(
            emisor=empresa,
            fecha_emision=HOY,
            fecha_generacion=HOY - datetime.timedelta(days=1),
            lineas=[linea],
        )


def test_un_resumen_vacio_falla(empresa):
    with pytest.raises(ValidationError):
        ResumenDiario(emisor=empresa, fecha_emision=HOY, lineas=[])


def test_los_totales_del_dia_se_suman(resumen):
    totales = totales_del_resumen(resumen)
    assert totales["importe_total"] == Decimal("168.00")
    assert totales["total_gravado"] == Decimal("100.00")
    assert totales["total_exonerado"] == Decimal("50.00")
    assert totales["total_igv"] == Decimal("18.00")


# --- XML -------------------------------------------------------------------


def arbol(resumen: ResumenDiario) -> ET.Element:
    return ET.fromstring(generar_resumen_xml(resumen))


def test_la_raiz_es_summarydocuments(resumen):
    raiz = arbol(resumen)
    assert raiz.tag == f"{{{NS_RESUMEN}}}SummaryDocuments"


def test_las_versiones_son_las_del_resumen_no_las_del_invoice(resumen):
    """UBL 2.0 y CustomizationID 1.1, distintas de las del comprobante."""
    raiz = arbol(resumen)
    assert raiz.find(f"{CBC}UBLVersionID").text == UBL_VERSION_RESUMEN == "2.0"
    assert raiz.find(f"{CBC}CustomizationID").text == CUSTOMIZATION_RESUMEN == "1.1"


def test_las_dos_fechas_del_resumen(resumen):
    """ReferenceDate es el día de las boletas; IssueDate el de generación."""
    raiz = arbol(resumen)
    assert raiz.find(f"{CBC}ReferenceDate").text == "2026-08-23"
    assert raiz.find(f"{CBC}IssueDate").text == "2026-08-23"


def test_el_id_del_xml_coincide_con_el_nombre_del_archivo(resumen):
    """ERROR 2220: si no coinciden, SUNAT lo rechaza."""
    raiz = arbol(resumen)
    assert raiz.find(f"{CBC}ID").text == resumen.identificador
    assert resumen.identificador in resumen.nombre_archivo


def test_el_emisor_usa_customerassignedaccountid(resumen):
    """El resumen identifica al emisor distinto que el Invoice."""
    proveedor = arbol(resumen).find(f"{CAC}AccountingSupplierParty")
    assert proveedor.find(f"{CBC}CustomerAssignedAccountID").text == "20123456789"
    assert proveedor.find(f"{CBC}AdditionalAccountID").text == "6"
    assert (
        proveedor.find(f"{CAC}Party/{CAC}PartyLegalEntity/{CBC}RegistrationName").text
        == "Restaurant El Sabor SAC"
    )


def test_una_linea_por_boleta_numerada_en_orden(resumen):
    lineas = arbol(resumen).findall(f"{SAC}SummaryDocumentsLine")
    assert [linea.find(f"{CBC}LineID").text for linea in lineas] == ["1", "2"]
    assert [linea.find(f"{CBC}ID").text for linea in lineas] == [
        "B001-00000001",
        "B001-00000002",
    ]
    assert all(linea.find(f"{CBC}DocumentTypeCode").text == "03" for linea in lineas)


def test_el_estado_de_cada_linea(resumen):
    estado = arbol(resumen).find(f"{SAC}SummaryDocumentsLine/{CAC}Status/{CBC}ConditionCode")
    assert estado.text == EstadoResumen.ADICIONAR.value == "1"


def test_los_totales_viajan_como_billingpayment(resumen):
    """cbc:InstructionID distingue gravadas (01) de exoneradas (02)."""
    lineas = arbol(resumen).findall(f"{SAC}SummaryDocumentsLine")
    gravada = lineas[0].findall(f"{SAC}BillingPayment")
    assert len(gravada) == 1
    assert gravada[0].find(f"{CBC}InstructionID").text == "01"
    assert gravada[0].find(f"{CBC}PaidAmount").text == "100.00"

    exonerada = lineas[1].findall(f"{SAC}BillingPayment")
    assert exonerada[0].find(f"{CBC}InstructionID").text == "02"
    assert exonerada[0].find(f"{CBC}PaidAmount").text == "50.00"


def test_no_se_declaran_totales_en_cero(resumen):
    """Una boleta solo gravada no debe llevar cinco BillingPayment vacíos."""
    primera = arbol(resumen).find(f"{SAC}SummaryDocumentsLine")
    assert len(primera.findall(f"{SAC}BillingPayment")) == 1


def test_el_importe_total_de_la_linea(resumen):
    total = arbol(resumen).find(f"{SAC}SummaryDocumentsLine/{SAC}TotalAmount")
    assert total.text == "118.00"
    assert total.attrib["currencyID"] == "PEN"


def test_el_contenedor_de_firma_queda_listo(resumen):
    contenido = arbol(resumen).find(
        f"{{{cat.NS_EXT}}}UBLExtensions/{{{cat.NS_EXT}}}UBLExtension/"
        f"{{{cat.NS_EXT}}}ExtensionContent"
    )
    assert contenido is not None and len(contenido) == 0


def test_el_resumen_se_puede_firmar(resumen, tmp_path):
    """La firma es la misma que la del comprobante: mismo contenedor."""
    from app.tributacion.sunat.firma import CertificadoDigital, firmar_xml, verificar_firma
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    ruta = tmp_path / "c.pfx"
    ruta.write_bytes(crear_certificado_autofirmado(ruc="20123456789", password="x"))
    firmado = firmar_xml(generar_resumen_xml(resumen), CertificadoDigital.desde_pfx(ruta, "x"))
    assert verificar_firma(firmado) is True


# --- envío asíncrono -------------------------------------------------------


def _respuesta(cuerpo: str, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        content=(
            f'<soap:Envelope xmlns:soap="{NS_SOAP}"><soap:Body>{cuerpo}</soap:Body></soap:Envelope>'
        ).encode(),
    )


def test_send_summary_devuelve_el_ticket(monkeypatch):
    capturado = {}

    def falso_post(url, content, headers, timeout):
        capturado["sobre"] = content.decode("utf-8")
        capturado["accion"] = headers["SOAPAction"]
        return _respuesta(
            f'<ns2:sendSummaryResponse xmlns:ns2="{NS_SERVICIO}">'
            "<ticket>1787541882648</ticket></ns2:sendSummaryResponse>"
        )

    monkeypatch.setattr(httpx, "post", falso_post)
    ticket = ClienteSunat(Credenciales.beta("20123456789")).enviar_resumen("r.zip", b"PK\x03\x04")
    assert ticket == "1787541882648"
    assert capturado["accion"] == "urn:sendSummary"
    assert "<ser:sendSummary>" in capturado["sobre"]
    assert "<wsse:Username>20123456789MODDATOS</wsse:Username>" in capturado["sobre"]


def test_send_summary_sin_ticket_avisa(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, content, headers, timeout: _respuesta("<vacio/>"),
    )
    with pytest.raises(ErrorDeEnvio, match="no devolvió ticket"):
        ClienteSunat(Credenciales.beta("20123456789")).enviar_resumen("r.zip", b"x")


def test_get_status_en_proceso_no_trae_cdr(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, content, headers, timeout: _respuesta(
            f'<ns2:getStatusResponse xmlns:ns2="{NS_SERVICIO}"><status>'
            "<statusCode>98</statusCode></status></ns2:getStatusResponse>"
        ),
    )
    respuesta = ClienteSunat(Credenciales.beta("20123456789")).consultar_ticket("123")
    assert respuesta.estado is EstadoTicket.EN_PROCESO
    assert respuesta.listo is False
    assert respuesta.contenido_zip is None


def test_get_status_procesado_trae_el_cdr(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, content, headers, timeout: _respuesta(
            f'<ns2:getStatusResponse xmlns:ns2="{NS_SERVICIO}"><status>'
            "<content>UEsDBA==</content><statusCode>0</statusCode>"
            "</status></ns2:getStatusResponse>"
        ),
    )
    respuesta = ClienteSunat(Credenciales.beta("20123456789")).consultar_ticket("123")
    assert respuesta.estado is EstadoTicket.PROCESADO
    assert respuesta.listo is True
    assert respuesta.contenido_zip == b"PK\x03\x04"


def test_get_status_con_errores_tambien_trae_cdr(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, content, headers, timeout: _respuesta(
            f'<ns2:getStatusResponse xmlns:ns2="{NS_SERVICIO}"><status>'
            "<content>UEsDBA==</content><statusCode>99</statusCode>"
            "</status></ns2:getStatusResponse>"
        ),
    )
    respuesta = ClienteSunat(Credenciales.beta("20123456789")).consultar_ticket("123")
    assert respuesta.estado is EstadoTicket.CON_ERRORES
    assert respuesta.listo is True
    assert respuesta.contenido_zip is not None


def test_un_statuscode_desconocido_avisa(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, content, headers, timeout: _respuesta(
            f'<ns2:getStatusResponse xmlns:ns2="{NS_SERVICIO}"><status>'
            "<statusCode>77</statusCode></status></ns2:getStatusResponse>"
        ),
    )
    with pytest.raises(ErrorDeEnvio, match="statusCode desconocido"):
        ClienteSunat(Credenciales.beta("20123456789")).consultar_ticket("123")


def test_el_cliente_generico_puede_ir_en_el_resumen(empresa, comprobante_factory, cliente_dni):
    """La caja del chifa emite casi todo a cliente genérico."""
    calculado = boleta(comprobante_factory, cliente_dni, 1)
    calculado.comprobante.cliente.tipo_documento = TipoDocumentoIdentidad.NO_DOMICILIADO_SIN_RUC
    calculado.comprobante.cliente.numero_documento = "0"
    linea = LineaResumen.desde_comprobante(calculado)
    resumen = ResumenDiario(emisor=empresa, fecha_emision=HOY, fecha_generacion=HOY, lineas=[linea])
    adquirente = arbol(resumen).find(f"{SAC}SummaryDocumentsLine/{CAC}AccountingCustomerParty")
    assert adquirente.find(f"{CBC}CustomerAssignedAccountID").text == "0"
    assert adquirente.find(f"{CBC}AdditionalAccountID").text == "0"


# --- la tasa del IGV en cada línea -----------------------------------------
#
# La encontró la prueba en vivo contra SUNAT beta del 27 de octubre de 2026:
# sin cbc:Percent, SUNAT rechaza el resumen ENTERO con 2992 "Tasa del
# tributo faltante para código 1000". Las pruebas locales no lo veían porque
# ninguna regla local la pedía.


def _tasas(xml: str) -> list[str]:
    return [p.text for p in ET.fromstring(xml).iter(f"{CBC}Percent")]


def test_cada_linea_lleva_la_tasa_del_igv(resumen):
    assert _tasas(generar_resumen_xml(resumen)) == ["18.00", "18.00"]


def test_la_tasa_es_la_que_llevo_la_boleta(comprobante_factory, cliente_dni, empresa):
    """Un restaurante con la tasa reducida informa la suya, no el 18."""
    reducida = boleta(
        comprobante_factory, cliente_dni, 1, precio_unitario="110.00", tasa_igv="10.00"
    )
    resumen = ResumenDiario(
        emisor=empresa,
        fecha_emision=HOY,
        fecha_generacion=HOY,
        correlativo=1,
        lineas=[LineaResumen.desde_comprobante(reducida)],
    )

    assert _tasas(generar_resumen_xml(resumen)) == ["10.00"]


def test_la_tasa_va_antes_del_esquema(resumen):
    """Es el orden de TaxCategoryType en UBL; al revés, el XML no valida."""
    categoria = next(ET.fromstring(generar_resumen_xml(resumen)).iter(f"{CAC}TaxCategory"))

    assert [hijo.tag for hijo in categoria] == [f"{CBC}Percent", f"{CAC}TaxScheme"]


def test_el_resumen_del_dia_toma_la_tasa_de_la_boleta_guardada():
    """No la del negocio HOY: si cambió entre la venta y el resumen, vale la cobrada."""
    from types import SimpleNamespace

    from app.api.routes.tributacion import _tasa_con_que_se_emitio

    negocio = SimpleNamespace(tasa_igv=Decimal("18.00"))
    vendida_al_10 = SimpleNamespace(items=[{"tasa_igv": "10.00"}, {"tasa_igv": "10.00"}])
    sin_lineas = SimpleNamespace(items=[])

    assert _tasa_con_que_se_emitio(vendida_al_10, negocio) == Decimal("10.00")
    assert _tasa_con_que_se_emitio(sin_lineas, negocio) == Decimal("18.00")
