"""MINAT Central: ver veinte locales sin que los datos salgan de cada local.

Cada negocio emite en su propia máquina, con su certificado. El central
solo recibe un resumen de cómo le va a cada uno, para poder atenderlos sin
llamar por teléfono.

Las dos pruebas que importan de verdad acá no son las del camino feliz:

- que el parte **no lleve** certificados, llaves ni datos de clientes;
- que el central caído **no estorbe** al local, que tiene que seguir
  cobrando y emitiendo como si nada.
"""

import datetime
import json

import pytest

from app.central.modelos import MINUTOS_PARA_DARLA_POR_CAIDA, Instalacion
from app.central.parte import armar_parte
from app.central.servicio import (
    ErrorDeInstalacion,
    anotar_parte,
    autenticar,
    registrar_instalacion,
)
from app.core.config import settings
from tests.test_maestro import LLAVE_ADMIN, admin  # noqa: F401  (fixture)
from tests.test_panel import HOY, guardar

BASE = "/api/v1/central"


@pytest.fixture
def instalacion(sesion, negocio):
    return registrar_instalacion(sesion, nombre="Chifa Cuatro Dragones - Jr. Lima", ruc=negocio.ruc)


# --- el parte: qué lleva y qué no ------------------------------------------


def test_el_parte_dice_como_va_el_local(sesion, negocio):
    guardar(sesion, negocio, numero=1)
    guardar(sesion, negocio, numero=2)

    parte = armar_parte(sesion, HOY)

    assert parte["ambiente"] == settings.SUNAT_ENV
    assert len(parte["negocios"]) == 1
    linea = parte["negocios"][0]
    assert linea["ruc"] == negocio.ruc
    assert linea["emitidos_hoy"] == 2
    assert linea["tasa_igv"] == "18.00"


def test_el_parte_no_lleva_nada_que_deba_quedarse_en_el_local(sesion, negocio):
    """La regla de este módulo, convertida en prueba.

    Si alguien agrega un campo con el certificado, una llave o el nombre de
    un cliente del chifa, esto tiene que ponerse rojo. El central existe
    para atender locales, no para juntar sus datos.
    """
    guardar(sesion, negocio, numero=1)
    crudo = json.dumps(armar_parte(sesion, HOY), ensure_ascii=False).lower()

    assert negocio.llave_huella not in crudo
    assert "certificado_password" not in crudo
    assert "certificado_ruta" not in crudo
    assert "minat_" not in crudo, "no debe viajar ninguna llave"
    # Nada del cliente al que se le emitió: ni su nombre ni su documento.
    # (El RUC del emisor sí viaja, y debe: es cómo se identifica el local.)
    assert "juan perez quispe" not in crudo
    assert "cliente" not in crudo
    assert "items" not in crudo


def test_el_parte_cuenta_lo_que_hay_que_reparar(sesion, negocio):
    """Lo pendiente de envío y las boletas sin informar: eso se atiende."""
    from app.tributacion.sunat.cdr import EstadoComprobante

    guardar(sesion, negocio, numero=1, estado=EstadoComprobante.PENDIENTE.value)
    # Sin informar solo puede estar una boleta que no llegó: también es un
    # envío pendiente (las aceptadas ya están informadas, AUD-03).
    guardar(
        sesion,
        negocio,
        numero=2,
        fecha=HOY - datetime.timedelta(days=2),
        estado=EstadoComprobante.PENDIENTE.value,
    )

    linea = armar_parte(sesion, HOY)["negocios"][0]

    assert linea["pendientes_de_envio"] == 2
    assert linea["boletas_sin_informar"] == 1
    assert linea["alertas"]["total"] >= 1


# --- la puerta -------------------------------------------------------------


def test_una_instalacion_reporta_con_su_llave(cliente_sin_llave, instalacion, sesion):
    cliente_sin_llave.headers.update({"Authorization": f"Bearer {instalacion.llave}"})
    respuesta = cliente_sin_llave.post(f"{BASE}/reporte", json={"version": "0.1.0"})

    assert respuesta.status_code == 200
    assert respuesta.json()["recibido"] is True
    assert sesion.get(Instalacion, instalacion.instalacion.id).reportes == 1


def test_sin_llave_no_se_reporta(cliente_sin_llave):
    assert cliente_sin_llave.post(f"{BASE}/reporte", json={}).status_code == 401


def test_una_llave_inventada_no_reporta(cliente_sin_llave):
    cliente_sin_llave.headers.update({"Authorization": "Bearer minat_inst_loquesea"})
    assert cliente_sin_llave.post(f"{BASE}/reporte", json={}).status_code == 401


def test_una_instalacion_desactivada_deja_de_reportar(cliente_sin_llave, instalacion, sesion):
    """Dar de baja a un cliente tiene que cortarle el reporte."""
    instalacion.instalacion.activa = False
    sesion.commit()
    cliente_sin_llave.headers.update({"Authorization": f"Bearer {instalacion.llave}"})
    assert cliente_sin_llave.post(f"{BASE}/reporte", json={}).status_code == 401


def test_la_llave_de_un_negocio_no_sirve_para_reportar(cliente_api):
    """Son dos llaves distintas: una emite, la otra reporta."""
    assert cliente_api.post(f"{BASE}/reporte", json={}).status_code == 401


def test_la_llave_no_se_guarda_en_claro(sesion, instalacion):
    fila = sesion.get(Instalacion, instalacion.instalacion.id)
    assert fila.llave_huella != instalacion.llave
    assert autenticar(sesion, instalacion.llave).id == fila.id
    with pytest.raises(ErrorDeInstalacion):
        autenticar(sesion, "minat_inst_otra")


# --- el tablero del operador -----------------------------------------------


def test_el_operador_ve_sus_instalaciones(admin, instalacion, sesion):  # noqa: F811
    anotar_parte(sesion, instalacion.instalacion, {"version": "0.1.0", "negocios": []})

    datos = admin.get(f"{BASE}/instalaciones").json()

    assert datos["cantidad"] == 1
    assert datos["en_linea"] == 1
    assert datos["instalaciones"][0]["nombre"] == "Chifa Cuatro Dragones - Jr. Lima"


def test_una_instalacion_que_nunca_reporto_no_esta_en_linea(admin, instalacion):  # noqa: F811
    fila = admin.get(f"{BASE}/instalaciones").json()["instalaciones"][0]
    assert fila["en_linea"] is False
    assert fila["callada_hace_minutos"] is None


def test_una_instalacion_callada_se_da_por_caida(admin, instalacion, sesion):  # noqa: F811
    """Media hora sin reportar son tres partes seguidos que no llegaron."""
    from app.tributacion.domain.tiempo import ahora_peru_naive

    fila = instalacion.instalacion
    # Sin zona, como se guarda de verdad: ver `ahora_peru_naive`.
    fila.ultimo_reporte = ahora_peru_naive() - datetime.timedelta(
        minutes=MINUTOS_PARA_DARLA_POR_CAIDA + 5
    )
    sesion.commit()

    datos = admin.get(f"{BASE}/instalaciones").json()
    assert datos["en_linea"] == 0
    assert datos["instalaciones"][0]["callada_hace_minutos"] >= MINUTOS_PARA_DARLA_POR_CAIDA


def test_la_llave_de_una_instalacion_no_abre_el_tablero(
    cliente_sin_llave, instalacion, monkeypatch
):
    """Un local no puede ver los demás locales."""
    monkeypatch.setattr(settings, "MINAT_ADMIN_KEY", LLAVE_ADMIN)
    cliente_sin_llave.headers.update({"Authorization": f"Bearer {instalacion.llave}"})
    assert cliente_sin_llave.get(f"{BASE}/instalaciones").status_code == 401


def test_el_alta_entrega_la_llave_una_sola_vez(admin, negocio):  # noqa: F811
    respuesta = admin.post(
        f"{BASE}/instalaciones",
        json={"nombre": "Polleria El Brasero - Juliaca", "ruc": "20456789012"},
    )

    assert respuesta.status_code == 201
    llave = respuesta.json()["llave"]
    assert llave.startswith("minat_inst_")

    # La lista no la devuelve nunca más.
    listado = admin.get(f"{BASE}/instalaciones").json()
    assert llave not in json.dumps(listado)


# --- lo que el central NO puede hacer --------------------------------------


def test_el_central_no_tiene_ninguna_ruta_que_emita():
    """La línea que separa un proveedor de software de un PSE.

    El central mira los locales y ayuda a repararlos. Emitir por cuenta de
    un contribuyente desde acá sería otra figura ante SUNAT; la forma más
    sólida de no cruzar esa línea es que el botón no exista.
    """
    from app.api.routes.central import router

    rutas = " ".join(r.path for r in router.routes)
    for prohibida in ("enviar", "emitir", "nota-credito", "resumen", "comprobante"):
        assert prohibida not in rutas


# --- el reportero ----------------------------------------------------------


def test_sin_central_configurado_no_se_reporta(monkeypatch):
    from app.central import reportero

    monkeypatch.setattr(settings, "MINAT_CENTRAL_URL", "")
    monkeypatch.setattr(settings, "MINAT_CENTRAL_LLAVE", "")
    assert reportero.configurado() is False


def test_el_central_caido_no_tumba_al_local(monkeypatch):
    """La prueba más importante del módulo.

    Si el central no responde, el local tiene que seguir cobrando. Una
    excepción escapada acá mataría el bucle en silencio, que es la peor
    forma de quedarse sin monitoreo: parece que todo está bien.
    """
    import asyncio

    import httpx

    from app.central import reportero

    monkeypatch.setattr(settings, "MINAT_CENTRAL_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(settings, "MINAT_CENTRAL_LLAVE", "minat_inst_x")

    class Caido:
        async def post(self, *args, **kwargs):
            raise httpx.ConnectError("sin ruta al central")

    assert asyncio.run(reportero.enviar_parte(Caido())) is False
