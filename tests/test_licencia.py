"""La licencia: el candado de cobro que funciona sin internet.

Lo que se prueba: que una licencia firmada se acepta y una falsa no; que el
negocio deja de emitir cuando vence (bloqueo suave) y que ver/exportar
sigue abierto; y que con `MINAT_EXIGIR_LICENCIA` apagado -la beta- nada se
bloquea, que es como corre hoy.
"""

from datetime import date, timedelta

import pytest

from app.core import licencia
from app.core.config import settings
from scripts.generar_licencia import generar
from tests.test_maestro import BASE, admin  # noqa: F401  (fixtures)


def _token(ruc, dias):
    return generar(ruc, date.today() + timedelta(days=dias))


# --- verificación del código -----------------------------------------------


def test_una_licencia_firmada_se_acepta(admin, sesion, negocio):  # noqa: F811
    r = admin.put(
        f"{BASE}/negocios/{negocio.ruc}/licencia", json={"token": _token(negocio.ruc, 30)}
    )

    assert r.status_code == 200
    assert r.json()["licencia"]["estado"] == "al_dia"


def test_un_codigo_inventado_no_se_acepta(admin, sesion, negocio):  # noqa: F811
    r = admin.put(
        f"{BASE}/negocios/{negocio.ruc}/licencia", json={"token": "MINATLIC1.falso.falso"}
    )
    assert r.status_code == 400


def test_una_licencia_de_otro_ruc_no_se_acepta(admin, sesion, negocio):  # noqa: F811
    r = admin.put(
        f"{BASE}/negocios/{negocio.ruc}/licencia", json={"token": _token("20999999999", 30)}
    )
    assert r.status_code == 400


# --- estados ---------------------------------------------------------------


def _alerta_de_licencia(sesion, negocio, hoy):
    from app.negocios.consultas import alertas_de

    return next((a for a in alertas_de(sesion, negocio, hoy) if a.tipo == "licencia"), None)


@pytest.mark.parametrize(
    ("dias", "severidad", "titulo"),
    [
        (5, "alta", "La licencia vence en 5 día(s)"),
        (-2, "critica", "La licencia venció el"),
        (-9, "critica", "La licencia venció el"),
    ],
)
def test_la_licencia_avisa_antes_de_dejar_de_emitir(
    sesion, negocio, monkeypatch, dias, severidad, titulo
):
    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", True)
    hoy = date(2026, 10, 28)
    negocio.licencia_hasta = hoy + timedelta(days=dias)
    sesion.commit()

    alerta = _alerta_de_licencia(sesion, negocio, hoy)

    assert alerta.severidad.value == severidad
    assert alerta.titulo.startswith(titulo)
    assert alerta.dias_restantes == dias


def test_en_la_gracia_dice_hasta_cuando_emite(sesion, negocio, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", True)
    hoy = date(2026, 10, 28)
    negocio.licencia_hasta = hoy - timedelta(days=2)
    sesion.commit()

    alerta = _alerta_de_licencia(sesion, negocio, hoy)

    assert "emite hasta el 2026-10-31" in alerta.detalle


def test_con_tiempo_de_sobra_o_en_beta_no_hay_alerta(sesion, negocio, monkeypatch):
    hoy = date(2026, 10, 28)
    negocio.licencia_hasta = hoy + timedelta(days=30)
    sesion.commit()
    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", True)
    assert _alerta_de_licencia(sesion, negocio, hoy) is None

    negocio.licencia_hasta = None
    sesion.commit()
    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", False)
    assert _alerta_de_licencia(sesion, negocio, hoy) is None, "en beta no se exige"


def test_los_estados_de_la_licencia():
    class N:
        licencia_hasta = None

    assert licencia.estado_de(N)["estado"] == "sin_licencia"
    N.licencia_hasta = date.today() + timedelta(days=10)
    assert licencia.estado_de(N)["estado"] == "al_dia"
    N.licencia_hasta = date.today() - timedelta(days=2)
    assert licencia.estado_de(N)["estado"] == "en_gracia"
    assert licencia.puede_emitir(N) is True  # la gracia todavía deja emitir
    N.licencia_hasta = date.today() - timedelta(days=30)
    assert licencia.estado_de(N)["estado"] == "vencida"
    assert licencia.puede_emitir(N) is False


# --- el bloqueo de emisión -------------------------------------------------


def test_en_beta_no_se_bloquea_la_emision(sesion, negocio, monkeypatch):
    """Con la exigencia apagada (beta), un negocio sin licencia igual emite."""
    from app.tributacion import emision

    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", False)
    # No debe lanzar nada aunque el negocio no tenga licencia.
    emision._revisar_licencia(negocio)


def test_con_exigencia_y_sin_licencia_no_emite(sesion, negocio, monkeypatch):
    from fastapi import HTTPException

    from app.tributacion import emision

    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", True)
    negocio.licencia_hasta = None
    with pytest.raises(HTTPException) as exc:
        emision._revisar_licencia(negocio)
    assert exc.value.status_code == 402


def test_con_licencia_vigente_si_emite(sesion, negocio, monkeypatch):
    from app.tributacion import emision

    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", True)
    negocio.licencia_hasta = date.today() + timedelta(days=15)
    emision._revisar_licencia(negocio)  # no lanza: está al día


def test_vencida_con_exigencia_no_emite(sesion, negocio, monkeypatch):
    from fastapi import HTTPException

    from app.tributacion import emision

    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", True)
    negocio.licencia_hasta = date.today() - timedelta(days=60)
    with pytest.raises(HTTPException) as exc:
        emision._revisar_licencia(negocio)
    assert exc.value.status_code == 402


# --- sin decir nada, la producción exige licencia --------------------------


def test_sin_decir_nada_la_beta_no_exige_licencia(monkeypatch):
    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", None)
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")
    assert settings.exige_licencia is False


def test_sin_decir_nada_la_produccion_exige_licencia(monkeypatch):
    """Antes estaba apagada siempre: un local en producción emitía sin pagar."""
    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", None)
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    assert settings.exige_licencia is True


def test_en_produccion_se_puede_apagar_a_proposito(monkeypatch):
    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", False)
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    assert settings.exige_licencia is False


def test_en_produccion_sin_licencia_no_emite_sin_configurar_nada(sesion, negocio, monkeypatch):
    from fastapi import HTTPException

    from app.tributacion import emision

    monkeypatch.setattr(settings, "MINAT_EXIGIR_LICENCIA", None)
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    negocio.licencia_hasta = None
    with pytest.raises(HTTPException) as exc:
        emision._revisar_licencia(negocio)
    assert exc.value.status_code == 402


def test_la_linea_vacia_en_el_env_es_no_haber_dicho_nada(monkeypatch):
    """Antes de este arreglo, «MINAT_EXIGIR_LICENCIA=» tumbaba el arranque."""
    from app.core.config import Settings

    monkeypatch.setenv("MINAT_EXIGIR_LICENCIA", "")
    assert Settings().MINAT_EXIGIR_LICENCIA is None
