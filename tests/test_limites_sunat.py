"""Límites de formato que SUNAT impone y que el XSD rechaza si se exceden.

Las longitudes están tomadas de la tabla "CONTENIDO DE LA BOLETA ELECTRONICA"
de la guía oficial: an..100 para nombres y razón social, an..250 para la
descripción del ítem (an..500 según las reglas vigentes, ERROR 2027),
an..30 para el código de producto y n8 para el código de producto SUNAT.
"""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.empresa import EmpresaEmisora
from app.tributacion.domain.enums import (
    TipoAfectacionIGV,
    TipoDocumentoIdentidad,
    UnidadMedida,
)
from app.tributacion.domain.item import ComprobanteItem


def construir_emisor(**cambios) -> EmpresaEmisora:
    datos = dict(
        ruc="20123456789",
        razon_social="CHIFA CUATRO DRAGONES SAC",
        direccion="Jr. Lima 123",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    )
    datos.update(cambios)
    return EmpresaEmisora(**datos)


def construir_linea(**cambios) -> ComprobanteItem:
    datos = dict(
        codigo="P001",
        descripcion="Arroz Chaufa",
        unidad_medida=UnidadMedida.NIU,
        cantidad=Decimal("1"),
        precio_unitario=Decimal("30.00"),
        afectacion_igv=TipoAfectacionIGV.GRAVADO,
    )
    datos.update(cambios)
    return ComprobanteItem(**datos)


# --- an..100: nombres y razón social --------------------------------------


def test_razon_social_de_100_caracteres_pasa():
    assert len(construir_emisor(razon_social="A" * 100).razon_social) == 100


def test_razon_social_de_101_caracteres_falla():
    with pytest.raises(ValidationError):
        construir_emisor(razon_social="A" * 101)


def test_nombre_comercial_supera_100_falla():
    with pytest.raises(ValidationError):
        construir_emisor(nombre_comercial="A" * 101)


def test_nombre_del_cliente_supera_100_falla():
    with pytest.raises(ValidationError):
        Cliente(
            tipo_documento=TipoDocumentoIdentidad.DNI,
            numero_documento="12345678",
            nombre_razon_social="A" * 101,
        )


# --- an..250 / an..30: ítem -----------------------------------------------


def test_descripcion_de_500_caracteres_pasa():
    """Las reglas vigentes admiten an..500 (ERROR 2027); la guía de 2017 decía 250."""
    assert len(construir_linea(descripcion="A" * 500).descripcion) == 500


def test_descripcion_de_501_caracteres_falla():
    with pytest.raises(ValidationError):
        construir_linea(descripcion="A" * 501)


def test_codigo_de_producto_supera_30_falla():
    with pytest.raises(ValidationError):
        construir_linea(codigo="P" * 31)


# --- n8: código de producto SUNAT -----------------------------------------


def test_codigo_sunat_de_ocho_digitos_pasa():
    assert construir_linea(codigo_sunat="50191500").codigo_sunat == "50191500"


@pytest.mark.parametrize("valor", ["1234567", "123456789", "5019150A", ""])
def test_codigo_sunat_con_formato_invalido_falla(valor):
    with pytest.raises(ValidationError):
        construir_linea(codigo_sunat=valor)


def test_codigo_sunat_es_opcional():
    assert construir_linea().codigo_sunat is None
