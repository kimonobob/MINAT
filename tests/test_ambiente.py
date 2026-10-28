"""Una instalación no mezcla comprobantes de prueba con reales.

Los comprobantes no guardan a qué SUNAT fueron. Si una instalación que emitió
en beta pasara a producción, el resumen diario podría informarle a SUNAT
boletas de prueba como si fueran ventas. Lo que se prueba acá es que eso no
puede pasar: ni al arrancar ni al emitir.
"""

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.preparacion import bloqueo_de_ambiente
from app.tributacion import ambiente, emision
from tests.test_panel import guardar


def test_la_primera_emision_anota_el_ambiente(sesion, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")

    emision._revisar_ambiente(sesion)

    assert ambiente.anotado(sesion).ambiente == "beta"


def test_una_instalacion_de_pruebas_no_emite_en_produccion(sesion, monkeypatch):
    ambiente.anotar_si_falta(sesion, "beta")
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")

    with pytest.raises(HTTPException) as error:
        emision._revisar_ambiente(sesion)

    assert error.value.status_code == 503
    assert "instalación limpia" in error.value.detail


def test_una_instalacion_de_produccion_no_prueba_en_beta(sesion, monkeypatch):
    ambiente.anotar_si_falta(sesion, "produccion")
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")

    with pytest.raises(HTTPException) as error:
        emision._revisar_ambiente(sesion)

    assert "no se prueba en beta" in error.value.detail


def test_beta_y_simulado_son_lo_mismo(sesion, monkeypatch):
    """Los dos son pruebas sin efecto legal: pasar de uno a otro no mezcla nada."""
    ambiente.anotar_si_falta(sesion, "simulado")
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")

    emision._revisar_ambiente(sesion)


def test_una_instalacion_vieja_se_reconoce_al_arrancar(sesion, negocio, monkeypatch):
    """Con comprobantes y nada anotado: es del ambiente que tiene hoy."""
    guardar(sesion, negocio, 1)
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")

    assert bloqueo_de_ambiente(sesion.get_bind()) is None
    assert ambiente.anotado(sesion).ambiente == "beta"

    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    bloqueo = bloqueo_de_ambiente(sesion.get_bind())

    assert bloqueo.que == "Ambiente"
    assert "comprobantes de prueba" in bloqueo.detalle


def test_una_instalacion_nueva_no_anota_nada_hasta_emitir(sesion, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")

    assert bloqueo_de_ambiente(sesion.get_bind()) is None
    assert ambiente.anotado(sesion) is None, "la primera emisión decide"
