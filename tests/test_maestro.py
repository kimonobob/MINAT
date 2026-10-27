"""Panel maestro: la cartera completa, y quién puede verla.

El panel maestro es la única parte de MINAT que cruza inquilinos. Por eso
lo que más se prueba aquí no es lo que muestra, sino lo que no deja pasar:
una llave de negocio no puede abrirlo, y sin MINAT_ADMIN_KEY no existe.
"""

import datetime
from decimal import Decimal

import pytest

from app.core.config import settings
from app.negocios.servicio import crear_negocio
from app.tributacion.sunat.cdr import EstadoComprobante
from tests.test_panel import HOY, guardar

BASE = "/api/v1/maestro"
LLAVE_ADMIN = "minat_admin_llave_de_prueba_no_es_real"
AYER = HOY - datetime.timedelta(days=1)


@pytest.fixture
def admin(monkeypatch, cliente_sin_llave):
    """Cliente autenticado como el operador de MINAT."""
    monkeypatch.setattr(settings, "MINAT_ADMIN_KEY", LLAVE_ADMIN)
    cliente_sin_llave.headers.update({"Authorization": f"Bearer {LLAVE_ADMIN}"})
    return cliente_sin_llave


@pytest.fixture
def otro_negocio(sesion):
    return crear_negocio(
        sesion,
        ruc="20987654321",
        razon_social="BODEGA DONA ROSA",
        nombre_comercial="Dona Rosa",
        direccion="Jr. Deustua 610",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    ).negocio


# --- la puerta -------------------------------------------------------------


def test_sin_llave_de_administracion_el_panel_maestro_no_existe(cliente_sin_llave, monkeypatch):
    """Sin la variable de entorno no se abre: nunca hay una llave por defecto."""
    monkeypatch.setattr(settings, "MINAT_ADMIN_KEY", "")
    respuesta = cliente_sin_llave.get(f"{BASE}/panorama")
    assert respuesta.status_code == 503
    assert "MINAT_ADMIN_KEY" in respuesta.json()["detail"]


def test_la_llave_de_un_negocio_no_abre_el_panel_maestro(cliente_api, monkeypatch, negocio):
    """El agujero que esto tapa: un inquilino viendo la cartera entera."""
    monkeypatch.setattr(settings, "MINAT_ADMIN_KEY", LLAVE_ADMIN)
    assert cliente_api.get(f"{BASE}/panorama").status_code == 401
    assert cliente_api.get(f"{BASE}/negocios").status_code == 401
    assert cliente_api.get(f"{BASE}/comprobantes").status_code == 401
    assert cliente_api.get(f"{BASE}/alertas").status_code == 401


def test_una_llave_parecida_tampoco_abre(cliente_sin_llave, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_ADMIN_KEY", LLAVE_ADMIN)
    cliente_sin_llave.headers.update({"Authorization": f"Bearer {LLAVE_ADMIN}x"})
    assert cliente_sin_llave.get(f"{BASE}/panorama").status_code == 401


def test_sin_cabecera_pide_la_llave(cliente_sin_llave, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_ADMIN_KEY", LLAVE_ADMIN)
    respuesta = cliente_sin_llave.get(f"{BASE}/panorama")
    assert respuesta.status_code == 401
    assert respuesta.headers["WWW-Authenticate"] == "Bearer"


# --- la cartera ------------------------------------------------------------


def test_el_panorama_suma_todos_los_negocios(admin, sesion, negocio, otro_negocio):
    guardar(sesion, negocio, 1, importe="118.00")
    guardar(sesion, negocio, 2, importe="82.00")
    guardar(sesion, otro_negocio, 1, importe="50.00")

    cuerpo = admin.get(f"{BASE}/panorama", params={"dia": HOY.isoformat()}).json()
    assert cuerpo["negocios"] == 2
    assert cuerpo["emitidos"] == 3
    assert Decimal(cuerpo["facturado"]) == Decimal("250.00")


def test_lo_rechazado_no_cuenta_como_facturado(admin, sesion, negocio):
    guardar(sesion, negocio, 1, importe="118.00")
    guardar(sesion, negocio, 2, importe="500.00", estado=EstadoComprobante.RECHAZADO.value)

    cuerpo = admin.get(f"{BASE}/panorama", params={"dia": HOY.isoformat()}).json()
    assert cuerpo["emitidos"] == 2
    assert Decimal(cuerpo["facturado"]) == Decimal("118.00")
    assert cuerpo["requieren_accion"] == 1


def test_cada_negocio_trae_su_ficha(admin, sesion, negocio, otro_negocio):
    guardar(sesion, negocio, 1)

    fichas = {
        f["ruc"]: f
        for f in admin.get(f"{BASE}/negocios", params={"dia": HOY.isoformat()}).json()["negocios"]
    }
    assert set(fichas) == {negocio.ruc, otro_negocio.ruc}
    assert fichas[negocio.ruc]["emitidos_hoy"] == 1
    assert fichas[negocio.ruc]["ultimo"]["comprobante"] == "B001-00000001"
    assert fichas[otro_negocio.ruc]["ultimo"] is None


def test_un_negocio_que_nunca_emitio_se_distingue_de_uno_caido(
    admin, sesion, negocio, otro_negocio
):
    """No es lo mismo recién dado de alta que dejó de emitir hoy."""
    guardar(sesion, negocio, 1)
    fichas = {
        f["ruc"]: f
        for f in admin.get(f"{BASE}/negocios", params={"dia": HOY.isoformat()}).json()["negocios"]
    }
    assert fichas[otro_negocio.ruc]["estado"] == "sin_emitir"
    assert fichas[negocio.ruc]["estado"] == "ok"


def test_un_negocio_con_algo_grave_sale_marcado(admin, sesion, negocio):
    guardar(sesion, negocio, 1, estado=EstadoComprobante.PENDIENTE.value)
    ficha = admin.get(f"{BASE}/negocios", params={"dia": HOY.isoformat()}).json()["negocios"][0]
    assert ficha["estado"] == "critico"
    assert ficha["alertas_criticas"] >= 1


# --- comprobantes de toda la cartera --------------------------------------


def test_los_comprobantes_vienen_con_su_negocio(admin, sesion, negocio, otro_negocio):
    guardar(sesion, negocio, 1)
    guardar(sesion, otro_negocio, 1)

    cuerpo = admin.get(f"{BASE}/comprobantes").json()
    assert cuerpo["cantidad"] == 2
    nombres = {c["negocio"]["nombre"] for c in cuerpo["comprobantes"]}
    assert nombres == {negocio.razon_social, otro_negocio.razon_social}


def test_se_puede_acotar_a_un_negocio(admin, sesion, negocio, otro_negocio):
    guardar(sesion, negocio, 1)
    guardar(sesion, otro_negocio, 1)

    cuerpo = admin.get(f"{BASE}/comprobantes", params={"ruc": otro_negocio.ruc}).json()
    assert cuerpo["cantidad"] == 1
    assert cuerpo["comprobantes"][0]["negocio"]["ruc"] == otro_negocio.ruc


def test_se_puede_filtrar_por_lo_que_fallo(admin, sesion, negocio, otro_negocio):
    guardar(sesion, negocio, 1)
    guardar(sesion, otro_negocio, 1, estado=EstadoComprobante.RECHAZADO.value)

    cuerpo = admin.get(f"{BASE}/comprobantes", params={"estado": "rechazado"}).json()
    assert cuerpo["cantidad"] == 1
    assert cuerpo["comprobantes"][0]["negocio"]["ruc"] == otro_negocio.ruc


# --- bandeja y detalle -----------------------------------------------------


def test_la_bandeja_junta_las_alertas_de_todos(admin, sesion, negocio, otro_negocio):
    guardar(sesion, negocio, 1, estado=EstadoComprobante.RECHAZADO.value)
    guardar(sesion, otro_negocio, 1, estado=EstadoComprobante.PENDIENTE.value)

    cuerpo = admin.get(f"{BASE}/alertas", params={"dia": HOY.isoformat()}).json()
    assert cuerpo["cantidad"] >= 2
    assert cuerpo["alertas"][0]["severidad"] == "critica", "lo más grave va primero"
    for alerta in cuerpo["alertas"]:
        assert alerta["negocio"]["ruc"], "toda alerta dice de qué negocio es"
        assert alerta["accion"]


def test_entrar_a_un_negocio_trae_ficha_comprobantes_y_alertas(admin, sesion, negocio):
    guardar(sesion, negocio, 1, estado=EstadoComprobante.RECHAZADO.value)

    cuerpo = admin.get(f"{BASE}/negocios/{negocio.ruc}", params={"dia": HOY.isoformat()}).json()
    assert cuerpo["ficha"]["ruc"] == negocio.ruc
    assert len(cuerpo["comprobantes"]) == 1
    assert cuerpo["alertas"]


def test_un_ruc_que_no_esta_en_minat_da_404(admin):
    respuesta = admin.get(f"{BASE}/negocios/20000000001")
    assert respuesta.status_code == 404
    assert "20000000001" in respuesta.json()["detail"]


# --- el negocio por dentro -------------------------------------------------


def test_el_detalle_trae_las_series_y_lo_que_sigue(admin, sesion, negocio):
    from app.negocios.servicio import fijar_correlativo
    from app.tributacion.domain.enums import TipoComprobante

    fijar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001", 247)

    series = admin.get(f"{BASE}/negocios/{negocio.ruc}").json()["series"]
    assert series[0]["serie"] == "B001"
    assert series[0]["siguiente"] == "00000248"


def test_la_actividad_muestra_tambien_los_dias_en_cero(admin, sesion, negocio):
    """Un día sin emitir es justo lo que hay que ver; si no sale la fila, no se ve."""
    guardar(sesion, negocio, 1, fecha=HOY)

    actividad = admin.get(f"{BASE}/negocios/{negocio.ruc}", params={"dia": HOY.isoformat()}).json()[
        "actividad"
    ]
    assert len(actividad) == 7
    assert actividad[0]["fecha"] == HOY.isoformat()
    assert actividad[0]["emitidos"] == 1
    assert actividad[1]["emitidos"] == 0, "el día anterior existe aunque esté vacío"


def test_lo_rechazado_no_infla_la_actividad(admin, sesion, negocio):
    guardar(sesion, negocio, 1, fecha=HOY, importe="118.00")
    guardar(
        sesion, negocio, 2, fecha=HOY, importe="900.00", estado=EstadoComprobante.RECHAZADO.value
    )

    actividad = admin.get(f"{BASE}/negocios/{negocio.ruc}", params={"dia": HOY.isoformat()}).json()[
        "actividad"
    ]
    assert actividad[0]["facturado"] == "118.00"


# --- el certificado ---------------------------------------------------------
#
# Vencido, el negocio deja de emitir de un día para otro. La fecha se lee del
# propio .pfx: no hay una copia en la base que se pueda quedar desfasada.


def _certificar(negocio, sesion, tmp_path, dias: int):
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    ruta = tmp_path / f"cert{dias}.pfx"
    ruta.write_bytes(
        crear_certificado_autofirmado(ruc=negocio.ruc, password="x", dias_vigencia=dias)
    )
    negocio.certificado_ruta = str(ruta)
    negocio.certificado_password = "x"
    sesion.commit()


def test_la_ficha_dice_cuando_vence_el_certificado(admin, sesion, negocio, tmp_path):
    """Los días restantes se cuentan contra la fecha que dice el .pfx.

    Nada de comparar con un número fijo: el certificado se genera al correr
    la prueba, así que lo que se verifica es la coherencia entre la fecha
    de vencimiento y la cuenta, no un valor de calendario.
    """
    from app.tributacion.domain.tiempo import fecha_emision_peru

    _certificar(negocio, sesion, tmp_path, dias=200)

    cert = admin.get(f"{BASE}/negocios/{negocio.ruc}").json()["ficha"]["certificado"]
    vence = datetime.date.fromisoformat(cert["vence"])
    assert cert["dias_restantes"] == (vence - fecha_emision_peru()).days
    assert cert["dias_restantes"] == 200
    assert cert["vencido"] is False
    assert cert["por_vencer"] is False


def test_un_certificado_por_vencer_genera_alerta(admin, sesion, negocio, tmp_path):
    _certificar(negocio, sesion, tmp_path, dias=20)

    alertas = admin.get(f"{BASE}/alertas").json()["alertas"]
    aviso = next(a for a in alertas if a["tipo"] == "certificado_por_vencer")
    assert "vence en" in aviso["titulo"]
    assert aviso["severidad"] == "media"


def test_un_certificado_a_punto_de_vencer_es_critico(admin, sesion, negocio, tmp_path):
    _certificar(negocio, sesion, tmp_path, dias=3)

    alertas = admin.get(f"{BASE}/alertas").json()["alertas"]
    aviso = next(a for a in alertas if a["tipo"] == "certificado_por_vencer")
    assert aviso["severidad"] == "critica"


def test_un_negocio_sin_certificado_no_inventa_una_fecha(admin, sesion, negocio):
    ficha = admin.get(f"{BASE}/negocios/{negocio.ruc}").json()["ficha"]
    assert ficha["certificado"] is None
    alertas = admin.get(f"{BASE}/alertas").json()["alertas"]
    assert not [a for a in alertas if a["tipo"] == "certificado_por_vencer"]


# --- descargar el comprobante ----------------------------------------------


def test_se_puede_bajar_el_xml_de_un_comprobante(admin, sesion, negocio, tmp_path):
    """Es lo que se le manda a un cliente que llamó porque perdió una factura.

    El XML *es* el comprobante: hay obligación de conservarlo y de poder
    mostrarlo. Antes el botón del panel no hacía nada.
    """

    fila = guardar(sesion, negocio, 1)
    fila.xml_archivo = "20123456789-03-B001-00000001.xml"
    sesion.commit()

    from app.tributacion.almacen import carpeta

    destino = carpeta("xml") / negocio.ruc / fila.xml_archivo
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(b"<Invoice/>")
    try:
        respuesta = admin.get(f"{BASE}/negocios/{negocio.ruc}/comprobantes/B001-1/xml")
        assert respuesta.status_code == 200
        assert respuesta.content == b"<Invoice/>"
    finally:
        destino.unlink(missing_ok=True)


def test_un_comprobante_sin_constancia_lo_dice(admin, sesion, negocio):
    """Sin CDR es que nunca llegó a SUNAT, y eso hay que decirlo, no fallar."""
    guardar(sesion, negocio, 1)

    respuesta = admin.get(f"{BASE}/negocios/{negocio.ruc}/comprobantes/B001-1/cdr")

    assert respuesta.status_code == 404
    assert "nunca llegaron a SUNAT" in respuesta.json()["detail"]


def test_no_se_puede_bajar_el_comprobante_de_otro_negocio(admin, sesion, negocio, otro_negocio):
    """El panel maestro cruza inquilinos a propósito, pero no los confunde."""
    guardar(sesion, negocio, 1)

    respuesta = admin.get(f"{BASE}/negocios/{otro_negocio.ruc}/comprobantes/B001-1/xml")

    assert respuesta.status_code == 404


def test_un_nombre_con_saltos_de_carpeta_no_saca_la_lectura_de_su_sitio(admin, sesion, negocio):
    """El nombre viene de la base, pero igual se compone contra su carpeta."""
    fila = guardar(sesion, negocio, 1)
    fila.xml_archivo = "../../../../etc/passwd"
    sesion.commit()

    respuesta = admin.get(f"{BASE}/negocios/{negocio.ruc}/comprobantes/B001-1/xml")

    assert respuesta.status_code == 404


def test_una_llave_de_negocio_no_baja_nada_del_panel_maestro(cliente_api, sesion, negocio):
    guardar(sesion, negocio, 1)
    respuesta = cliente_api.get(f"{BASE}/negocios/{negocio.ruc}/comprobantes/B001-1/xml")
    assert respuesta.status_code == 401
