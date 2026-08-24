"""Firma digital XAdES-BES: estructura, criptografía y resistencia a manipulación.

Los certificados de estas pruebas se generan al vuelo y viven en un
directorio temporal. Nunca se versiona un certificado ni una contraseña.
"""

import base64
from decimal import Decimal

import pytest

from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat import catalogos as cat
from app.tributacion.sunat.firma import (
    ALGORITMO_C14N,
    ALGORITMO_ENVELOPED,
    SHA1,
    SHA256,
    CertificadoDigital,
    ErrorDeFirma,
    firmar_xml,
    verificar_firma,
)
from app.tributacion.sunat.xml_builder import ID_FIRMA, generar_xml
from scripts.certificado_pruebas import crear_certificado_autofirmado
from tests.conftest import RUC_FICTICIO, construir_item

etree = pytest.importorskip("lxml.etree")

DS = f"{{{cat.NS_DS}}}"
PASSWORD = "clave-de-prueba"


@pytest.fixture(scope="module")
def certificado(tmp_path_factory) -> CertificadoDigital:
    ruta = tmp_path_factory.mktemp("certificados") / "pruebas.pfx"
    ruta.write_bytes(
        crear_certificado_autofirmado(
            ruc=RUC_FICTICIO, razon_social="CHIFA CUATRO DRAGONES SAC", password=PASSWORD
        )
    )
    return CertificadoDigital.desde_pfx(ruta, PASSWORD)


@pytest.fixture
def xml_sin_firmar(comprobante_factory, cliente_dni) -> str:
    comprobante = comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item()]
    )
    return generar_xml(TaxCalculator().calcular(comprobante))


@pytest.fixture
def xml_firmado(xml_sin_firmar, certificado) -> str:
    return firmar_xml(xml_sin_firmar, certificado)


def arbol(xml: str):
    return etree.fromstring(xml.encode("utf-8"))


# --- carga del certificado -------------------------------------------------


def test_certificado_se_carga_desde_pfx(certificado):
    asunto = certificado.certificado.subject.rfc4514_string()
    assert RUC_FICTICIO in asunto


def test_password_incorrecta_da_error_claro(tmp_path):
    ruta = tmp_path / "otro.pfx"
    ruta.write_bytes(crear_certificado_autofirmado(ruc=RUC_FICTICIO, password="correcta"))
    with pytest.raises(ErrorDeFirma, match="contraseña"):
        CertificadoDigital.desde_pfx(ruta, "equivocada")


def test_certificado_inexistente_da_error_claro(tmp_path):
    with pytest.raises(ErrorDeFirma, match="No se encuentra"):
        CertificadoDigital.desde_pfx(tmp_path / "no-existe.pfx", "x")


# --- estructura que exigen las reglas de SUNAT -----------------------------


def test_la_firma_va_dentro_de_extensioncontent(xml_firmado):
    """SUNAT la busca en ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent."""
    documento = arbol(xml_firmado)
    ruta = documento.getroottree().getpath(documento.find(f".//{DS}Signature"))
    assert ruta.endswith("ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature")


def test_la_firma_declara_su_id(xml_firmado):
    """ERROR 2085: ds:Signature/@Id es obligatorio."""
    assert arbol(xml_firmado).find(f".//{DS}Signature").get("Id") == ID_FIRMA


def test_el_id_coincide_con_la_referencia_de_cac_signature(xml_firmado):
    documento = arbol(xml_firmado)
    identificador = documento.find(f".//{DS}Signature").get("Id")
    uri = documento.find(
        f"{{{cat.NS_CAC}}}Signature/{{{cat.NS_CAC}}}DigitalSignatureAttachment/"
        f"{{{cat.NS_CAC}}}ExternalReference/{{{cat.NS_CBC}}}URI"
    ).text
    assert uri == f"#{identificador}"


def test_estan_todos_los_tags_obligatorios(xml_firmado):
    """ERROR 2085 a 2101: cada uno de estos tags falta = rechazo."""
    firma = arbol(xml_firmado).find(f".//{DS}Signature")
    assert firma.find(f"{DS}SignedInfo/{DS}CanonicalizationMethod").get("Algorithm")
    assert firma.find(f"{DS}SignedInfo/{DS}SignatureMethod").get("Algorithm")
    assert firma.find(f".//{DS}Transform").get("Algorithm")
    assert firma.find(f".//{DS}DigestMethod").get("Algorithm")
    assert firma.find(f".//{DS}DigestValue").text
    assert firma.find(f"{DS}SignatureValue").text
    assert firma.find(f".//{DS}X509Certificate").text


def test_la_referencia_apunta_al_documento_completo(xml_firmado):
    """ERROR 2090: el URI debe estar vacío para identificar todo el documento."""
    referencia = arbol(xml_firmado).find(f".//{DS}Reference")
    assert referencia.get("URI") == ""


def test_algoritmos_declarados(xml_firmado):
    firma = arbol(xml_firmado).find(f".//{DS}Signature")
    assert firma.find(f"{DS}SignedInfo/{DS}CanonicalizationMethod").get("Algorithm") == (
        ALGORITMO_C14N
    )
    assert firma.find(f".//{DS}Transform").get("Algorithm") == ALGORITMO_ENVELOPED
    assert firma.find(f"{DS}SignedInfo/{DS}SignatureMethod").get("Algorithm") == (SHA1.uri_firma)


def test_valores_en_base64_valido(xml_firmado):
    """ERROR 2098 y 2100: SignatureValue y X509Certificate deben ser base64."""
    firma = arbol(xml_firmado).find(f".//{DS}Signature")
    for etiqueta in ("SignatureValue", "X509Certificate"):
        texto = firma.find(f".//{DS}{etiqueta}").text
        assert "\n" not in texto
        assert base64.b64decode(texto, validate=True)


# --- criptografía ----------------------------------------------------------


def test_la_firma_verifica(xml_firmado):
    assert verificar_firma(xml_firmado) is True


def test_alterar_un_importe_invalida_la_firma(xml_firmado):
    """Es el punto de toda la firma: el comprobante no se puede tocar."""
    alterado = xml_firmado.replace(
        '<cbc:PayableAmount currencyID="PEN">118.00',
        '<cbc:PayableAmount currencyID="PEN">18.00',
    )
    assert alterado != xml_firmado, "el reemplazo de prueba no se aplicó"
    assert verificar_firma(alterado) is False


def test_alterar_la_descripcion_invalida_la_firma(xml_firmado):
    alterado = xml_firmado.replace("Lomo Saltado", "Lomo Robado")
    assert alterado != xml_firmado
    assert verificar_firma(alterado) is False


def test_firmar_con_sha256(xml_sin_firmar, certificado):
    firmado = firmar_xml(xml_sin_firmar, certificado, algoritmo=SHA256)
    firma = arbol(firmado).find(f".//{DS}Signature")
    assert firma.find(f"{DS}SignedInfo/{DS}SignatureMethod").get("Algorithm") == (SHA256.uri_firma)
    assert verificar_firma(firmado) is True


def test_dos_comprobantes_distintos_dan_firmas_distintas(
    certificado, comprobante_factory, cliente_dni
):
    firmas = []
    for precio in ("118.00", "236.00"):
        comprobante = comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario=precio)],
        )
        xml = firmar_xml(generar_xml(TaxCalculator().calcular(comprobante)), certificado)
        firmas.append(arbol(xml).find(f".//{DS}DigestValue").text)
    assert firmas[0] != firmas[1]


# --- errores de uso --------------------------------------------------------


def test_firmar_dos_veces_falla(xml_firmado, certificado):
    with pytest.raises(ErrorDeFirma, match="ya está firmado"):
        firmar_xml(xml_firmado, certificado)


def test_firmar_un_xml_sin_contenedor_falla(certificado):
    with pytest.raises(ErrorDeFirma, match="ExtensionContent"):
        firmar_xml("<Invoice/>", certificado)


def test_verificar_un_xml_sin_firma_falla(xml_sin_firmar):
    with pytest.raises(ErrorDeFirma, match="no está firmado"):
        verificar_firma(xml_sin_firmar)


# --- el documento firmado sí valida contra el XSD oficial ------------------


def test_el_comprobante_firmado_valida_contra_el_xsd(xml_firmado):
    """Sin firma el XSD rechaza el documento; con firma debe aceptarlo entero."""
    from tests.test_xsd_oficial import RUTA_XSD

    if not RUTA_XSD.exists():  # pragma: no cover
        pytest.skip("Falta el esquema oficial")
    esquema = etree.XMLSchema(etree.parse(str(RUTA_XSD)))
    documento = arbol(xml_firmado)
    if not esquema.validate(documento):
        detalle = "\n".join(f"  {e.message}" for e in esquema.error_log)
        pytest.fail(f"El comprobante firmado no valida:\n{detalle}")


def test_firmar_no_altera_los_importes(xml_sin_firmar, xml_firmado):
    """La firma agrega, nunca modifica el contenido tributario."""
    antes = arbol(xml_sin_firmar)
    despues = arbol(xml_firmado)
    ruta = f"{{{cat.NS_CAC}}}LegalMonetaryTotal/{{{cat.NS_CBC}}}PayableAmount"
    assert antes.find(ruta).text == despues.find(ruta).text == "118.00"
    assert Decimal(despues.find(ruta).text) == Decimal("118.00")
