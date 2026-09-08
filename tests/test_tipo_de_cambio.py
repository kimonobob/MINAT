"""El tipo de cambio de una factura en dólares.

Lo que se fija acá es una regla y su consecuencia:

- Una factura en moneda extranjera **no se emite** sin el tipo de cambio del
  día. Antes se emitía, y salía diciendo cuánto se cobró pero no cuánto se
  tributó — que es exactamente el dato por el que SUNAT pregunta.
- Y no se inventa nunca. Si el servicio no responde y la caja no lo manda,
  la emisión falla con un mensaje que dice qué hacer. Una factura que no
  salió se vuelve a intentar; una factura con un tipo de cambio adivinado
  declara mal el IGV y ya solo se arregla con una nota de crédito.

Lo demás son las dos cosas que hacen que esto funcione en un local: que el
domingo no rompa nada —no hay publicación, rige la del viernes— y que un
mismo día se consulte una vez y no una por factura.
"""

import datetime
from decimal import Decimal

import httpx
import pytest

from app.core.config import settings
from app.tributacion import cambio
from app.tributacion.cambio import ErrorDeTipoCambio, TipoCambioPublicado

VIERNES = datetime.date(2026, 8, 21)
DOMINGO = datetime.date(2026, 8, 23)

URL = "https://ejemplo.test/tipo-cambio"


@pytest.fixture
def proveedor(monkeypatch):
    """Un servicio de tipo de cambio que responde lo que cada prueba diga.

    Devuelve la lista de fechas consultadas: en varias pruebas lo que
    importa no es la respuesta sino cuántas veces se preguntó.
    """
    monkeypatch.setattr(settings, "MINAT_TIPO_CAMBIO_API_URL", URL)
    monkeypatch.setattr(settings, "MINAT_TIPO_CAMBIO_API_TOKEN", "token-de-prueba")
    consultadas: list[str] = []
    respuestas: dict[str, tuple[int, dict]] = {}

    def falso_get(url, headers=None, timeout=None):
        fecha = url.split("date=")[-1]
        consultadas.append(fecha)
        codigo, cuerpo = respuestas.get(fecha, (404, {}))
        return httpx.Response(codigo, json=cuerpo, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", falso_get)
    falso_get.consultadas = consultadas
    falso_get.respuestas = respuestas
    return falso_get


def publicar(proveedor, dia: datetime.date, venta: str, compra: str | None = None):
    proveedor.respuestas[dia.isoformat()] = (
        200,
        {"precio_venta": venta, "precio_compra": compra or venta},
    )


# --- traer el dato ---------------------------------------------------------


def test_trae_el_tipo_de_cambio_del_dia(sesion, proveedor):
    publicar(proveedor, VIERNES, "3.756", "3.749")

    resultado = cambio.consultar(sesion, VIERNES)

    assert resultado.venta == Decimal("3.756")
    assert resultado.compra == Decimal("3.749")
    assert not resultado.es_de_otro_dia


def test_el_domingo_rige_el_del_viernes(sesion, proveedor):
    """No es un fallo: los sábados y domingos no se publica.

    La regla es usar la última publicación anterior, y queda dicho de qué
    día salió — que es lo que hay que poder explicar si alguien pregunta por
    qué una factura del domingo tiene el tipo de cambio del viernes.
    """
    publicar(proveedor, VIERNES, "3.756")

    resultado = cambio.consultar(sesion, DOMINGO)

    assert resultado.venta == Decimal("3.756")
    assert resultado.fecha_publicacion == VIERNES
    assert resultado.fecha_solicitada == DOMINGO
    assert resultado.es_de_otro_dia
    assert proveedor.consultadas == ["2026-08-23", "2026-08-22", "2026-08-21"]


def test_no_se_pregunta_dos_veces_por_el_mismo_dia(sesion, proveedor):
    """Un tipo de cambio pasado no cambia nunca: se guarda y se reusa.

    Es la única cosa en MINAT que se puede guardar sin caducidad, y en un
    local con cien facturas al día es la diferencia entre una llamada al
    proveedor y cien.
    """
    publicar(proveedor, VIERNES, "3.756")

    cambio.consultar(sesion, VIERNES)
    cambio.consultar(sesion, VIERNES)
    cambio.consultar(sesion, VIERNES)

    assert proveedor.consultadas == ["2026-08-21"]
    assert sesion.get(TipoCambioPublicado, VIERNES).venta == "3.756"


def test_un_dia_futuro_no_tiene_tipo_de_cambio(sesion, proveedor):
    manana = datetime.date.today() + datetime.timedelta(days=1)
    with pytest.raises(ErrorDeTipoCambio, match="todavía no ha llegado"):
        cambio.consultar(sesion, manana)


# --- lo que no hace --------------------------------------------------------


def test_sin_proveedor_lo_dice_y_no_inventa(sesion, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_TIPO_CAMBIO_API_URL", "")
    with pytest.raises(ErrorDeTipoCambio, match="No hay servicio"):
        cambio.consultar(sesion, VIERNES)


def test_si_el_servicio_no_responde_no_se_emite(sesion, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_TIPO_CAMBIO_API_URL", URL)

    def se_cae(url, headers=None, timeout=None):
        raise httpx.ConnectError("sin red")

    monkeypatch.setattr(httpx, "get", se_cae)
    with pytest.raises(ErrorDeTipoCambio, match="no respondió"):
        cambio.consultar(sesion, VIERNES)


def test_un_feriado_largo_tiene_tope(sesion, proveedor):
    """Se retrocede, pero no indefinidamente: sin tope buscaría para siempre."""
    with pytest.raises(ErrorDeTipoCambio, match="días anteriores"):
        cambio.consultar(sesion, VIERNES)
    assert len(proveedor.consultadas) == cambio.DIAS_HACIA_ATRAS + 1


def test_un_token_rechazado_no_es_un_dia_sin_publicacion(sesion, proveedor):
    """Un 401 es un problema de configuración; un 404 es un domingo.

    Confundirlos haría que un token vencido se viera como diez días
    seguidos sin publicación, que es el error más difícil de diagnosticar
    de los dos.
    """
    proveedor.respuestas[VIERNES.isoformat()] = (401, {})
    with pytest.raises(ErrorDeTipoCambio, match="token"):
        cambio.consultar(sesion, VIERNES)


def test_una_respuesta_sin_el_dato_no_pasa_por_buena(sesion, proveedor):
    proveedor.respuestas[VIERNES.isoformat()] = (200, {"algo": "otra cosa"})
    with pytest.raises(ErrorDeTipoCambio, match="no se pudo leer"):
        cambio.consultar(sesion, VIERNES)


def test_el_que_manda_la_caja_queda_guardado(sesion):
    """Para que la siguiente factura del mismo día use exactamente el mismo."""
    cambio.registrar_a_mano(sesion, VIERNES, Decimal("3.800"))

    assert cambio.consultar(sesion, VIERNES).venta == Decimal("3.800")
