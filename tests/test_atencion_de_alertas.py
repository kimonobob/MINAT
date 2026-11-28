"""Asignar y posponer alertas: lo que se guarda y lo que deliberadamente no.

La bandeja del operador tenía botones que solo movían el estado de la
pantalla: se asignaba una alerta, se recargaba y volvía sin asignar. Peor
todavía, tenía un botón «Resolver» — y una alerta de MINAT no se resuelve
marcándola, porque no es una fila: es una regla sobre la base que se vuelve
a evaluar cada vez.

Lo que fija este archivo es esa distinción:

- **Asignar y posponer se guardan**, porque no cambian el hecho.
- **Resolver no existe.** Doce boletas sin informar siguen sin informarse
  aunque alguien las tache, y un panel que puede decir lo contrario sobre
  una infracción no sirve para nada.
- **Cuando el hecho se arregla, la alerta se va sola** — anotada o no.
"""

import datetime

import pytest

from app.negocios import atencion
from app.negocios.consultas import alertas_de
from app.tributacion.sunat.cdr import EstadoComprobante
from tests.test_maestro import (  # noqa: F401  (fixtures)
    LLAVE_ADMIN,
    admin,
    otro_negocio,
)
from tests.test_panel import HOY, guardar

BASE = "/api/v1/maestro"
AYER = HOY - datetime.timedelta(days=1)


def _de_resumen(sesion, negocio):
    """La de las boletas sin informar. Una boleta pendiente también enciende
    la de envío incompleto: esta es la del plazo del resumen."""
    return next(a for a in alertas_de(sesion, negocio, HOY) if a.tipo == "resumen_sin_enviar")


@pytest.fixture
def con_alerta(sesion, negocio):
    """Un negocio con boletas de ayer sin informar: la alerta más grave que hay."""
    for numero in (1, 2):
        guardar(sesion, negocio, numero, fecha=AYER, estado=EstadoComprobante.PENDIENTE.value)
    return _de_resumen(sesion, negocio)


def anotar(admin, negocio, clave, **cuerpo):  # noqa: F811
    return admin.post(
        f"{BASE}/negocios/{negocio.ruc}/alertas/atencion",
        json={"clave": clave, **cuerpo},
        headers={"X-Operador": "Renzo"},
    )


# --- lo que sí se guarda ---------------------------------------------------


def test_la_alerta_tiene_un_nombre_estable(con_alerta):
    """Sin esto no habría a qué pegar la anotación: las alertas se recalculan."""
    assert con_alerta.clave == f"resumen_sin_enviar:{AYER.isoformat()}"


def test_asignar_sobrevive_a_recargar(admin, sesion, negocio, con_alerta):  # noqa: F811
    respuesta = anotar(admin, negocio, con_alerta.clave, asignado_a="Renzo Quiñones")

    assert respuesta.status_code == 200
    # Y ahora la alerta viene con el nombre pegado, recalculada desde cero.
    de_nuevo = _de_resumen(sesion, negocio)
    assert de_nuevo.atencion["asignado_a"] == "Renzo Quiñones"
    # La cabecera X-Operador es texto que el cliente declara. Entrando con
    # la llave de emergencia se acepta, pero queda marcada como tal: un
    # registro que anota lo que el cliente dice, a secas, no es un registro.
    assert de_nuevo.atencion["actualizado_por"] == "Renzo (con llave)"


def test_desasignar_es_distinto_de_no_mandar_nada(admin, sesion, negocio, con_alerta):  # noqa: F811
    anotar(admin, negocio, con_alerta.clave, asignado_a="Renzo")
    anotar(admin, negocio, con_alerta.clave, nota="lo veo mañana")

    intacta = _de_resumen(sesion, negocio)
    assert intacta.atencion["asignado_a"] == "Renzo", "no mandar el campo no lo borra"

    anotar(admin, negocio, con_alerta.clave, asignado_a=None)
    assert _de_resumen(sesion, negocio).atencion["asignado_a"] is None


def test_posponer_la_saca_de_la_bandeja_hasta_su_fecha(admin, negocio, con_alerta):  # noqa: F811
    manana = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    anotar(
        admin, negocio, con_alerta.clave, pospuesta_hasta=manana, nota="ya llamé, lo ven el lunes"
    )

    bandeja = admin.get(f"{BASE}/alertas?dia={HOY.isoformat()}").json()
    claves = [a["clave"] for a in bandeja["alertas"]]
    assert con_alerta.clave not in claves
    # Pero se cuenta: una bandeja vacía porque no hay nada y una vacía
    # porque se pospuso todo son dos situaciones muy distintas.
    assert bandeja["pospuestas"] == 1


def test_la_pospuesta_se_puede_ver_a_proposito(admin, negocio, con_alerta):  # noqa: F811
    manana = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    anotar(admin, negocio, con_alerta.clave, pospuesta_hasta=manana, nota="lo ven el lunes")

    con_todo = admin.get(f"{BASE}/alertas?dia={HOY.isoformat()}&incluir_pospuestas=true").json()
    assert any(a["clave"] == con_alerta.clave for a in con_todo["alertas"])


def test_reactivar_la_devuelve_a_la_bandeja(admin, negocio, con_alerta):  # noqa: F811
    manana = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    anotar(admin, negocio, con_alerta.clave, pospuesta_hasta=manana, nota="lo ven el lunes")
    anotar(admin, negocio, con_alerta.clave, pospuesta_hasta=None)

    bandeja = admin.get(f"{BASE}/alertas?dia={HOY.isoformat()}").json()
    assert any(a["clave"] == con_alerta.clave for a in bandeja["alertas"])


# --- lo que no deja pasar --------------------------------------------------


def test_posponer_sin_decir_por_que_no_pasa(admin, negocio, con_alerta):  # noqa: F811
    """Dentro de un mes nadie recuerda si se atendió o se perdió."""
    manana = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    respuesta = anotar(admin, negocio, con_alerta.clave, pospuesta_hasta=manana)

    assert respuesta.status_code == 422
    assert "por qué" in respuesta.json()["detail"]


def test_posponer_hacia_el_pasado_no_pasa(admin, negocio, con_alerta):  # noqa: F811
    ayer = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    respuesta = anotar(admin, negocio, con_alerta.clave, pospuesta_hasta=ayer, nota="x")

    assert respuesta.status_code == 422


def test_no_hay_manera_de_dar_por_resuelta_una_alerta_viva(admin, negocio, con_alerta):  # noqa: F811
    """La regla sigue siendo cierta: las boletas siguen sin informarse.

    Es la propiedad que sostiene toda la bandeja. Si existiera un «resuelta»
    que sobreviviera al hecho, el panel podría afirmar que no hay nada
    pendiente mientras el plazo de una infracción corre.
    """
    respuesta = anotar(admin, negocio, con_alerta.clave, resuelta=True)
    assert respuesta.status_code == 422, "no existe tal campo"

    manana = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    anotar(admin, negocio, con_alerta.clave, pospuesta_hasta=manana, nota="pospuesta")
    con_todo = admin.get(f"{BASE}/alertas?dia={HOY.isoformat()}&incluir_pospuestas=true").json()
    (fila,) = [a for a in con_todo["alertas"] if a["clave"] == con_alerta.clave]
    assert fila["severidad"] == con_alerta.severidad.value, "posponerla no la vuelve menos grave"
    assert "sin informar" in fila["titulo"]


def test_la_alerta_desaparece_cuando_el_hecho_se_arregla(admin, sesion, negocio, con_alerta):  # noqa: F811
    """Anotada o no: lo que la apaga es informar las boletas, no el panel."""
    from app.negocios.comprobantes import ComprobanteEmitido

    anotar(admin, negocio, con_alerta.clave, asignado_a="Renzo")

    # Se informan: es lo único que apaga esta alerta.
    for fila in sesion.query(ComprobanteEmitido).filter_by(fecha_emision=AYER):
        fila.resumen_ticket = "1234567890123"
    sesion.commit()

    vivas = [a.clave for a in alertas_de(sesion, negocio, HOY)]
    assert con_alerta.clave not in vivas


def test_lo_anotado_no_cruza_negocios(admin, sesion, negocio, otro_negocio, con_alerta):  # noqa: F811
    anotar(admin, negocio, con_alerta.clave, asignado_a="Renzo")

    guardar(sesion, otro_negocio, 1, fecha=AYER, estado=EstadoComprobante.PENDIENTE.value)
    ajena = _de_resumen(sesion, otro_negocio)
    assert ajena.clave == con_alerta.clave, "misma clave, distinto negocio"
    assert ajena.atencion is None


def test_una_llave_de_negocio_no_puede_anotar(cliente_api, negocio, con_alerta):
    respuesta = cliente_api.post(
        f"{BASE}/negocios/{negocio.ruc}/alertas/atencion",
        json={"clave": con_alerta.clave, "asignado_a": "quien sea"},
    )
    assert respuesta.status_code == 401


def test_olvidar_borra_la_anotacion_y_deja_la_alerta(admin, sesion, negocio, con_alerta):  # noqa: F811
    anotar(admin, negocio, con_alerta.clave, asignado_a="Renzo")

    borrado = admin.delete(f"{BASE}/negocios/{negocio.ruc}/alertas/atencion/{con_alerta.clave}")

    assert borrado.json()["borrado"] is True
    viva = _de_resumen(sesion, negocio)
    assert viva.clave == con_alerta.clave
    assert viva.atencion is None


def test_las_anotaciones_huerfanas_se_sueltan(sesion, negocio, con_alerta):
    """Para que el mismo problema no reaparezca dentro de tres meses ya asignado."""
    atencion.anotar(
        sesion,
        negocio,
        con_alerta.clave,
        atencion.Anotacion(asignado_a="Renzo", campos=frozenset({"asignado_a"})),
    )

    sueltas = atencion.limpiar_huerfanas(sesion, negocio, vigentes={"otra_cosa:"})

    assert sueltas == 1
    assert atencion.por_clave(sesion, negocio) == {}


def test_el_dueno_ve_su_alerta_pero_no_las_notas_de_minat(
    admin,  # noqa: F811
    cliente_api,
    negocio,
    con_alerta,
):
    """La alerta es del contribuyente; la nota de quien la atiende es de la casa."""
    anotar(admin, negocio, con_alerta.clave, asignado_a="Renzo", nota="el dueño no contesta")

    suyas = cliente_api.get("/api/v1/panel/alertas").json()["alertas"]

    (fila,) = [a for a in suyas if a["clave"] == con_alerta.clave]
    assert "sin informar" in fila["titulo"], "la alerta sí la ve: es su obligación"
    assert fila["atencion"] is None


def test_con_sesion_firma_la_persona_y_no_la_cabecera(
    cliente_sin_llave, sesion, negocio, con_alerta
):
    """La identidad de verdad le gana al nombre declarado.

    Quien entra con su cuenta puede mandar el X-Operador que quiera: el
    registro anota su correo. Es la diferencia entre saber quién miró los
    datos de un contribuyente y saber qué tecleó.
    """
    from app.core.usuarios import Rol, crear_usuario

    crear_usuario(
        sesion,
        correo="eddy@minat.pe",
        nombre="Eddy",
        contrasena="cuatro dragones puno",
        rol=Rol.DUENO,
    )
    cliente_sin_llave.post(
        "/api/v1/sesion",
        json={"correo": "eddy@minat.pe", "contrasena": "cuatro dragones puno"},
    )

    cliente_sin_llave.post(
        f"{BASE}/negocios/{negocio.ruc}/alertas/atencion",
        json={"clave": con_alerta.clave, "asignado_a": "Renzo"},
        headers={"X-Operador": "un nombre inventado"},
    )

    de_nuevo = _de_resumen(sesion, negocio)
    assert de_nuevo.atencion["actualizado_por"] == "eddy@minat.pe"
