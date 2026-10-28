"""El salón del local por MINAT, en lugar de Supabase.

Antes los equipos del chifa se sincronizaban por una base en internet que
dejaba leer y escribir a cualquiera con la clave pública de la página. Lo que
se prueba acá es lo que lo reemplaza: solo entra un equipo enlazado con un
código de la consola, cada negocio ve solo lo suyo, dos equipos que guardan
sobre la misma revisión no ganan los dos, y una tablet perdida se puede dejar
afuera.
"""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.api.routes import salon as rutas
from app.negocios import salon
from app.negocios.accesos import Acceso
from app.tributacion.domain.tiempo import ahora_peru_naive
from tests.test_maestro import admin, otro_negocio  # noqa: F401 - fixtures

BASE = "/api/v1"
SEDE = "cuatro-dragones"


@pytest.fixture(autouse=True)
def sin_intentos_previos():
    rutas._fallidos.clear()
    yield
    rutas._fallidos.clear()


def _codigo(cliente, ruc, nombre="Tablet del mozo") -> str:
    r = cliente.post(f"{BASE}/maestro/negocios/{ruc}/equipos", json={"nombre": nombre})
    assert r.status_code == 201, r.text
    return r.json()["codigo"]


def _enlazar(cliente, ruc, nombre="Tablet del mozo") -> dict:
    """Un equipo enlazado: el encabezado que manda en cada pedido."""
    r = cliente.post(f"{BASE}/salon/enlazar", json={"codigo": _codigo(cliente, ruc, nombre)})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Equipo {r.json()['llave']}"}


# --- la puerta ---------------------------------------------------------------


def test_sin_enlazar_no_entra(cliente_sin_llave):
    assert cliente_sin_llave.get(f"{BASE}/salon/yo").status_code == 401


def test_la_llave_de_la_caja_no_sirve_para_el_salon(cliente_api):
    """La llave del negocio emite comprobantes; la del salón es otra cosa."""
    assert cliente_api.get(f"{BASE}/salon/yo").status_code == 401


def test_se_enlaza_con_el_codigo_de_la_consola(admin, negocio):  # noqa: F811
    equipo = _enlazar(admin, negocio.ruc)

    r = admin.get(f"{BASE}/salon/yo", headers=equipo)

    assert r.status_code == 200
    assert r.json()["negocio"]["ruc"] == negocio.ruc
    assert r.json()["equipo"]["nombre"] == "Tablet del mozo"


def test_el_codigo_sirve_una_sola_vez(admin, negocio):  # noqa: F811
    codigo = _codigo(admin, negocio.ruc)
    assert admin.post(f"{BASE}/salon/enlazar", json={"codigo": codigo}).status_code == 201

    r = admin.post(f"{BASE}/salon/enlazar", json={"codigo": codigo})

    assert r.status_code == 400


def test_el_codigo_vence(admin, negocio, sesion):  # noqa: F811
    codigo = _codigo(admin, negocio.ruc)
    equipo = sesion.scalar(select(salon.EquipoDelLocal))
    equipo.codigo_vence_en = ahora_peru_naive() - timedelta(seconds=1)
    sesion.commit()

    assert admin.post(f"{BASE}/salon/enlazar", json={"codigo": codigo}).status_code == 400


def test_el_codigo_se_escribe_como_se_dicta(admin, negocio):  # noqa: F811
    """En minúsculas, con espacios o sin el guion: es el mismo código."""
    dictado = " " + _codigo(admin, negocio.ruc).lower().replace("-", " ") + " "

    assert admin.post(f"{BASE}/salon/enlazar", json={"codigo": dictado}).status_code == 201


def test_probar_codigos_al_azar_se_frena(admin):  # noqa: F811
    for _ in range(rutas.INTENTOS_POR_VENTANA):
        assert admin.post(f"{BASE}/salon/enlazar", json={"codigo": "AAAA-BBBB"}).status_code == 400

    assert admin.post(f"{BASE}/salon/enlazar", json={"codigo": "AAAA-BBBB"}).status_code == 429


def test_en_la_base_no_queda_ni_el_codigo_ni_la_llave(admin, negocio, sesion):  # noqa: F811
    codigo = _codigo(admin, negocio.ruc)
    llave = admin.post(f"{BASE}/salon/enlazar", json={"codigo": codigo}).json()["llave"]

    equipo = sesion.scalar(select(salon.EquipoDelLocal))
    sesion.refresh(equipo)
    guardado = " ".join(str(v) for v in equipo.__dict__.values())
    assert llave not in guardado and codigo.replace("-", "") not in guardado
    assert equipo.codigo_huella is None, "un código usado no queda vivo"


# --- el estado ---------------------------------------------------------------


def test_crear_traer_y_guardar(admin, negocio):  # noqa: F811
    equipo = _enlazar(admin, negocio.ruc)

    assert admin.get(f"{BASE}/salon/estado/{SEDE}/rev", headers=equipo).json() == {"rev": None}
    assert admin.get(f"{BASE}/salon/estado/{SEDE}", headers=equipo).status_code == 404

    r = admin.post(f"{BASE}/salon/estado/{SEDE}", json={"datos": {"mesas": {}}}, headers=equipo)
    assert (r.status_code, r.json()) == (201, {"rev": 1})

    nuevos = {"mesas": {"3": {"pedido": ["chaufa"]}}}
    r = admin.put(
        f"{BASE}/salon/estado/{SEDE}", json={"datos": nuevos, "rev_base": 1}, headers=equipo
    )
    assert r.json() == {"rev": 2}
    assert admin.get(f"{BASE}/salon/estado/{SEDE}", headers=equipo).json() == {
        "rev": 2,
        "datos": nuevos,
    }


def test_quien_guarda_sobre_una_revision_vieja_no_pisa_nada(admin, negocio):  # noqa: F811
    """El mozo y la caja leyeron la revisión 1; el segundo en guardar tiene que releer."""
    mozo = _enlazar(admin, negocio.ruc, "Mozo")
    caja = _enlazar(admin, negocio.ruc, "Caja")
    admin.post(f"{BASE}/salon/estado/{SEDE}", json={"datos": {"n": 0}}, headers=mozo)

    primero = admin.put(
        f"{BASE}/salon/estado/{SEDE}", json={"datos": {"n": "mozo"}, "rev_base": 1}, headers=mozo
    )
    segundo = admin.put(
        f"{BASE}/salon/estado/{SEDE}", json={"datos": {"n": "caja"}, "rev_base": 1}, headers=caja
    )

    assert primero.status_code == 200
    assert segundo.status_code == 409
    assert segundo.json()["detail"]["conflicto"] is True
    estado = admin.get(f"{BASE}/salon/estado/{SEDE}", headers=caja).json()
    assert estado == {"rev": 2, "datos": {"n": "mozo"}}


def test_crear_una_sede_que_ya_existe_es_conflicto(admin, negocio):  # noqa: F811
    equipo = _enlazar(admin, negocio.ruc)
    admin.post(f"{BASE}/salon/estado/{SEDE}", json={"datos": {}}, headers=equipo)

    r = admin.post(f"{BASE}/salon/estado/{SEDE}", json={"datos": {"x": 1}}, headers=equipo)

    assert r.status_code == 409


def test_cada_negocio_ve_solo_lo_suyo(admin, negocio, otro_negocio):  # noqa: F811
    """La misma sede escrita por dos negocios son dos salones distintos."""
    chifa = _enlazar(admin, negocio.ruc)
    bodega = _enlazar(admin, otro_negocio.ruc)
    admin.post(f"{BASE}/salon/estado/{SEDE}", json={"datos": {"de": "chifa"}}, headers=chifa)

    assert admin.get(f"{BASE}/salon/estado/{SEDE}", headers=bodega).status_code == 404
    r = admin.put(
        f"{BASE}/salon/estado/{SEDE}",
        json={"datos": {"de": "bodega"}, "rev_base": 1},
        headers=bodega,
    )
    assert r.status_code == 409, "no puede escribir el salón de otro"
    chifa_ve = admin.get(f"{BASE}/salon/estado/{SEDE}", headers=chifa).json()
    assert chifa_ve["datos"] == {"de": "chifa"}


@pytest.mark.parametrize("sede", ["../otra", "con espacio", "x" * 61])
def test_la_sede_se_valida(admin, negocio, sede):  # noqa: F811
    equipo = _enlazar(admin, negocio.ruc)
    r = admin.post(f"{BASE}/salon/estado/{sede}", json={"datos": {}}, headers=equipo)
    assert r.status_code in (404, 422)


def test_un_estado_enorme_no_entra(admin, negocio, monkeypatch):  # noqa: F811
    monkeypatch.setattr(salon, "MAXIMO_DATOS", 100)
    equipo = _enlazar(admin, negocio.ruc)

    r = admin.post(f"{BASE}/salon/estado/{SEDE}", json={"datos": {"x": "y" * 200}}, headers=equipo)

    assert r.status_code == 413


# --- quién está conectado ----------------------------------------------------


def test_cada_pantalla_deja_su_marca(admin, negocio):  # noqa: F811
    cocina = _enlazar(admin, negocio.ruc, "Monitor de cocina")
    r = admin.post(
        f"{BASE}/salon/presencia",
        json={"sede": SEDE, "pantalla": "cocina", "ticketera": True},
        headers=cocina,
    )
    assert r.status_code == 204

    (marca,) = admin.get(f"{BASE}/salon/presencia/{SEDE}", headers=cocina).json()

    assert (marca["pantalla"], marca["ticketera"]) == ("cocina", True)
    assert marca["visto"].endswith("-05:00"), "con la zona de Perú, para el navegador"
    assert len(marca["visto"].split(".")[1]) == len("123-05:00"), "milisegundos, no micro"


# --- dejar afuera -------------------------------------------------------------


def test_un_equipo_quitado_no_entra_mas(admin, negocio, sesion):  # noqa: F811
    equipo = _enlazar(admin, negocio.ruc)
    (fila,) = admin.get(f"{BASE}/maestro/negocios/{negocio.ruc}/equipos").json()["equipos"]
    assert fila["situacion"] == "enlazado"

    r = admin.delete(f"{BASE}/maestro/negocios/{negocio.ruc}/equipos/{fila['id']}")

    assert r.json()["equipo"]["situacion"] == "quitado"
    assert admin.get(f"{BASE}/salon/yo", headers=equipo).status_code == 401


def test_un_negocio_desactivado_deja_afuera_a_sus_equipos(admin, negocio, sesion):  # noqa: F811
    equipo = _enlazar(admin, negocio.ruc)
    negocio.activo = False
    sesion.commit()

    assert admin.get(f"{BASE}/salon/yo", headers=equipo).status_code == 401


def test_no_se_quita_el_equipo_de_otro_negocio(admin, negocio, otro_negocio):  # noqa: F811
    _enlazar(admin, otro_negocio.ruc)
    (ajeno,) = admin.get(f"{BASE}/maestro/negocios/{otro_negocio.ruc}/equipos").json()["equipos"]

    r = admin.delete(f"{BASE}/maestro/negocios/{negocio.ruc}/equipos/{ajeno['id']}")

    assert r.status_code == 404


def test_queda_registrado_quien_dio_el_codigo(admin, negocio, sesion):  # noqa: F811
    _codigo(admin, negocio.ruc, "Caja 2")

    acciones = [
        a.accion for a in sesion.scalars(select(Acceso).where(Acceso.negocio_id == negocio.id))
    ]

    assert "enlazar_equipo" in acciones


def test_un_contador_no_puede_dar_codigos(cliente_sin_llave, negocio, sesion):
    from app.core.usuarios import Rol, crear_usuario

    crear_usuario(
        sesion,
        correo="conta@minat.pe",
        nombre="Contador",
        contrasena="clave larga",
        rol=Rol.CONTADOR,
    )
    cliente_sin_llave.post(
        f"{BASE}/sesion", json={"correo": "conta@minat.pe", "contrasena": "clave larga"}
    )

    r = cliente_sin_llave.post(
        f"{BASE}/maestro/negocios/{negocio.ruc}/equipos", json={"nombre": "Tablet"}
    )

    assert r.status_code == 403
