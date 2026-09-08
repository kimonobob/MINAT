"""Rotar una llave filtrada, y dejar constancia de quién mira datos ajenos.

Las dos cosas nacen de la misma decisión: alojar en un servidor los datos de
contribuyentes que no son de uno.

- **Rotar**: una llave que se filtró no se puede recuperar —de ella solo
  queda la huella—, así que lo único posible es reemplazarla. Y hacerlo
  tiene que cortar en seco: si la vieja siguiera sirviendo, rotar no
  serviría de nada.
- **Registrar**: el negocio tiene derecho a saber quién abrió lo suyo. La
  prueba que más importa acá es la que verifica que el registro **no
  guarda secretos**: es un archivo más que se copia y se manda.
"""

import pytest

from app.negocios.accesos import Acceso, Accion, accesos_de, anotar
from app.negocios.servicio import ErrorDeNegocio, autenticar, rotar_llave
from tests.test_maestro import LLAVE_ADMIN, admin  # noqa: F401  (fixture)

MAESTRO = "/api/v1/maestro"
PANEL = "/api/v1/panel"


# --- rotar la llave --------------------------------------------------------


def test_rotar_entrega_una_llave_nueva_que_funciona(sesion, negocio):
    nueva = rotar_llave(sesion, negocio)
    assert nueva.startswith("minat_")
    assert autenticar(sesion, nueva).id == negocio.id


def test_la_llave_vieja_deja_de_servir_en_el_acto(sesion, negocio_y_llave):
    """Si la anterior siguiera valiendo, rotar no serviría de nada."""
    negocio, vieja = negocio_y_llave
    rotar_llave(sesion, negocio)
    with pytest.raises(ErrorDeNegocio):
        autenticar(sesion, vieja)


def test_la_llave_nueva_tampoco_se_guarda_en_claro(sesion, negocio):
    nueva = rotar_llave(sesion, negocio)
    assert negocio.llave_huella != nueva


def test_rotar_no_toca_nada_mas_del_negocio(sesion, negocio):
    """Se cambia la llave, no la configuración tributaria."""
    tasa, ruc, cert = negocio.tasa_igv, negocio.ruc, negocio.certificado_ruta
    rotar_llave(sesion, negocio)
    assert (negocio.tasa_igv, negocio.ruc, negocio.certificado_ruta) == (tasa, ruc, cert)


def test_el_operador_rota_desde_el_panel(admin, negocio, sesion):  # noqa: F811
    respuesta = admin.post(f"{MAESTRO}/negocios/{negocio.ruc}/llave")

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["llave"].startswith("minat_")
    assert "una sola vez" in datos["aviso"]
    assert autenticar(sesion, datos["llave"]).id == negocio.id


def test_la_caja_no_puede_rotarse_la_llave_a_si_misma(cliente_api, negocio):
    """Rotar es un acto de soporte, no algo que se hace desde el mostrador."""
    assert cliente_api.post(f"{MAESTRO}/negocios/{negocio.ruc}/llave").status_code == 401


def test_rotar_deja_al_negocio_sin_emitir_hasta_que_le_carguen_la_nueva(
    admin,  # noqa: F811
    cliente_api,
    negocio,
):
    """El efecto que hay que avisar antes de apretar el botón."""
    from tests.conftest import solicitud_boleta

    assert cliente_api.get(f"{PANEL}/hoy").status_code == 200
    admin.post(f"{MAESTRO}/negocios/{negocio.ruc}/llave")

    assert cliente_api.get(f"{PANEL}/hoy").status_code == 401
    assert (
        cliente_api.post("/api/v1/tributacion/enviar", json=solicitud_boleta()).status_code == 401
    )


# --- el registro de accesos ------------------------------------------------


def test_abrir_la_ficha_queda_anotado(admin, negocio, sesion):  # noqa: F811
    admin.get(f"{MAESTRO}/negocios/{negocio.ruc}")

    filas = accesos_de(sesion, negocio)
    assert [f.accion for f in filas] == [Accion.VER_FICHA.value]


def test_cambiar_la_tasa_queda_anotado_con_el_antes_y_el_despues(
    admin,  # noqa: F811
    negocio,
    sesion,
):
    admin.put(f"{MAESTRO}/negocios/{negocio.ruc}/tasa-igv", json={"tasa_igv": "10.50"})

    fila = accesos_de(sesion, negocio)[0]
    assert fila.accion == Accion.CAMBIAR_TASA.value
    assert fila.detalle == "18.00% -> 10.50%"


def test_rotar_la_llave_queda_anotado(admin, negocio, sesion):  # noqa: F811
    admin.post(f"{MAESTRO}/negocios/{negocio.ruc}/llave")

    assert accesos_de(sesion, negocio)[0].accion == Accion.ROTAR_LLAVE.value


def test_el_registro_nunca_guarda_la_llave(admin, negocio, sesion):  # noqa: F811
    """La prueba que importa: un registro que guarda secretos los multiplica."""
    respuesta = admin.post(f"{MAESTRO}/negocios/{negocio.ruc}/llave")
    llave = respuesta.json()["llave"]

    crudo = " ".join(
        str(v)
        for fila in sesion.query(Acceso).all()
        for v in (fila.detalle, fila.accion, fila.origen)
    )
    assert llave not in crudo
    assert "minat_" not in crudo


def test_el_negocio_ve_quien_entro_a_lo_suyo(admin, cliente_api, negocio):  # noqa: F811
    """La contrapartida de que sus datos vivan en un servidor ajeno."""
    admin.get(f"{MAESTRO}/negocios/{negocio.ruc}")
    admin.put(f"{MAESTRO}/negocios/{negocio.ruc}/tasa-igv", json={"tasa_igv": "10.50"})

    datos = cliente_api.get(f"{PANEL}/accesos").json()

    assert datos["cantidad"] == 2
    titulos = [a["titulo"] for a in datos["accesos"]]
    assert "Cambió la tasa de IGV" in titulos
    assert "Abrió la ficha del negocio" in titulos


def test_un_negocio_no_ve_los_accesos_de_otro(cliente_api, sesion, negocio):
    """El aislamiento entre inquilinos también vale para el registro."""
    from app.negocios.servicio import crear_negocio

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        direccion="Jr. Deustua 610",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    ).negocio
    anotar(sesion, otro, Accion.VER_FICHA)

    assert cliente_api.get(f"{PANEL}/accesos").json()["cantidad"] == 0


def test_consultar_el_registro_no_se_registra(admin, cliente_api, negocio):  # noqa: F811
    """Si se anotara, el registro se llenaría de sí mismo."""
    admin.get(f"{MAESTRO}/negocios/{negocio.ruc}")
    cliente_api.get(f"{PANEL}/accesos")
    admin.get(f"{MAESTRO}/negocios/{negocio.ruc}/accesos")

    assert cliente_api.get(f"{PANEL}/accesos").json()["cantidad"] == 1


def test_los_accesos_salen_del_mas_reciente_al_mas_antiguo(admin, negocio, sesion):  # noqa: F811
    admin.get(f"{MAESTRO}/negocios/{negocio.ruc}")
    admin.post(f"{MAESTRO}/negocios/{negocio.ruc}/llave")

    filas = admin.get(f"{MAESTRO}/negocios/{negocio.ruc}/accesos").json()["accesos"]
    assert filas[0]["accion"] == Accion.ROTAR_LLAVE.value


def test_el_registro_se_lee_en_castellano(sesion, negocio):
    """Lo lee el dueño de un chifa, no un programador."""
    anotar(sesion, negocio, Accion.ROTAR_LLAVE)
    assert accesos_de(sesion, negocio)[0].como_dict()["titulo"] == (
        "Generó una llave de acceso nueva"
    )
