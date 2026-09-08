"""Dos peticiones de la MISMA venta, al mismo tiempo.

La referencia externa ya cubría el caso normal: la cajera aprieta, no ve
respuesta y vuelve a apretar. Ahí el segundo intento llega cuando el primero
terminó, encuentra el comprobante y devuelve ese mismo.

Lo que no cubría es que lleguen **a la vez**. Entre consultar si ya existe y
guardar el resultado pasan los segundos que tardan la firma y SUNAT. Dos
peticiones dentro de esa ventana pasaban las dos el control, gastaban dos
correlativos y emitían dos comprobantes; el segundo chocaba contra el índice
único al guardar, o sea **después** de que SUNAT ya lo tenía.

Eso dejaba un comprobante aceptado que no estaba en el registro: invisible
para el panel, ausente del resumen diario e imposible de conciliar. Estas
pruebas fijan que no vuelva a pasar.
"""

import threading

import pytest

from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.en_curso import EmisionEnCurso, soltar_turno, tomar_turno
from app.negocios.servicio import ultimo_correlativo
from app.tributacion.domain.enums import TipoComprobante
from tests.conftest import solicitud_boleta

BASE = "/api/v1/tributacion"
REFERENCIA = "lima-Vsimultanea"


# --- el turno, en aislado --------------------------------------------------


def test_solo_uno_toma_el_turno(sesion, negocio):
    assert tomar_turno(sesion, negocio, REFERENCIA) is True
    assert tomar_turno(sesion, negocio, REFERENCIA) is False


def test_al_soltarlo_se_puede_volver_a_intentar(sesion, negocio):
    """Si el envío no llegó a SUNAT, hay que poder reintentar enseguida."""
    tomar_turno(sesion, negocio, REFERENCIA)
    soltar_turno(sesion, negocio, REFERENCIA)
    assert tomar_turno(sesion, negocio, REFERENCIA) is True


def test_sin_referencia_no_hay_turno_que_tomar(sesion, negocio):
    """Quien no manda referencia acepta que cada envío es una venta nueva."""
    assert tomar_turno(sesion, negocio, None) is True
    assert tomar_turno(sesion, negocio, None) is True
    assert sesion.query(EmisionEnCurso).count() == 0


def test_dos_ventas_distintas_no_se_estorban(sesion, negocio):
    assert tomar_turno(sesion, negocio, "lima-V1") is True
    assert tomar_turno(sesion, negocio, "lima-V2") is True


def test_un_turno_abandonado_caduca(sesion, negocio):
    """Si el proceso muere a media emisión, esa venta no queda bloqueada."""
    import datetime

    from app.negocios.en_curso import MINUTOS_DE_VIDA
    from app.tributacion.domain.tiempo import ahora_peru_naive

    tomar_turno(sesion, negocio, REFERENCIA)
    viejo = sesion.query(EmisionEnCurso).one()
    viejo.iniciada_en = ahora_peru_naive() - datetime.timedelta(minutes=MINUTOS_DE_VIDA + 1)
    sesion.commit()

    assert tomar_turno(sesion, negocio, REFERENCIA) is True


def test_el_turno_es_por_negocio(sesion, negocio):
    """Dos locales pueden tener el mismo número de venta y no chocar."""
    from app.negocios.servicio import crear_negocio

    otro = crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="POLLERIA EL BRASERO EIRL",
        direccion="Av. Huancane 455",
        ubigeo="211101",
        departamento="PUNO",
        provincia="SAN ROMAN",
        distrito="JULIACA",
    ).negocio

    assert tomar_turno(sesion, negocio, REFERENCIA) is True
    assert tomar_turno(sesion, otro, REFERENCIA) is True


# --- la carrera de verdad, por HTTP ----------------------------------------


@pytest.fixture
def local_concurrente(tmp_path, monkeypatch):
    """Un MINAT como el de verdad: una sesión NUEVA por petición.

    El resto de las pruebas comparte una sola sesión, que alcanza y es más
    simple. Acá no sirve: una sesión de SQLAlchemy no es apta para varios
    hilos, así que compartirla haría fallar el arnés antes de que se pruebe
    nada. En producción cada petición abre la suya —`obtener_sesion`— y eso
    es justo lo que hay que reproducir para que la carrera sea real.
    """
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.database import Base, obtener_sesion
    from app.main import app
    from app.negocios.servicio import crear_negocio
    from scripts.certificado_pruebas import crear_certificado_autofirmado
    from tests.conftest import RUC_FICTICIO

    motor = create_engine(
        f"sqlite:///{tmp_path / 'concurrente.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=motor)
    Fabrica = sessionmaker(bind=motor, autoflush=False, expire_on_commit=False)

    preparacion = Fabrica()
    creado = crear_negocio(
        preparacion,
        ruc=RUC_FICTICIO,
        razon_social="Restaurant El Sabor SAC",
        direccion="Av. Los Proceres 123",
        ubigeo="150101",
        departamento="LIMA",
        provincia="LIMA",
        distrito="SAN ISIDRO",
    )
    pfx = tmp_path / "c.pfx"
    pfx.write_bytes(crear_certificado_autofirmado(ruc=RUC_FICTICIO, password="x"))
    creado.negocio.certificado_ruta = str(pfx)
    creado.negocio.certificado_password = "x"
    preparacion.commit()

    def una_sesion_por_peticion():
        sesion = Fabrica()
        try:
            yield sesion
        finally:
            sesion.close()

    app.dependency_overrides[obtener_sesion] = una_sesion_por_peticion
    cliente = TestClient(app)
    cliente.headers.update({"Authorization": f"Bearer {creado.llave}"})
    try:
        yield cliente, Fabrica, creado.negocio
    finally:
        app.dependency_overrides.clear()
        preparacion.close()
        motor.dispose()


def test_dos_peticiones_a_la_vez_emiten_un_solo_comprobante(local_concurrente, monkeypatch):
    """La prueba que da nombre al módulo.

    Se simula la ventana real: SUNAT tarda en contestar. Sin el turno, las
    dos peticiones emitían las dos; con él, una emite y la otra se entera
    antes de gastar nada.
    """
    import time

    from app.tributacion.sunat.cliente_soap import ClienteSunat
    from tests.test_cdr import construir_cdr
    from tests.test_panel import _sunat_responde

    cliente, Fabrica, negocio = local_concurrente
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    # SUNAT no contesta al instante: ahí vive la ventana que se está cerrando.
    original = ClienteSunat.enviar_comprobante

    def lento(self, nombre, datos):
        time.sleep(0.6)
        return original(self, nombre, datos)

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", lento)

    cuerpo = solicitud_boleta(referencia_externa=REFERENCIA)
    respuestas = []

    def emitir():
        respuestas.append(cliente.post(f"{BASE}/enviar", json=cuerpo))

    hilos = [threading.Thread(target=emitir) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    codigos = sorted(r.status_code for r in respuestas)
    assert codigos == [200, 409], f"se esperaba una emisión y un rechazo, salió {codigos}"

    # Lo que de verdad importa: un solo comprobante, en SUNAT y en el registro.
    revision = Fabrica()
    try:
        assert revision.query(ComprobanteEmitido).count() == 1
        assert ultimo_correlativo(revision, negocio, TipoComprobante.BOLETA, "B001") == 1
    finally:
        revision.close()


def test_el_que_pierde_la_carrera_no_gasta_correlativo(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Un hueco en la numeración se explica; uno por cada doble clic, no."""
    from tests.test_panel import _certificar

    _certificar(negocio, sesion, tmp_path)
    tomar_turno(sesion, negocio, REFERENCIA)  # alguien más está emitiendo

    antes = ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")
    respuesta = cliente_api.post(
        f"{BASE}/enviar", json=solicitud_boleta(referencia_externa=REFERENCIA)
    )

    assert respuesta.status_code == 409
    assert "se está emitiendo en este momento" in respuesta.json()["detail"]
    assert ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") == antes


def test_despues_de_emitir_el_turno_queda_libre(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """El turno no puede quedarse tomado: el reintento normal debe seguir andando."""
    from tests.test_cdr import construir_cdr
    from tests.test_panel import _certificar, _sunat_responde

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    cuerpo = solicitud_boleta(referencia_externa=REFERENCIA)
    assert cliente_api.post(f"{BASE}/enviar", json=cuerpo).status_code == 200
    assert sesion.query(EmisionEnCurso).count() == 0

    # Y el reintento sigue devolviendo el mismo comprobante, como siempre.
    segunda = cliente_api.post(f"{BASE}/enviar", json=cuerpo)
    assert segunda.status_code == 200
    assert segunda.json()["repetida"] is True


def test_si_la_emision_falla_el_turno_tambien_se_suelta(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Un envío caído no puede dejar esa venta bloqueada para siempre."""
    from app.tributacion.sunat.cliente_soap import ClienteSunat, ErrorDeEnvio
    from tests.test_panel import _certificar

    _certificar(negocio, sesion, tmp_path)

    def caida(self, nombre, datos):
        raise ErrorDeEnvio("SUNAT no responde")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", caida)
    assert (
        cliente_api.post(
            f"{BASE}/enviar", json=solicitud_boleta(referencia_externa=REFERENCIA)
        ).status_code
        == 502
    )
    assert sesion.query(EmisionEnCurso).count() == 0
