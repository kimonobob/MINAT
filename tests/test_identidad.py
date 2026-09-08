"""Buscar al cliente por su documento, desde la caja.

El nombre del cliente lo teclea el cajero con la cola esperando, y un nombre
mal escrito en un comprobante aceptado solo se arregla con una nota de
crédito. Esto lo busca por él.

Dos reglas mandan sobre todo lo demás:

- **Nunca bloquea la venta.** Sin proveedor, con el proveedor caído o con un
  documento que no figura, responde 200 diciendo qué pasó. Una caja que no
  puede cobrar porque un tercero está caído es peor que una caja sin esta
  comodidad.
- **La consulta sale del servidor.** La caja le pregunta a MINAT y MINAT al
  proveedor. Si la caja consultara directo, el token estaría en el
  navegador de cada local.
"""

import httpx
import pytest

from app.core.config import settings
from app.negocios import identidad
from app.negocios.identidad import DniConsultado, ErrorDeConsulta
from app.tributacion.domain.enums import TipoDocumentoIdentidad

BASE = "/api/v1/panel/identidad"
DNI = "44443333"
RUC = "20131312955"
URL = "https://ejemplo.test/dni"


@pytest.fixture
def proveedor(monkeypatch):
    """Un servicio de DNI que responde lo que cada prueba diga."""
    monkeypatch.setattr(settings, "MINAT_DNI_API_URL", URL)
    monkeypatch.setattr(settings, "MINAT_DNI_API_TOKEN", "token-de-prueba")
    consultadas: list[str] = []
    respuestas: dict[str, tuple[int, dict]] = {}

    def falso_get(url, headers=None, timeout=None):
        numero = url.split("numero=")[-1]
        consultadas.append(numero)
        codigo, cuerpo = respuestas.get(numero, (404, {}))
        return httpx.Response(codigo, json=cuerpo, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", falso_get)
    falso_get.consultadas = consultadas
    falso_get.respuestas = respuestas
    return falso_get


# --- lo que encuentra ------------------------------------------------------


def test_un_dni_devuelve_el_nombre(cliente_api, proveedor):
    proveedor.respuestas[DNI] = (200, {"full_name": "ROMAINA SILVA LISMELI"})

    datos = cliente_api.get(f"{BASE}/1/{DNI}").json()

    assert datos["encontrado"] is True
    assert datos["nombre"] == "ROMAINA SILVA LISMELI"
    assert datos["numero"] == DNI


def test_el_nombre_se_arma_si_viene_en_piezas(sesion, proveedor):
    """En el orden del comprobante: apellidos y después nombres."""
    proveedor.respuestas[DNI] = (
        200,
        {"first_name": "Lismeli", "first_last_name": "Romaina", "second_last_name": "Silva"},
    )

    encontrada = identidad.consultar(sesion, TipoDocumentoIdentidad.DNI, DNI)

    assert encontrada.nombre == "ROMAINA SILVA LISMELI"


def test_no_se_pregunta_dos_veces_por_el_mismo_dni(sesion, proveedor):
    """Un nombre no cambia de un día para otro, y cada consulta se paga."""
    proveedor.respuestas[DNI] = (200, {"full_name": "ROMAINA SILVA LISMELI"})

    for _ in range(3):
        identidad.consultar(sesion, TipoDocumentoIdentidad.DNI, DNI)

    assert proveedor.consultadas == [DNI]
    assert sesion.get(DniConsultado, DNI) is not None


def test_un_ruc_devuelve_la_razon_social(cliente_api, monkeypatch):
    """El RUC ya tenía padrón: se reusa en vez de escribir otro camino."""
    monkeypatch.setattr(settings, "MINAT_RUC_API_URL", "https://ejemplo.test/ruc")

    def falso_get(url, headers=None, timeout=None):
        return httpx.Response(
            200,
            json={"razonSocial": "IMPORTACIONES DEL SUR SAC", "direccion": "Av. Lima 100"},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx, "get", falso_get)

    datos = cliente_api.get(f"{BASE}/6/{RUC}").json()

    assert datos["encontrado"] is True
    assert datos["nombre"] == "IMPORTACIONES DEL SUR SAC"
    assert datos["direccion"] == "Av. Lima 100"


# --- lo que NO hace: parar la venta ---------------------------------------


def test_sin_proveedor_responde_200_y_lo_dice(cliente_api):
    respuesta = cliente_api.get(f"{BASE}/1/{DNI}")

    assert respuesta.status_code == 200, "un fallo de consulta no puede parar un cobro"
    assert respuesta.json()["encontrado"] is False
    assert "a mano" in respuesta.json()["motivo"]


def test_un_dni_que_no_figura_responde_200(cliente_api, proveedor):
    respuesta = cliente_api.get(f"{BASE}/1/{DNI}")

    assert respuesta.status_code == 200
    assert respuesta.json()["encontrado"] is False
    assert "no figura" in respuesta.json()["motivo"]


def test_si_el_servicio_se_cae_responde_200(cliente_api, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_DNI_API_URL", URL)

    def se_cae(url, headers=None, timeout=None):
        raise httpx.ConnectError("sin red")

    monkeypatch.setattr(httpx, "get", se_cae)

    respuesta = cliente_api.get(f"{BASE}/1/{DNI}")

    assert respuesta.status_code == 200
    assert respuesta.json()["encontrado"] is False


def test_un_documento_mal_tecleado_no_gasta_una_consulta(cliente_api, proveedor):
    """El largo se comprueba acá; pagar por descubrir un tecleo malo es tonto."""
    respuesta = cliente_api.get(f"{BASE}/1/123")

    assert respuesta.status_code == 200
    assert respuesta.json()["encontrado"] is False
    assert "8 dígitos" in respuesta.json()["motivo"]
    assert proveedor.consultadas == []


def test_un_tipo_de_documento_que_no_existe_no_rompe(cliente_api):
    respuesta = cliente_api.get(f"{BASE}/9/{DNI}")

    assert respuesta.status_code == 200
    assert respuesta.json()["encontrado"] is False


def test_el_pasaporte_se_escribe_a_mano(sesion):
    """No hay padrón que consultar, y decirlo es mejor que fallar raro."""
    with pytest.raises(ErrorDeConsulta, match="a mano"):
        identidad.consultar(sesion, TipoDocumentoIdentidad.PASAPORTE, "X1234567")


# --- quién puede preguntar -------------------------------------------------


def test_sin_llave_no_se_consulta_a_nadie(cliente_sin_llave):
    """Si no, sería un buscador de nombres por DNI abierto a internet."""
    assert cliente_sin_llave.get(f"{BASE}/1/{DNI}").status_code == 401
