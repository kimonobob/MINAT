"""Dar de alta un negocio: lo que se comprueba antes de aceptarlo.

Un alta mal hecha no falla en el alta. Falla el primer sábado, con el local
lleno, cuando SUNAT rechaza todo y nadie entiende por qué. Estas pruebas
fijan las tres comprobaciones que evitan ese día:

- que el RUC sea un RUC (dígito verificador incluido),
- que el certificado abra con la contraseña que dieron,
- y que el certificado sea **de ese contribuyente** — la que nadie hace y
  la que hace que SUNAT rechace absolutamente todo.

Y una regla sobre el orden: un alta que falla no puede dejar rastro. Ni un
negocio a medias en la base, ni un .pfx ajeno ocupando el nombre de ese RUC
en disco.
"""

import base64

import pytest

from app.negocios.accesos import Accion, accesos_de
from app.negocios.alta import ErrorDeAlta, revisar_certificado, validar_ruc
from app.negocios.modelos import Negocio
from app.negocios.servicio import autenticar
from tests.test_maestro import LLAVE_ADMIN, admin  # noqa: F401  (fixture)

BASE = "/api/v1/maestro/negocios"

# RUC real de SUNAT: sirve de referencia para que las pruebas no dependan
# de un número inventado que casualmente pase la verificación.
RUC_VALIDO = "20131312955"


# --- el RUC ----------------------------------------------------------------


@pytest.mark.parametrize("ruc", ["20131312955", "20100070970", "20100047218"])
def test_los_rucs_reales_pasan(ruc):
    assert validar_ruc(ruc) == ruc


def test_un_digito_cambiado_no_pasa():
    """Es el error de tipeo que se descubre con el primer rechazo de SUNAT."""
    with pytest.raises(ErrorDeAlta, match="no pasa la verificación"):
        validar_ruc("20131312956")


def test_once_digitos_no_bastan():
    with pytest.raises(ErrorDeAlta, match="no empieza como un RUC"):
        validar_ruc("30131312955")


@pytest.mark.parametrize("corto", ["2013131295", "", "123"])
def test_un_ruc_incompleto_no_pasa(corto):
    with pytest.raises(ErrorDeAlta, match="11 dígitos"):
        validar_ruc(corto)


def test_se_admite_con_guiones_y_espacios():
    """Quien copia de un documento pega lo que sea; eso se limpia, no se rechaza."""
    assert validar_ruc(" 20-131-312-955 ") == RUC_VALIDO


# --- el certificado --------------------------------------------------------


def _pfx(ruc: str, password: str = "x") -> str:
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    return base64.b64encode(crear_certificado_autofirmado(ruc=ruc, password=password)).decode()


def test_un_certificado_de_otro_ruc_se_rechaza():
    """La comprobación que nadie hace y la que más cuesta descubrir.

    Un .pfx ajeno se instala sin quejarse y hace que SUNAT rechace todo lo
    que emita ese negocio, sin decir que el problema es el certificado.
    """
    ajeno = _pfx("20100070970")
    with pytest.raises(ErrorDeAlta, match="no es del RUC"):
        revisar_certificado(ajeno, "x", RUC_VALIDO)


def test_la_contrasena_equivocada_se_dice_claro():
    with pytest.raises(ErrorDeAlta, match="contraseña"):
        revisar_certificado(_pfx(RUC_VALIDO), "otra", RUC_VALIDO)


def test_un_archivo_que_no_es_certificado_se_rechaza():
    basura = base64.b64encode(b"esto no es un pfx, es texto").decode()
    with pytest.raises(ErrorDeAlta):
        revisar_certificado(basura, "x", RUC_VALIDO)


def test_algo_que_no_es_base64_se_rechaza():
    with pytest.raises(ErrorDeAlta, match="base64"):
        revisar_certificado("%%%no es base64%%%", "x", RUC_VALIDO)


def test_el_certificado_correcto_dice_cuando_vence():
    """El titular es el nombre común y no tiene por qué llevar el RUC.

    El RUC vive en otro campo del sujeto —la unidad organizativa acá, el
    número de serie en otros emisores—, y por eso la comprobación mira el
    sujeto entero. Lo que importa no es dónde está, sino que esté.
    """
    revisado = revisar_certificado(_pfx(RUC_VALIDO), "x", RUC_VALIDO)
    assert revisado.titular
    assert revisado.dias_restantes > 0
    assert not revisado.vencido


# --- el alta por el panel --------------------------------------------------


def cuerpo(**cambios) -> dict:
    datos = {
        "ruc": RUC_VALIDO,
        "razon_social": "CHIFA NUEVO SAC",
        "nombre_comercial": "Chifa Nuevo",
        "direccion": "Jr. Puno 456",
        "ubigeo": "210101",
        "departamento": "Puno",
        "provincia": "Puno",
        "distrito": "Puno",
        "segmento": "restaurante",
        "tasa_igv": "10.50",
        "certificado_base64": _pfx(RUC_VALIDO),
        "certificado_password": "x",
    }
    datos.update(cambios)
    return datos


def test_el_alta_deja_al_negocio_listo_para_emitir(admin, sesion):  # noqa: F811
    respuesta = admin.post(BASE, json=cuerpo())

    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos["ruc"] == RUC_VALIDO
    assert datos["tasa_igv"] == "10.50"
    assert datos["certificado"]["titular"]
    assert datos["certificado"]["dias_restantes"] > 0

    nuevo = sesion.query(Negocio).filter_by(ruc=RUC_VALIDO).one()
    assert nuevo.certificado_ruta.endswith(f"{RUC_VALIDO}.pfx")
    assert nuevo.certificado_password == "x"
    assert nuevo.departamento == "PUNO", "el departamento se guarda como lo espera SUNAT"


def test_la_llave_se_entrega_una_sola_vez(admin, sesion):  # noqa: F811
    llave = admin.post(BASE, json=cuerpo()).json()["llave"]

    assert llave.startswith("minat_")
    assert autenticar(sesion, llave).ruc == RUC_VALIDO
    # Y no vuelve a aparecer en la ficha.
    ficha = admin.get(f"{BASE}/{RUC_VALIDO}").json()
    assert llave not in str(ficha)


def test_el_alta_queda_en_el_registro_de_accesos(admin, sesion):  # noqa: F811
    admin.post(BASE, json=cuerpo())

    negocio = sesion.query(Negocio).filter_by(ruc=RUC_VALIDO).one()
    fila = accesos_de(sesion, negocio)[0]
    assert fila.accion == Accion.ALTA.value
    assert "vence" in fila.detalle


def test_avisa_si_falta_la_clave_sol(admin):  # noqa: F811
    """En beta no hace falta; en producción sin ella no se emite."""
    avisos = admin.post(BASE, json=cuerpo()).json()["revisar"]
    assert any("clave SOL" in a for a in avisos)


# --- lo que el alta no deja pasar ------------------------------------------


def test_un_ruc_invalido_no_crea_nada(admin, sesion):  # noqa: F811
    respuesta = admin.post(BASE, json=cuerpo(ruc="20131312956"))

    assert respuesta.status_code == 422
    assert "verificación" in respuesta.json()["detail"]
    assert sesion.query(Negocio).filter_by(ruc="20131312956").count() == 0


def test_un_certificado_ajeno_no_crea_nada(admin, sesion):  # noqa: F811
    """Y lo importante: tampoco deja el .pfx escrito en disco."""
    from app.negocios.alta import carpeta_de_certificados

    destino = carpeta_de_certificados() / f"{RUC_VALIDO}.pfx"
    existia = destino.exists()

    respuesta = admin.post(BASE, json=cuerpo(certificado_base64=_pfx("20100070970")))

    assert respuesta.status_code == 422
    assert "no es del RUC" in respuesta.json()["detail"]
    assert sesion.query(Negocio).filter_by(ruc=RUC_VALIDO).count() == 0
    assert destino.exists() == existia, "no debe quedar un certificado huérfano"


def test_no_se_da_de_alta_dos_veces_el_mismo_ruc(admin, sesion):  # noqa: F811
    assert admin.post(BASE, json=cuerpo()).status_code == 201
    repetido = admin.post(BASE, json=cuerpo())

    assert repetido.status_code == 409
    assert sesion.query(Negocio).filter_by(ruc=RUC_VALIDO).count() == 1


def test_la_caja_de_un_negocio_no_puede_dar_de_alta_a_otro(cliente_api):
    assert cliente_api.post(BASE, json=cuerpo()).status_code == 401


def test_una_tasa_imposible_no_pasa(admin):  # noqa: F811
    assert admin.post(BASE, json=cuerpo(tasa_igv="0")).status_code == 422


def test_un_ubigeo_que_no_es_ubigeo_no_pasa(admin):  # noqa: F811
    assert admin.post(BASE, json=cuerpo(ubigeo="21")).status_code == 422
