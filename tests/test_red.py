"""La dirección para conectar los equipos del local.

MINAT es el centro de un ecosistema en la red del local: una máquina lo
corre y el mozo, la cocina y la caja lo abren por wifi. Para eso todos
escriben la misma IP, y esa IP la descubre MINAT solo. Acá se fija que el
endpoint que la reparte diga la verdad y no filtre nada que no deba.
"""

from app.core import red


def test_arma_las_direcciones_del_local():
    d = red.direcciones(8000, red_local=True, puerto_red=8443)

    assert d["puerto"] == 8000
    assert d["este_equipo"] == "http://127.0.0.1:8000"
    # La IP de red puede o no existir según dónde corran las pruebas; lo que
    # no puede es contradecirse consigo misma. A la red se entra por HTTPS.
    if d["hay_red"]:
        assert d["ip_red"] and not d["ip_red"].startswith("127.")
        assert d["la_red"] == f"https://{d['ip_red']}:8443"
    else:
        assert d["ip_red"] is None and d["la_red"] is None


def test_sin_la_red_del_local_no_se_reparte_una_direccion_de_red():
    """Antes se daba http://IP:puerto aunque nadie escuchara ahí."""
    assert red.direcciones(8000, red_local=False)["la_red"] is None


def test_la_ip_de_red_nunca_es_loopback():
    """Devolver 127.0.0.1 como «la de la red» mandaría a cada tablet a sí
    misma. Mejor None —«no hay red»— que una dirección que no sirve."""
    ip = red.ip_de_la_red()
    assert ip is None or not ip.startswith("127.")


def test_el_endpoint_reparte_los_enlaces_sin_pedir_llave(cliente_sin_llave):
    """Lo consume la app de escritorio para mostrar «conéctate acá». No hay
    secreto en una IP de red —cualquiera en el wifi ya la ve— así que es
    abierto a propósito; si pidiera sesión, no serviría para su único uso."""
    respuesta = cliente_sin_llave.get("/api/v1/red")

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert set(cuerpo["enlaces"]) == {"consola", "caja", "local"}
    assert cuerpo["enlaces"]["caja"].endswith("/caja/")


def test_no_devuelve_nada_sensible(cliente_sin_llave):
    """Una IP y unos enlaces, nada más: ni llaves, ni rucs, ni rutas de disco."""
    texto = cliente_sin_llave.get("/api/v1/red").text.lower()

    for prohibido in ("minat_", "password", "contrase", "storage", "certif", "llave"):
        assert prohibido not in texto
