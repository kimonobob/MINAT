"""Las cifras del contador: que sumen lo que deben y resten lo que deben.

Un tablero bonito con números malos es peor que no tener tablero: alguien
declara sobre eso. Por eso lo que más se prueba acá no es que pinte, sino
las tres reglas que hacen que la cifra sea correcta: las notas de crédito
restan, lo rechazado no es venta, y nadie ve los números de otro negocio.
"""

import datetime
from decimal import Decimal

import pytest

from app.negocios import contabilidad
from app.tributacion.domain.tiempo import fecha_emision_peru
from tests.test_maestro import BASE, admin, otro_negocio  # noqa: F401  (fixtures)
from tests.test_panel import HOY, guardar

# El endpoint calcula el periodo con la fecha real, no con la fija de las pruebas.
AHORA = fecha_emision_peru()

RECHAZADO = "rechazado"


# --- las reglas del cálculo ------------------------------------------------


def test_las_ventas_suman_los_comprobantes(sesion, negocio):
    guardar(sesion, negocio, 1, importe="118.00", fecha=HOY)
    guardar(sesion, negocio, 2, importe="82.00", fecha=HOY)

    t = contabilidad.totales(sesion, [negocio.id], HOY, HOY)

    assert Decimal(t["ventas"]) == Decimal("200.00")
    assert t["comprobantes"] == 2


def test_una_nota_de_credito_RESTA_de_las_ventas(sesion, negocio):
    """El error clásico: contar la NC como una venta más e inflar todo."""
    guardar(sesion, negocio, 1, importe="118.00", fecha=HOY)
    guardar(sesion, negocio, 1, tipo="07", serie="FC01", importe="18.00", fecha=HOY)

    t = contabilidad.totales(sesion, [negocio.id], HOY, HOY)

    assert Decimal(t["ventas"]) == Decimal("100.00")  # 118 - 18, no 136


def test_lo_rechazado_por_sunat_no_es_venta(sesion, negocio):
    """Un comprobante rechazado no existe para SUNAT: no puede sumar."""
    guardar(sesion, negocio, 1, importe="118.00", fecha=HOY)
    guardar(sesion, negocio, 2, importe="500.00", fecha=HOY, estado=RECHAZADO)

    t = contabilidad.totales(sesion, [negocio.id], HOY, HOY)

    assert Decimal(t["ventas"]) == Decimal("118.00")
    # Pero sí se reporta como problema, que es lo que hay que resolver.
    assert contabilidad.problemas(sesion, [negocio.id], HOY, HOY)["rechazados"] == 1


def test_el_ticket_promedio_no_cuenta_las_notas_de_credito(sesion, negocio):
    """Dividir entre documentos incluyendo NC daría un promedio falso."""
    guardar(sesion, negocio, 1, importe="100.00", fecha=HOY)
    guardar(sesion, negocio, 2, importe="200.00", fecha=HOY)
    guardar(sesion, negocio, 1, tipo="07", serie="FC01", importe="50.00", fecha=HOY)

    t = contabilidad.totales(sesion, [negocio.id], HOY, HOY)

    # Ventas netas 250 entre 2 documentos de venta = 125 (no entre 3).
    assert Decimal(t["ticket_promedio"]) == Decimal("125.00")


def test_la_serie_incluye_los_dias_en_cero(sesion, negocio):
    """Un día sin ventas es un dato, no un hueco que se salta."""
    ayer = HOY - datetime.timedelta(days=1)
    guardar(sesion, negocio, 1, importe="118.00", fecha=ayer)

    serie = contabilidad.serie_diaria(sesion, [negocio.id], ayer, HOY)

    assert len(serie) == 2
    assert Decimal(serie[0]["ventas"]) == Decimal("118.00")
    assert Decimal(serie[1]["ventas"]) == Decimal("0.00")  # hoy, sin ventas


def test_la_variacion_no_se_inventa_un_infinito(sesion, negocio):
    """Desde cero no hay porcentaje honesto que dar."""
    assert contabilidad._variacion("500.00", "0.00") is None
    v = contabilidad._variacion("1200.00", "1000.00")
    assert v["porcentaje"] == "20.0" and v["sube"] is True


def test_el_periodo_previo_es_del_mismo_largo(sesion):
    """Comparar un mes contra una semana no dice nada."""
    p = contabilidad.rango("semana", datetime.date(2026, 9, 7))

    assert (p.hasta - p.desde).days == (p.previo_hasta - p.previo_desde).days
    assert p.previo_hasta == p.desde - datetime.timedelta(days=1)


# --- lo que ve cada quien --------------------------------------------------


def test_minat_ve_la_suma_de_toda_la_cartera(admin, sesion, negocio, otro_negocio):  # noqa: F811
    guardar(sesion, negocio, 1, importe="100.00", fecha=AHORA)
    guardar(sesion, otro_negocio, 1, importe="200.00", fecha=AHORA)

    d = admin.get(f"{BASE}/contabilidad", params={"periodo": "hoy"}).json()

    assert Decimal(d["totales"]["ventas"]) == Decimal("300.00")
    # Y con el desglose de quién vendió cuánto.
    assert len(d["por_negocio"]) == 2


def test_el_negocio_solo_ve_sus_propios_numeros(cliente_sin_llave, sesion, negocio, otro_negocio):  # noqa: F811
    """Nada de mirar la caja del vecino, ni pidiéndolo a propósito."""
    from app.core.usuarios import Rol, crear_usuario

    clave = "cuatro dragones puno"
    crear_usuario(
        sesion,
        correo="chifa@correo.pe",
        nombre="Chifa",
        contrasena=clave,
        rol=Rol.NEGOCIO,
        negocio_id=negocio.id,
    )
    guardar(sesion, negocio, 1, importe="100.00", fecha=AHORA)
    guardar(sesion, otro_negocio, 1, importe="900.00", fecha=AHORA)
    cliente_sin_llave.post(
        "/api/v1/sesion", json={"correo": "chifa@correo.pe", "contrasena": clave}
    )

    d = cliente_sin_llave.get(f"{BASE}/contabilidad", params={"periodo": "hoy"}).json()

    assert Decimal(d["totales"]["ventas"]) == Decimal("100.00")  # no 1000
    assert "por_negocio" not in d  # ni siquiera sabe que hay otros
    assert d["es_de_minat"] is False


@pytest.mark.parametrize("periodo", ["hoy", "semana", "mes", "anio"])
def test_todos_los_periodos_responden(admin, sesion, negocio, periodo):  # noqa: F811
    r = admin.get(f"{BASE}/contabilidad", params={"periodo": periodo})
    assert r.status_code == 200
    assert r.json()["periodo"]["clave"] == periodo
