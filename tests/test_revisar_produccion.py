"""Lo que `revisar_produccion` marca GRAVE tiene que serlo de verdad.

El instalador se niega si hay algo GRAVE. Unas boletas de prueba en beta,
fuera de plazo, no son una infracción: marcarlas GRAVE frenaba la
instalación por nada. En producción, sí lo son.
"""

import datetime

from app.core.config import settings
from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.sunat.cdr import EstadoComprobante
from scripts import revisar_produccion as rp
from tests.test_panel import guardar


def _hallazgo(sesion, titulo: str):
    revision = rp.Revision()
    rp.revisar_pendientes(revision, sesion)
    return next(h for h in revision.hallazgos if h[1] == titulo)


def _hace(dias: int) -> datetime.date:
    return fecha_emision_peru() - datetime.timedelta(days=dias)


def test_en_beta_las_boletas_vencidas_no_son_graves(sesion, negocio, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")
    guardar(sesion, negocio, 1, fecha=_hace(9), estado=EstadoComprobante.PENDIENTE.value)

    estado, _, detalle = _hallazgo(sesion, "Boletas fuera de plazo")

    assert estado == rp.OJO
    assert "son de prueba" in detalle and "infracción" not in detalle


def test_en_produccion_las_boletas_vencidas_son_graves(sesion, negocio, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    guardar(sesion, negocio, 1, fecha=_hace(9), estado=EstadoComprobante.PENDIENTE.value)

    estado, _, detalle = _hallazgo(sesion, "Boletas fuera de plazo")

    assert estado == rp.GRAVE
    assert "infracción" in detalle


def test_en_produccion_una_factura_sin_llegar_a_los_tres_dias_es_grave(
    sesion, negocio, monkeypatch
):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    guardar(
        sesion,
        negocio,
        1,
        tipo="01",
        serie="F001",
        estado=EstadoComprobante.PENDIENTE.value,
        fecha=_hace(4),
        codigo=None,
        descripcion=None,
    )

    estado, _, _ = _hallazgo(sesion, "Facturas fuera de plazo")

    assert estado == rp.GRAVE


def _negocios(sesion) -> dict[str, tuple[str, str]]:
    revision = rp.Revision()
    rp.revisar_negocios(revision, sesion)
    return {titulo: (estado, detalle) for estado, titulo, detalle in revision.hallazgos}


def test_un_negocio_activo_sin_certificado_es_grave(sesion, negocio):
    assert _negocios(sesion)[f"Certificado {negocio.ruc}"][0] == rp.GRAVE


def test_un_negocio_desactivado_no_cuenta_su_certificado(sesion, negocio):
    """No emite: la llave de un negocio desactivado no autentica."""
    negocio.activo = False
    sesion.commit()

    hallazgos = _negocios(sesion)

    assert f"Certificado {negocio.ruc}" not in hallazgos
    assert hallazgos[f"Negocio {negocio.ruc}"] == (rp.BIEN, "desactivado: no emite")
    assert hallazgos["Negocios"][1] == "1 dado(s) de alta, 0 activo(s)"
