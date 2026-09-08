"""Los secretos de los negocios, cifrados en reposo.

Esto existe por una decisión de arquitectura: alojar en un servidor los
certificados de varios contribuyentes. A partir de ahí, la base y la
carpeta de certificados dejan de ser "los datos de un local" y pasan a ser
la capacidad de firmar a nombre de veinte empresas.

Lo que se prueba acá es que un respaldo robado no alcance: que lo guardado
esté cifrado, que la llave no viva con los datos, y —lo que más se olvida—
que todo siga funcionando en la máquina de un local que no configuró nada.
"""

import pytest

from app.core import secretos
from app.core.config import settings
from app.core.secretos import (
    ErrorDeSecreto,
    cifrar,
    descifrar,
    esta_cifrado,
    generar_llave_maestra,
)
from app.negocios.modelos import Negocio

LLAVE = "TQTVE5wJbfhU7SbNMTdyYRVI2Fu4PA7glVW_jnnlD_M="
OTRA = "1pMzYlHBBn7FnkxUdd7GDcVOsuLpVsxIL0ba13H_ny8="


@pytest.fixture
def con_llave(monkeypatch):
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", LLAVE)


@pytest.fixture
def sin_llave(monkeypatch):
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", "")


# --- ida y vuelta ----------------------------------------------------------


def test_lo_cifrado_vuelve_igual(con_llave):
    assert descifrar(cifrar("clave-del-pfx")) == "clave-del-pfx"


def test_lo_cifrado_no_se_parece_al_original(con_llave):
    guardado = cifrar("clave-del-pfx")
    assert "clave-del-pfx" not in guardado
    assert esta_cifrado(guardado)


def test_dos_cifrados_del_mismo_valor_no_son_iguales(con_llave):
    """Si fueran iguales, ver la base diría qué negocios comparten clave."""
    assert cifrar("minat") != cifrar("minat")


def test_cifrar_dos_veces_no_cifra_dos_veces(con_llave):
    """El script de migración se puede correr las veces que haga falta."""
    una = cifrar("minat")
    assert cifrar(una) == una


@pytest.mark.parametrize("vacio", [None, ""])
def test_lo_vacio_se_deja_como_esta(con_llave, vacio):
    assert cifrar(vacio) == vacio
    assert descifrar(vacio) == vacio


# --- la llave --------------------------------------------------------------


def test_sin_la_llave_correcta_no_abre(con_llave, monkeypatch):
    """Un respaldo robado sin la llave del entorno no sirve de nada."""
    guardado = cifrar("clave-del-pfx")
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", OTRA)
    with pytest.raises(ErrorDeSecreto):
        descifrar(guardado)


def test_sin_llave_configurada_no_se_puede_abrir_lo_cifrado(con_llave, monkeypatch):
    guardado = cifrar("clave-del-pfx")
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", "")
    with pytest.raises(ErrorDeSecreto):
        descifrar(guardado)


def test_una_frase_cualquiera_sirve_como_llave(monkeypatch):
    """Es peor que una llave de verdad, pero es lo que alguien va a poner.

    Negarse a arrancar por una frase corta solo consigue que se deje todo
    en claro, que es peor.
    """
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", "el chifa de la esquina")
    assert descifrar(cifrar("minat")) == "minat"


def test_cada_llave_generada_es_distinta():
    assert generar_llave_maestra() != generar_llave_maestra()


# --- sin configurar nada: el caso del local suelto -------------------------


def test_sin_llave_maestra_todo_sigue_funcionando(sin_llave):
    """MINAT tiene que poder correr en la PC de un local sin configurar nada.

    Ahí el certificado ya está en la misma máquina que la base, así que
    cifrar la contraseña no protege de nada: quien tiene una tiene la otra.
    """
    assert cifrar("minat") == "minat"
    assert descifrar("minat") == "minat"
    assert secretos.hay_llave() is False


def test_lo_guardado_en_claro_de_antes_se_sigue_leyendo(con_llave):
    """Una base a medio migrar no puede dejar de emitir."""
    assert descifrar("minat") == "minat"


# --- el negocio ------------------------------------------------------------


def test_el_negocio_guarda_cifrado_y_devuelve_en_claro(sesion, negocio, con_llave):
    negocio.certificado_password = "clave-del-pfx"
    negocio.sunat_password = "clave-sol"
    sesion.commit()

    assert negocio.certificado_password == "clave-del-pfx"
    assert negocio.sunat_password == "clave-sol"
    # Lo que quedó en la columna, que es lo que vería un respaldo robado.
    assert esta_cifrado(negocio.certificado_password_cifrada)
    assert esta_cifrado(negocio.sunat_password_cifrada)


def test_la_columna_cruda_no_contiene_la_contrasena(sesion, negocio, con_llave):
    negocio.certificado_password = "clave-del-pfx"
    sesion.commit()

    fila = sesion.execute(
        Negocio.__table__.select().where(Negocio.__table__.c.id == negocio.id)
    ).one()
    crudo = " ".join(str(v) for v in fila)
    assert "clave-del-pfx" not in crudo


def test_el_negocio_firma_igual_con_la_contrasena_cifrada(
    cliente_api, negocio, sesion, tmp_path, monkeypatch, con_llave
):
    """La prueba que importa: cifrar no puede romper la emisión."""
    from tests.conftest import solicitud_boleta
    from tests.test_cdr import construir_cdr
    from tests.test_panel import _certificar, _sunat_responde

    _certificar(negocio, sesion, tmp_path)
    # _certificar asigna la contraseña por la propiedad, así que ya quedó cifrada.
    assert esta_cifrado(negocio.certificado_password_cifrada)

    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    respuesta = cliente_api.post("/api/v1/tributacion/enviar", json=solicitud_boleta())

    assert respuesta.status_code == 200
