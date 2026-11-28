"""La tasa de IGV que cambia sola en una fecha (auditoría, AUD-04).

Un restaurante MYPE que califica emite con 10.5% en 2026 y con 15% desde el
1/1/2027 (orientación de SUNAT). Sin esto alguien tenía que cambiar la tasa
a medianoche, y las boletas del 1 de enero salían con la del año anterior.
"""

import datetime
from decimal import Decimal

from app.negocios.accesos import Accion, accesos_de
from app.negocios.consultas import alertas_de, ficha_de_negocio
from app.tributacion import emision
from app.tributacion.domain.solicitud import SolicitudComprobante
from tests.conftest import solicitud_boleta
from tests.test_maestro import admin  # noqa: F401  (fixture)

MAESTRO = "/api/v1/maestro"
FIN_DE_ANO = datetime.date(2026, 12, 31)
ANO_NUEVO = datetime.date(2027, 1, 1)


def _programar(admin, negocio, tasa="15.00", desde=ANO_NUEVO):  # noqa: F811
    return admin.put(
        f"{MAESTRO}/negocios/{negocio.ruc}/tasa-igv",
        json={"tasa_igv": tasa, "desde": desde.isoformat()},
    )


def _tasa_al_emitir(negocio, sesion, monkeypatch, dia) -> Decimal:
    monkeypatch.setattr(emision, "fecha_emision_peru", lambda: dia)
    solicitud = SolicitudComprobante.model_validate(solicitud_boleta())
    return emision.componer(negocio, solicitud, 1, sesion).items[0].tasa_igv


def test_la_tasa_cambia_sola_a_medianoche(admin, negocio, sesion, monkeypatch):  # noqa: F811
    admin.put(f"{MAESTRO}/negocios/{negocio.ruc}/tasa-igv", json={"tasa_igv": "10.50"})
    respuesta = _programar(admin, negocio)
    assert respuesta.status_code == 200, respuesta.text
    sesion.refresh(negocio)

    assert _tasa_al_emitir(negocio, sesion, monkeypatch, FIN_DE_ANO) == Decimal("10.50")
    assert _tasa_al_emitir(negocio, sesion, monkeypatch, ANO_NUEVO) == Decimal("15.00")


def test_programar_no_cambia_la_tasa_de_hoy(admin, negocio, sesion):  # noqa: F811
    cuerpo = _programar(admin, negocio).json()

    assert cuerpo["tasa_igv"] == "18.00"
    assert cuerpo["tasa_programada"] == "15.00"
    assert cuerpo["desde"] == "2027-01-01"
    sesion.refresh(negocio)
    assert negocio.tasa_igv == Decimal("18.00")


def test_queda_anotado_quien_lo_programo(admin, negocio, sesion):  # noqa: F811
    _programar(admin, negocio)

    fila = accesos_de(sesion, negocio)[0]
    assert fila.accion == Accion.CAMBIAR_TASA.value
    assert fila.detalle == "programada 15.00% desde 01/01/2027"


def test_la_ficha_muestra_el_cambio_que_viene(admin, negocio, sesion):  # noqa: F811
    _programar(admin, negocio)
    sesion.refresh(negocio)

    antes = ficha_de_negocio(sesion, negocio, FIN_DE_ANO)
    despues = ficha_de_negocio(sesion, negocio, ANO_NUEVO)

    assert antes["tasa_igv"] == "18.00"
    assert antes["tasa_programada"] == {"tasa_igv": "15.00", "desde": "2027-01-01"}
    assert despues["tasa_igv"] == "15.00"
    assert despues["tasa_programada"] is None


def test_avisa_una_semana_antes_y_no_antes(admin, negocio, sesion):  # noqa: F811
    _programar(admin, negocio)
    sesion.refresh(negocio)

    def aviso(dia):
        return [a for a in alertas_de(sesion, negocio, dia) if a.tipo == "cambio_de_tasa"]

    assert aviso(datetime.date(2026, 12, 20)) == []
    (alerta,) = aviso(datetime.date(2026, 12, 26))
    assert alerta.dias_restantes == 6
    assert "15.00%" in alerta.titulo
    assert aviso(datetime.date(2027, 1, 2)) == []


def test_una_fecha_de_hoy_o_pasada_cambia_ya(admin, negocio, sesion):  # noqa: F811
    hoy = emision.fecha_emision_peru()
    cuerpo = _programar(admin, negocio, tasa="10.50", desde=hoy).json()

    assert cuerpo["tasa_igv"] == "10.50"
    sesion.refresh(negocio)
    assert negocio.tasa_igv_programada is None


def test_se_puede_quitar_lo_programado(admin, negocio, sesion):  # noqa: F811
    _programar(admin, negocio)

    respuesta = admin.delete(f"{MAESTRO}/negocios/{negocio.ruc}/tasa-igv/programada")

    assert respuesta.status_code == 200
    sesion.refresh(negocio)
    assert negocio.tasa_igv_programada is None
    assert negocio.tasa_igv_desde is None
