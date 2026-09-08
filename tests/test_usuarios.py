"""Entrar a MINAT: contraseñas, sesiones y hasta dónde llega cada quien.

Detrás de esta puerta están los certificados digitales de los clientes.
Quien tenga uno puede emitir a nombre de ese RUC, así que lo que se prueba
acá no es que el login «funcione» —eso es lo fácil— sino lo que tiene que
seguir siendo cierto el día que alguien lo intente en serio:

- la contraseña no está en la base,
- la sesión tampoco,
- el que prueba contraseñas se queda fuera,
- la pantalla de entrada no dice qué correos existen,
- y un rol no puede hacer lo que no le toca.
"""

import datetime

import pytest

from app.core import usuarios
from app.core.usuarios import (
    Permiso,
    Rol,
    SesionAbierta,
    Usuario,
    cifrar_contrasena,
    crear_usuario,
    verificar_contrasena,
)

BASE = "/api/v1/sesion"
CLAVE = "cuatro dragones puno"
OTRA = "chifa de la calle lima"


@pytest.fixture
def dueno(sesion):
    return crear_usuario(
        sesion, correo="eddy@minat.pe", nombre="Eddy Willy", contrasena=CLAVE, rol=Rol.DUENO
    )


@pytest.fixture
def contador(sesion):
    return crear_usuario(
        sesion, correo="conta@minat.pe", nombre="Contador", contrasena=OTRA, rol=Rol.CONTADOR
    )


def entrar(cliente, correo, contrasena=CLAVE):
    return cliente.post(f"{BASE}", json={"correo": correo, "contrasena": contrasena})


# --- la contraseña ---------------------------------------------------------


def test_la_contrasena_no_queda_en_la_base(sesion, dueno):
    """Ni ella ni nada de lo que se pueda deshacer."""
    guardado = sesion.get(Usuario, dueno.id).contrasena_hash

    assert CLAVE not in guardado
    assert guardado.startswith("scrypt$")
    assert verificar_contrasena(CLAVE, guardado)
    assert not verificar_contrasena(CLAVE + " ", guardado)


def test_dos_cuentas_con_la_misma_contrasena_no_se_parecen(sesion):
    """Cada una lleva su propia sal: si no, se ve quién comparte contraseña."""
    uno = cifrar_contrasena(CLAVE)
    otro = cifrar_contrasena(CLAVE)

    assert uno != otro


def test_el_hash_lleva_sus_parametros(sesion):
    """Para poder encarecerlo mañana sin invalidar las contraseñas de nadie."""
    partes = cifrar_contrasena(CLAVE).split("$")

    assert partes[0] == "scrypt"
    assert int(partes[1]) == usuarios.SCRYPT_N
    assert not usuarios.hay_que_recifrar(cifrar_contrasena(CLAVE))
    assert usuarios.hay_que_recifrar("scrypt$1024$8$1$c2Fs$Y2xhdmU=")


def test_una_contrasena_corta_no_pasa(sesion):
    with pytest.raises(usuarios.ErrorDeUsuario, match="caracteres"):
        crear_usuario(sesion, correo="x@y.pe", nombre="X", contrasena="corta")


# --- entrar ----------------------------------------------------------------


def test_entrar_deja_la_sesion_en_una_cookie_cerrada(cliente_sin_llave, dueno):
    respuesta = entrar(cliente_sin_llave, "eddy@minat.pe")

    assert respuesta.status_code == 200
    assert respuesta.json()["usuario"]["rol"] == "dueno"

    galleta = respuesta.cookies.get("minat_sesion")
    assert galleta, "sin cookie no hay sesión"
    puesta = respuesta.headers["set-cookie"].lower()
    assert "httponly" in puesta, "el JavaScript de la página no debe poder leerla"
    assert "samesite=strict" in puesta, "no puede viajar desde otro sitio"


def test_en_la_base_queda_la_huella_y_no_el_token(cliente_sin_llave, sesion, dueno):
    respuesta = entrar(cliente_sin_llave, "eddy@minat.pe")
    token = respuesta.cookies["minat_sesion"]

    filas = sesion.query(SesionAbierta).all()
    assert len(filas) == 1
    assert filas[0].huella != token
    assert token not in filas[0].huella


def test_yo_dice_quien_soy_y_hasta_donde_llego(cliente_sin_llave, dueno):
    entrar(cliente_sin_llave, "eddy@minat.pe")

    datos = cliente_sin_llave.get(f"{BASE}/yo").json()["usuario"]

    assert datos["nombre"] == "Eddy Willy"
    assert set(datos["permisos"]) == {p.value for p in Permiso}


def test_sin_sesion_no_se_sabe_quien_eres(cliente_sin_llave):
    assert cliente_sin_llave.get(f"{BASE}/yo").status_code == 401


def test_salir_corta_la_sesion_de_verdad(cliente_sin_llave, sesion, dueno):
    entrar(cliente_sin_llave, "eddy@minat.pe")
    cliente_sin_llave.delete(BASE)

    assert sesion.query(SesionAbierta).count() == 0
    assert cliente_sin_llave.get(f"{BASE}/yo").status_code == 401


# --- lo que no deja pasar --------------------------------------------------


def test_la_contrasena_mala_no_entra(cliente_sin_llave, dueno):
    assert entrar(cliente_sin_llave, "eddy@minat.pe", "otra cosa distinta").status_code == 401


def test_no_se_puede_averiguar_que_correos_existen(cliente_sin_llave, dueno):
    """El mismo mensaje para un correo que no existe y una contraseña mala.

    Distinguirlos convierte la pantalla de entrada en un buscador de
    clientes: se prueba una lista de correos y se ve cuáles responden
    distinto.
    """
    inventado = entrar(cliente_sin_llave, "nadie@minat.pe", "lo que sea")
    equivocada = entrar(cliente_sin_llave, "eddy@minat.pe", "lo que sea")

    assert inventado.status_code == equivocada.status_code == 401
    assert inventado.json()["detail"] == equivocada.json()["detail"]


def test_probar_contrasenas_traba_la_cuenta(cliente_sin_llave, sesion, dueno):
    """Sin esto, una contraseña de ocho letras se prueba entera en una tarde."""
    for _ in range(usuarios.INTENTOS_ANTES_DE_TRABAR):
        entrar(cliente_sin_llave, "eddy@minat.pe", "mal")

    # Y ahora ni con la buena.
    respuesta = entrar(cliente_sin_llave, "eddy@minat.pe")
    assert respuesta.status_code == 401
    assert "intentos fallidos" in respuesta.json()["detail"]


def test_entrar_bien_limpia_el_contador(cliente_sin_llave, sesion, dueno):
    entrar(cliente_sin_llave, "eddy@minat.pe", "mal")
    entrar(cliente_sin_llave, "eddy@minat.pe")

    assert sesion.get(Usuario, dueno.id).intentos_fallidos == 0


def test_una_cuenta_desactivada_no_entra(cliente_sin_llave, sesion, dueno):
    dueno.activo = False
    sesion.commit()

    assert entrar(cliente_sin_llave, "eddy@minat.pe").status_code == 401


def test_una_sesion_vencida_deja_de_valer(cliente_sin_llave, sesion, dueno):
    entrar(cliente_sin_llave, "eddy@minat.pe")
    fila = sesion.query(SesionAbierta).one()
    fila.expira_en = fila.creada_en - datetime.timedelta(minutes=1)
    sesion.commit()

    assert cliente_sin_llave.get(f"{BASE}/yo").status_code == 401
    assert sesion.query(SesionAbierta).count() == 0, "y se borra, no se queda ahí"


# --- los rangos ------------------------------------------------------------


def test_cada_rol_llega_hasta_donde_le_toca():
    assert usuarios.PERMISOS[Rol.DUENO] == frozenset(Permiso)
    assert Permiso.ADMINISTRAR not in usuarios.PERMISOS[Rol.OPERADOR]
    assert usuarios.PERMISOS[Rol.CONTADOR] == frozenset({Permiso.VER})


def test_un_contador_no_puede_crear_cuentas(cliente_sin_llave, contador):
    entrar(cliente_sin_llave, "conta@minat.pe", OTRA)

    respuesta = cliente_sin_llave.post(
        f"{BASE}/usuarios",
        json={"correo": "nuevo@minat.pe", "nombre": "Nuevo", "contrasena": "una frase larga"},
    )

    assert respuesta.status_code == 403
    assert "contador" in respuesta.json()["detail"]


def test_el_dueno_si_puede(cliente_sin_llave, dueno):
    entrar(cliente_sin_llave, "eddy@minat.pe")

    respuesta = cliente_sin_llave.post(
        f"{BASE}/usuarios",
        json={
            "correo": "milagros@minat.pe",
            "nombre": "Milagros",
            "contrasena": "otra frase larga",
            "rol": "operador",
        },
    )

    assert respuesta.status_code == 201
    assert respuesta.json()["usuario"]["rol"] == "operador"


def test_un_rol_corrupto_no_asciende_a_nadie(sesion, dueno):
    """Un dato roto tiene que caer al lado seguro, nunca al de más permisos."""
    dueno.rol = "superadministrador"
    sesion.commit()

    assert dueno.papel is Rol.CONTADOR
    assert not dueno.puede(Permiso.ADMINISTRAR)


# --- la consola ------------------------------------------------------------


def test_con_la_cuenta_se_entra_a_la_consola(cliente_sin_llave, dueno):
    """Sin llave de administración: la sesión basta."""
    entrar(cliente_sin_llave, "eddy@minat.pe")

    assert cliente_sin_llave.get("/api/v1/maestro/panorama").status_code == 200


def test_sin_cuenta_ni_llave_no_se_entra(cliente_sin_llave):
    respuesta = cliente_sin_llave.get("/api/v1/maestro/panorama")

    assert respuesta.status_code in (401, 503)


# --- cambiar la contraseña -------------------------------------------------


def test_cambiarla_pide_la_actual(cliente_sin_llave, dueno):
    """Una pantalla desatendida un minuto no puede ser una cuenta perdida."""
    entrar(cliente_sin_llave, "eddy@minat.pe")

    respuesta = cliente_sin_llave.post(
        f"{BASE}/contrasena", json={"actual": "no es esta", "nueva": "una frase nueva larga"}
    )

    assert respuesta.status_code == 401


def test_cambiarla_cierra_las_demas_sesiones(cliente_sin_llave, sesion, dueno):
    """Es el gesto que espera quien la cambia porque cree que alguien entró."""
    entrar(cliente_sin_llave, "eddy@minat.pe")
    # Otra sesión, como la de otro equipo.
    usuarios.ingresar(sesion, "eddy@minat.pe", CLAVE)
    assert sesion.query(SesionAbierta).count() == 2

    respuesta = cliente_sin_llave.post(
        f"{BASE}/contrasena", json={"actual": CLAVE, "nueva": "una frase nueva larga"}
    )

    assert respuesta.status_code == 200
    # Queda solo la de quien la cambió, reabierta para no echarlo.
    assert sesion.query(SesionAbierta).count() == 1
    assert cliente_sin_llave.get(f"{BASE}/yo").status_code == 200


def test_desactivar_a_alguien_le_cierra_las_sesiones(cliente_sin_llave, sesion, dueno, contador):
    """Desactivar sin cerrar sesiones no sirve: el que estaba dentro se queda."""
    usuarios.ingresar(sesion, "conta@minat.pe", OTRA)
    entrar(cliente_sin_llave, "eddy@minat.pe")

    respuesta = cliente_sin_llave.post(f"{BASE}/usuarios/{contador.id}/desactivar")

    assert respuesta.status_code == 200
    assert respuesta.json()["sesiones_cerradas"] == 1
    assert sesion.query(SesionAbierta).filter_by(usuario_id=contador.id).count() == 0


def test_nadie_se_desactiva_a_si_mismo(cliente_sin_llave, dueno):
    entrar(cliente_sin_llave, "eddy@minat.pe")

    respuesta = cliente_sin_llave.post(f"{BASE}/usuarios/{dueno.id}/desactivar")

    assert respuesta.status_code == 422


# --- el segundo factor -----------------------------------------------------


class Reloj:
    """Un reloj que se mueve cuando la prueba lo dice, no cuando quiere."""

    def __init__(self, epoca=1_900_000_000.0):
        self.epoca = epoca

    def paso(self):
        from app.core.dos_pasos import paso_actual

        return paso_actual(self.epoca)


def activar_2fa(cliente, sesion_bd, contrasena=CLAVE):
    """Enrola el 2FA como lo haría la pantalla, y devuelve el secreto."""
    from app.core import dos_pasos

    entrar(cliente, "eddy@minat.pe", contrasena)
    respuesta = cliente.post(f"{BASE}/dos-pasos", json={"contrasena": contrasena})
    assert respuesta.status_code == 200
    secreto = respuesta.json()["secreto"]
    codigo = dos_pasos.codigo_de(secreto, dos_pasos.paso_actual())
    assert cliente.post(f"{BASE}/dos-pasos/confirmar", json={"codigo": codigo}).status_code == 200
    return secreto


def test_el_codigo_es_el_del_estandar():
    """El vector de prueba del RFC 6238 (SHA-1, época 59): si esto pasa,
    Google Authenticator y compañía calculan lo mismo que nosotros."""
    import base64

    from app.core import dos_pasos

    secreto = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    assert dos_pasos.codigo_de(secreto, 59 // 30) == "287082"


def test_un_codigo_no_entra_dos_veces(sesion):
    """Visto por encima del hombro, no sirve ni dentro de su medio minuto."""
    from app.core import dos_pasos

    reloj = Reloj()
    secreto = dos_pasos.generar_secreto()
    codigo = dos_pasos.codigo_de(secreto, reloj.paso())

    primero = dos_pasos.verificar(secreto, codigo, ultimo_paso_usado=0, ahora=reloj.epoca)
    assert primero == reloj.paso()
    assert (
        dos_pasos.verificar(secreto, codigo, ultimo_paso_usado=primero, ahora=reloj.epoca) is None
    )


def test_se_tolera_el_paso_vecino_pero_no_mas(sesion):
    """Los relojes de un teléfono y un VPS nunca están perfectamente juntos."""
    from app.core import dos_pasos

    reloj = Reloj()
    secreto = dos_pasos.generar_secreto()

    anterior = dos_pasos.codigo_de(secreto, reloj.paso() - 1)
    lejano = dos_pasos.codigo_de(secreto, reloj.paso() - 5)

    assert dos_pasos.verificar(secreto, anterior, ahora=reloj.epoca) is not None
    assert dos_pasos.verificar(secreto, lejano, ahora=reloj.epoca) is None


def test_activarlo_exige_demostrar_que_el_telefono_lo_tiene(cliente_sin_llave, sesion, dueno):
    """Sin confirmación no protege nada: no existe el estado en el que la
    cuenta pide un código que ningún aparato puede dar."""
    entrar(cliente_sin_llave, "eddy@minat.pe")
    cliente_sin_llave.post(f"{BASE}/dos-pasos", json={"contrasena": CLAVE})

    malo = cliente_sin_llave.post(f"{BASE}/dos-pasos/confirmar", json={"codigo": "000000"})
    assert malo.status_code == 422

    recargado = sesion.get(Usuario, dueno.id)
    assert not recargado.totp_activo, "sin código válido, sigue apagado"


def test_enrolar_pide_la_contrasena_aunque_haya_sesion(cliente_sin_llave, dueno):
    """Una pantalla desatendida no puede terminar con el teléfono de OTRO
    enrolado en tu cuenta."""
    entrar(cliente_sin_llave, "eddy@minat.pe")

    respuesta = cliente_sin_llave.post(f"{BASE}/dos-pasos", json={"contrasena": "no es"})

    assert respuesta.status_code == 401


def test_con_2fa_la_contrasena_sola_ya_no_entra(cliente_sin_llave, sesion, dueno):
    from app.core import dos_pasos

    secreto = activar_2fa(cliente_sin_llave, sesion)
    cliente_sin_llave.delete(BASE)

    sin_codigo = entrar(cliente_sin_llave, "eddy@minat.pe")
    assert sin_codigo.status_code == 401
    assert sin_codigo.json()["detail"]["falta_codigo"] is True

    con_codigo = cliente_sin_llave.post(
        BASE,
        json={
            "correo": "eddy@minat.pe",
            "contrasena": CLAVE,
            "codigo": dos_pasos.codigo_de(secreto, dos_pasos.paso_actual() + 1),
        },
    )
    assert con_codigo.status_code == 200


def test_el_secreto_no_esta_en_claro_en_la_base(cliente_sin_llave, sesion, dueno, monkeypatch):
    """Con llave maestra puesta, la base sola no genera códigos."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", "una-llave-de-prueba")
    secreto = activar_2fa(cliente_sin_llave, sesion)

    guardado = sesion.get(Usuario, dueno.id).totp_secreto
    assert secreto not in guardado
    assert guardado.startswith("enc:v1:")


def test_probar_codigos_traba_la_cuenta(cliente_sin_llave, sesion, dueno):
    """Con la contraseña robada quedan un millón de códigos: que cueste."""
    activar_2fa(cliente_sin_llave, sesion)
    cliente_sin_llave.delete(BASE)

    for _ in range(usuarios.INTENTOS_ANTES_DE_TRABAR):
        cliente_sin_llave.post(
            BASE, json={"correo": "eddy@minat.pe", "contrasena": CLAVE, "codigo": "000000"}
        )

    respuesta = cliente_sin_llave.post(
        BASE, json={"correo": "eddy@minat.pe", "contrasena": CLAVE, "codigo": "000000"}
    )
    assert "intentos fallidos" in respuesta.json()["detail"]


def test_quitarlo_pide_contrasena_y_codigo_vigente(cliente_sin_llave, sesion, dueno):
    """Bajar una defensa cuesta las dos cosas. El teléfono perdido se
    resuelve en el servidor, no por la web."""
    from app.core import dos_pasos

    secreto = activar_2fa(cliente_sin_llave, sesion)

    a_medias = cliente_sin_llave.post(
        f"{BASE}/dos-pasos/quitar", json={"contrasena": CLAVE, "codigo": "000000"}
    )
    assert a_medias.status_code == 401

    bien = cliente_sin_llave.post(
        f"{BASE}/dos-pasos/quitar",
        json={
            "contrasena": CLAVE,
            "codigo": dos_pasos.codigo_de(secreto, dos_pasos.paso_actual() + 1),
        },
    )
    assert bien.status_code == 200
    assert sesion.get(Usuario, dueno.id).totp_secreto is None, "el secreto viejo no se reusa"
