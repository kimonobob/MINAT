"""La tasa de IGV: de quién es, quién la cambia y hasta dónde llega.

La tasa no la decide MINAT: la decide el régimen del contribuyente. El
sistema tiene que poder emitir a la tasa general y a una especial sin tocar
código, y —lo que más importa acá— sin que quien está en la caja pueda
moverla.

Lo que se prueba es la cadena entera: la configuración del negocio llega al
cálculo, al XML que firma y al ticket que se entrega.
"""

from decimal import Decimal

import pytest

from app.negocios.servicio import (
    TasaInvalida,
    crear_negocio,
    fijar_tasa_igv,
    normalizar_tasa_igv,
)
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.sunat.xml_builder import generar_xml
from tests.conftest import solicitud_boleta
from tests.test_maestro import LLAVE_ADMIN, admin  # noqa: F401  (fixture)

BASE = "/api/v1/tributacion"
PANEL = "/api/v1/panel"
MAESTRO = "/api/v1/maestro"


# --- la tasa como dato del negocio -----------------------------------------


def test_un_negocio_nace_con_la_tasa_general(sesion):
    """18% mientras nadie diga otra cosa: es la tasa del país."""
    creado = crear_negocio(
        sesion,
        ruc="20999999992",
        razon_social="BODEGA DE PRUEBA EIRL",
        direccion="Jr. Lima 2",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    )
    assert creado.negocio.tasa_igv == Decimal("18.00")


def test_la_tasa_se_guarda_normalizada_a_dos_decimales(sesion):
    """'8' y '8.00' son la misma tasa; en el XML tienen que verse igual."""
    creado = crear_negocio(
        sesion,
        ruc="20999999991",
        razon_social="CHIFA DE PRUEBA SAC",
        direccion="Jr. Lima 1",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
        tasa_igv="8",
    )
    assert creado.negocio.tasa_igv == Decimal("8.00")


@pytest.mark.parametrize("invalida", ["0", "-1", "101", "ocho", ""])
def test_una_tasa_imposible_no_entra(invalida):
    """El cero incluido: una venta sin IGV se dice con la afectación, no con la tasa."""
    with pytest.raises(TasaInvalida):
        normalizar_tasa_igv(invalida)


# --- de la configuración al cálculo ----------------------------------------


def test_la_tasa_del_negocio_rige_lo_que_no_la_trae(cliente_api, negocio, sesion):
    """El caso de todos los días: la caja no manda tasa y no tiene por qué saberla."""
    fijar_tasa_igv(sesion, negocio, "8")

    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta())
    assert respuesta.status_code == 200
    calculado = respuesta.json()

    # 118.00 cobrados a tasa 8%: base 109.26 e IGV 8.74. A la tasa general
    # el mismo cobro daría 100.00 y 18.00.
    assert calculado["items"][0]["tasa_igv"] == "8.00"
    assert Decimal(calculado["totales"]["total_valor_venta"]) == Decimal("109.26")
    assert Decimal(calculado["totales"]["total_igv"]) == Decimal("8.74")
    assert Decimal(calculado["totales"]["importe_total"]) == Decimal("118.00")


def test_la_linea_puede_traer_su_propia_tasa_y_manda(cliente_api, negocio, sesion):
    """Una carta puede tener platos a tasa especial y otra cosa a la general."""
    fijar_tasa_igv(sesion, negocio, "8")

    cuerpo = solicitud_boleta()
    cuerpo["items"][0]["tasa_igv"] = "18.00"
    calculado = cliente_api.post(f"{BASE}/calcular", json=cuerpo).json()

    assert calculado["items"][0]["tasa_igv"] == "18.00"
    assert Decimal(calculado["totales"]["total_igv"]) == Decimal("18.00")


def test_dos_tasas_en_el_mismo_comprobante_no_se_emiten(cliente_api, negocio, sesion):
    """Un comprobante, una tasa. Lo dice SUNAT con el código 3462.

    Esta prueba nació de un rechazo real en beta: MINAT dejaba pasar el
    comprobante con dos tasas, gastaba el correlativo y se enteraba recién
    con la respuesta de SUNAT. Ahora se niega antes de emitir.

    Si el negocio vende a dos tasas, van en dos comprobantes.
    """
    fijar_tasa_igv(sesion, negocio, "8")

    cuerpo = solicitud_boleta()
    cuerpo["items"].append(
        {
            "codigo": "BE01",
            "descripcion": "Inca Kola 500 ml",
            "unidad_medida": "NIU",
            "cantidad": "1",
            "precio_unitario": "11.80",
            "afectacion_igv": "10",
            "tasa_igv": "18.00",
        }
    )
    respuesta = cliente_api.post(f"{BASE}/calcular", json=cuerpo)

    assert respuesta.status_code == 422
    detalle = respuesta.json()["detail"]
    assert "3462" in detalle
    assert "8.00%" in detalle and "18.00%" in detalle


def test_el_correlativo_no_se_gasta_con_tasas_mezcladas(cliente_api, negocio, sesion, tmp_path):
    """Lo que costaba el rechazo: un número quemado en cada intento."""
    from app.negocios.servicio import ultimo_correlativo
    from app.tributacion.domain.enums import TipoComprobante as TC
    from tests.test_panel import _certificar

    _certificar(negocio, sesion, tmp_path)
    antes = ultimo_correlativo(sesion, negocio, TC.BOLETA, "B001")

    cuerpo = solicitud_boleta()
    cuerpo["items"].append(
        {
            "codigo": "BE01",
            "descripcion": "Inca Kola 500 ml",
            "unidad_medida": "NIU",
            "cantidad": "1",
            "precio_unitario": "11.80",
            "afectacion_igv": "10",
            "tasa_igv": "9.00",
        }
    )
    assert cliente_api.post(f"{BASE}/enviar", json=cuerpo).status_code == 422
    assert ultimo_correlativo(sesion, negocio, TC.BOLETA, "B001") == antes


def test_una_linea_exonerada_no_paga_igv_aunque_haya_tasa(cliente_api, negocio, sesion):
    """La afectación manda sobre la tasa: exonerado es exonerado."""
    fijar_tasa_igv(sesion, negocio, "8")

    cuerpo = solicitud_boleta()
    cuerpo["items"][0]["afectacion_igv"] = "20"
    calculado = cliente_api.post(f"{BASE}/calcular", json=cuerpo).json()

    assert Decimal(calculado["totales"]["total_igv"]) == Decimal("0.00")
    assert Decimal(calculado["totales"]["total_exonerado"]) == Decimal("118.00")


# --- de la configuración al XML que se firma -------------------------------


def test_el_xml_declara_la_tasa_con_la_que_se_calculo(cliente_api, negocio, sesion):
    """Lo que SUNAT lee. Si el Percent no coincide con el IGV, rechaza."""
    fijar_tasa_igv(sesion, negocio, "8")

    cuerpo = solicitud_boleta()
    respuesta = cliente_api.post(f"{BASE}/calcular", json=cuerpo)
    assert respuesta.status_code == 200

    # El mismo camino que la emisión: se compone contra el negocio y se firma.
    # (Vive en el servicio, no en la ruta: una regla de negocio no debería
    # obligar a importar un manejador HTTP para probarla.)
    from app.tributacion.domain.solicitud import SolicitudComprobante
    from app.tributacion.emision import componer
    from app.tributacion.services.tax_calculator import TaxCalculator

    solicitud = SolicitudComprobante.model_validate(cuerpo)
    calculado = TaxCalculator().calcular(componer(negocio, solicitud, 1))
    xml = generar_xml(calculado)

    assert "<cbc:Percent>8.00</cbc:Percent>" in xml
    assert "<cbc:Percent>18.00</cbc:Percent>" not in xml
    assert calculado.comprobante.tipo is TipoComprobante.BOLETA


# --- quién puede cambiarla -------------------------------------------------


def test_la_caja_no_puede_cambiar_la_tasa_del_negocio(cliente_api):
    """El agujero que esto tapa: bajarse el IGV desde el punto de venta."""
    respuesta = cliente_api.put(f"{MAESTRO}/negocios/20123456789/tasa-igv", json={"tasa_igv": "8"})
    assert respuesta.status_code == 401


def test_el_operador_cambia_la_tasa_y_la_caja_la_ve(admin, cliente_api, negocio):  # noqa: F811
    """El flujo real: el contador avisa, el operador cambia, la caja emite con la nueva."""
    antes = cliente_api.get(f"{PANEL}/series").json()["negocio"]["tasa_igv"]
    assert antes == "18.00"

    respuesta = admin.put(f"{MAESTRO}/negocios/{negocio.ruc}/tasa-igv", json={"tasa_igv": "8"})
    assert respuesta.status_code == 200
    assert respuesta.json()["tasa_anterior"] == "18.00"
    assert respuesta.json()["tasa_igv"] == "8.00"

    assert cliente_api.get(f"{PANEL}/series").json()["negocio"]["tasa_igv"] == "8.00"
    calculado = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta()).json()
    assert calculado["items"][0]["tasa_igv"] == "8.00"


def test_el_operador_no_puede_fijar_una_tasa_imposible(admin, negocio):  # noqa: F811
    respuesta = admin.put(f"{MAESTRO}/negocios/{negocio.ruc}/tasa-igv", json={"tasa_igv": "0"})
    assert respuesta.status_code == 422


def test_cambiar_la_tasa_no_reescribe_lo_ya_emitido(admin, negocio, sesion):  # noqa: F811
    """Un comprobante aceptado tiene que seguir cuadrando con su propio XML."""
    from tests.test_panel import guardar

    guardar(sesion, negocio, numero=1)  # queda con IGV de 18.00
    admin.put(f"{MAESTRO}/negocios/{negocio.ruc}/tasa-igv", json={"tasa_igv": "8"})

    ficha = admin.get(f"{MAESTRO}/negocios/{negocio.ruc}").json()
    assert ficha["ficha"]["tasa_igv"] == "8.00"
    assert Decimal(ficha["comprobantes"][0]["totales"]["igv"]) == Decimal("18.00")
