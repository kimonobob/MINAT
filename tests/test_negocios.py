"""Identidad del negocio y numeración.

Lo que se prueba aquí es lo que impide los dos accidentes más caros de un
sistema multiempresa: que un negocio emita a nombre de otro, y que dos cajas
usen el mismo correlativo.
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.negocios.modelos import CORRELATIVO_MAXIMO, Negocio, Segmento, huella
from app.negocios.servicio import (
    ErrorDeNegocio,
    SerieAgotada,
    autenticar,
    crear_negocio,
    fijar_correlativo,
    reservar_correlativo,
    ultimo_correlativo,
)
from app.tributacion.domain.enums import TipoComprobante

DATOS_MINIMOS = {
    "razon_social": "CHIFA CUATRO DRAGONES SAC",
    "direccion": "Jr. Lima 123",
    "ubigeo": "210101",
    "departamento": "PUNO",
    "provincia": "PUNO",
    "distrito": "PUNO",
}


def alta(sesion, ruc="20123456789", **cambios):
    return crear_negocio(sesion, ruc=ruc, **{**DATOS_MINIMOS, **cambios})


# --- alta y llaves ---------------------------------------------------------


def test_el_alta_devuelve_una_llave_utilizable(sesion):
    creado = alta(sesion)
    assert creado.llave.startswith("minat_")
    assert autenticar(sesion, creado.llave).id == creado.negocio.id


def test_la_llave_en_claro_no_se_guarda(sesion):
    """Si alguien lee la tabla, no debe salir con llaves usables."""
    creado = alta(sesion)
    guardado = sesion.get(Negocio, creado.negocio.id)
    assert guardado.llave_huella != creado.llave
    assert guardado.llave_huella == huella(creado.llave)
    assert creado.llave not in str(guardado.__dict__)


def test_dos_negocios_reciben_llaves_distintas(sesion):
    primera = alta(sesion, ruc="20123456789").llave
    segunda = alta(sesion, ruc="20987654321").llave
    assert primera != segunda


def test_no_se_repite_el_ruc(sesion):
    alta(sesion)
    with pytest.raises(ErrorDeNegocio, match="Ya existe"):
        alta(sesion)


def test_el_segmento_por_defecto_es_restaurante(sesion):
    assert alta(sesion).negocio.segmento == Segmento.RESTAURANTE.value


def test_el_segmento_se_puede_elegir(sesion):
    creado = alta(sesion, segmento=Segmento.BODEGA)
    assert creado.negocio.segmento == "bodega"


# --- autenticación ---------------------------------------------------------


def test_una_llave_inventada_no_entra(sesion):
    alta(sesion)
    with pytest.raises(ErrorDeNegocio, match="inválida"):
        autenticar(sesion, "minat_esto_no_existe")


@pytest.mark.parametrize("llave", ["", "   ", None])
def test_sin_llave_no_se_autentica(sesion, llave):
    with pytest.raises(ErrorDeNegocio, match="Falta la llave"):
        autenticar(sesion, llave)


def test_un_negocio_desactivado_no_puede_emitir(sesion):
    creado = alta(sesion)
    creado.negocio.activo = False
    sesion.commit()
    with pytest.raises(ErrorDeNegocio, match="desactivado"):
        autenticar(sesion, creado.llave)


def test_el_emisor_sale_del_negocio(sesion):
    """El RUC del comprobante nunca lo elige quien llama."""
    negocio = alta(sesion).negocio
    emisor = negocio.como_emisor()
    assert emisor.ruc == "20123456789"
    assert emisor.razon_social == "CHIFA CUATRO DRAGONES SAC"


# --- correlativos ----------------------------------------------------------


def test_la_numeracion_empieza_en_uno(sesion):
    negocio = alta(sesion).negocio
    assert reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") == 1


def test_la_numeracion_avanza_de_uno_en_uno(sesion):
    negocio = alta(sesion).negocio
    numeros = [
        reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") for _ in range(5)
    ]
    assert numeros == [1, 2, 3, 4, 5]


def test_cada_serie_lleva_su_propia_cuenta(sesion):
    negocio = alta(sesion).negocio
    reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")
    reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")
    assert reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B002") == 1
    assert reservar_correlativo(sesion, negocio, TipoComprobante.FACTURA, "F001") == 1


def test_dos_negocios_no_se_pisan_la_numeracion(sesion):
    """El chifa y la bodega pueden tener ambos la B001-1."""
    chifa = alta(sesion, ruc="20123456789").negocio
    bodega = alta(sesion, ruc="20987654321").negocio
    reservar_correlativo(sesion, chifa, TipoComprobante.BOLETA, "B001")
    reservar_correlativo(sesion, chifa, TipoComprobante.BOLETA, "B001")
    assert reservar_correlativo(sesion, bodega, TipoComprobante.BOLETA, "B001") == 1
    assert ultimo_correlativo(sesion, chifa, TipoComprobante.BOLETA, "B001") == 2


def test_la_serie_debe_corresponder_al_tipo(sesion):
    negocio = alta(sesion).negocio
    with pytest.raises(ValueError):
        reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "F001")


def test_una_serie_sin_usar_esta_en_cero(sesion):
    negocio = alta(sesion).negocio
    assert ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") == 0


def test_la_serie_se_agota_en_el_maximo_de_sunat(sesion):
    negocio = alta(sesion).negocio
    fijar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001", CORRELATIVO_MAXIMO)
    with pytest.raises(SerieAgotada, match="Abre una serie nueva"):
        reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")


def test_se_puede_continuar_la_numeracion_de_otro_proveedor(sesion):
    """Migrar desde otro sistema: allá quedó en 247, aquí sigue en 248."""
    negocio = alta(sesion).negocio
    fijar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001", 247)
    assert reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") == 248


# --- dos cajas a la vez ----------------------------------------------------


def test_dos_cajas_simultaneas_nunca_reciben_el_mismo_numero(tmp_path):
    """El accidente que rompe cualquier implementación ingenua.

    Veinte peticiones en paralelo sobre la misma serie deben producir veinte
    números distintos y consecutivos. Un `leer, sumar uno, guardar` falla
    aquí; el UPDATE atómico no.
    """
    motor = create_engine(
        f"sqlite:///{tmp_path / 'concurrencia.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=motor)
    Fabrica = sessionmaker(bind=motor, autoflush=False, expire_on_commit=False)

    principal = Fabrica()
    negocio_id = crear_negocio(principal, ruc="20123456789", **DATOS_MINIMOS).negocio.id
    principal.close()

    def cobrar(_):
        sesion = Fabrica()
        try:
            negocio = sesion.get(Negocio, negocio_id)
            return reservar_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")
        finally:
            sesion.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        numeros = list(pool.map(cobrar, range(20)))

    motor.dispose()
    assert len(set(numeros)) == 20, f"correlativos duplicados: {sorted(numeros)}"
    assert sorted(numeros) == list(range(1, 21))
