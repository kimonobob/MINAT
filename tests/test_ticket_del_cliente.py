"""Personalizar el papel: qué se puede editar y qué no.

En un ticket hay dos clases de contenido y toda esta parte se apoya en no
confundirlas:

- **Lo que manda la ley** — la denominación, el RUC, la serie y el número,
  el detalle, el IGV, el importe en letras, el valor resumen y el QR. No se
  edita, y no porque sea difícil: un ticket sin QR o sin valor resumen deja
  de ser una representación válida del comprobante, y el negocio se queda
  sin poder acreditar lo que emitió.
- **Lo que es del negocio** — su logo, su teléfono, su sucursal, su
  despedida. Nada de eso tiene efecto tributario.

Por eso la plantilla solo sabe *agregar*: estas pruebas fijan que no exista
ninguna forma —ni por descuido— de apagar un campo obligatorio.

Y una que es física: el ancho del rollo. En 58 mm entran 32 caracteres y en
80 mm entran 48. Una frase más larga no se ve mal: se corta. Se comprueba al
guardar, que es cuando hay alguien que puede arreglarla, y no en medio del
servicio.
"""

import base64

import pytest

from app.negocios import ticket
from tests.test_maestro import LLAVE_ADMIN, admin, otro_negocio  # noqa: F401  (fixtures)

BASE = "/api/v1/maestro/negocios"

# Un PNG de 1x1 real: sirve de logo válido sin depender de ningún archivo.
PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def ruta(negocio) -> str:
    return f"{BASE}/{negocio.ruc}/ticket"


# --- lo de fábrica ---------------------------------------------------------


def test_un_negocio_sin_configurar_ya_imprime_bien(admin, negocio):  # noqa: F811
    """Que la personalización sea opcional es lo que evita un paso más antes de cobrar."""
    plantilla = admin.get(ruta(negocio)).json()["plantilla"]

    assert plantilla["ancho_mm"] == 80
    assert plantilla["columnas"] == 48
    assert plantilla["logo"] is None
    assert plantilla["pie"] == ["Gracias por su compra"]


# --- lo que sí se edita ----------------------------------------------------


def test_lo_del_negocio_se_guarda(admin, negocio):  # noqa: F811
    respuesta = admin.put(
        ruta(negocio),
        json={
            "ancho_mm": 58,
            "logo": PNG,
            "cabecera": ["Telf. 951 234 567", "Suc. Av. El Sol"],
            "pie": ["Gracias por su visita", "Libro de reclamaciones"],
        },
        headers={"X-Operador": "Eddy"},
    )

    assert respuesta.status_code == 200
    guardada = admin.get(ruta(negocio)).json()["plantilla"]
    assert guardada["ancho_mm"] == 58
    assert guardada["columnas"] == 32, "el rollo angosto entra menos texto"
    assert guardada["cabecera"] == ["Telf. 951 234 567", "Suc. Av. El Sol"]
    assert guardada["logo"].startswith("data:image/png;base64,")


def test_los_renglones_vacios_no_se_guardan(admin, negocio):  # noqa: F811
    """Un renglón en blanco es alguien que lo borró, no un espacio que quiera."""
    admin.put(ruta(negocio), json={"ancho_mm": 80, "pie": ["Gracias", "  ", ""]})

    assert admin.get(ruta(negocio)).json()["plantilla"]["pie"] == ["Gracias"]


def test_volver_al_de_fabrica(admin, negocio):  # noqa: F811
    admin.put(ruta(negocio), json={"ancho_mm": 58, "pie": ["algo raro"]})

    devuelta = admin.delete(ruta(negocio)).json()["plantilla"]

    assert devuelta["ancho_mm"] == 80
    assert devuelta["pie"] == ["Gracias por su compra"]


# --- lo que no deja pasar --------------------------------------------------


def test_una_linea_que_no_entra_en_el_papel_se_rechaza(admin, negocio):  # noqa: F811
    """Se dice ahora, con alguien mirando, y no con el local lleno."""
    respuesta = admin.put(
        ruta(negocio),
        json={"ancho_mm": 58, "pie": ["Gracias por su visita, vuelva pronto al mejor chifa"]},
    )

    assert respuesta.status_code == 422
    detalle = respuesta.json()["detail"]
    assert "32" in detalle and "cortaría" in detalle


def test_la_misma_linea_si_entra_en_el_papel_ancho(admin, negocio):  # noqa: F811
    """El error era del ancho, no del texto: en 80 mm la misma frase pasa."""
    frase = "Gracias por su visita, vuelva pronto"

    assert admin.put(ruta(negocio), json={"ancho_mm": 58, "pie": [frase]}).status_code == 422
    assert admin.put(ruta(negocio), json={"ancho_mm": 80, "pie": [frase]}).status_code == 200


def test_un_ancho_que_no_existe_no_pasa(admin, negocio):  # noqa: F811
    assert admin.put(ruta(negocio), json={"ancho_mm": 70, "pie": []}).status_code == 422


def test_un_ticket_de_medio_metro_no_lo_lee_nadie(admin, negocio):  # noqa: F811
    respuesta = admin.put(
        ruta(negocio), json={"ancho_mm": 80, "pie": [f"linea {n}" for n in range(9)]}
    )

    assert respuesta.status_code == 422
    assert "tope" in respuesta.json()["detail"]


def test_una_foto_no_es_un_logo(admin, negocio):  # noqa: F811
    """Una térmica imprime a una tinta y unos centímetros: con 64 KB sobra."""
    gorda = "data:image/png;base64," + base64.b64encode(b"\0" * 90_000).decode()

    respuesta = admin.put(ruta(negocio), json={"ancho_mm": 80, "logo": gorda})

    assert respuesta.status_code == 422
    assert "KB" in respuesta.json()["detail"]


def test_el_logo_tiene_que_ser_una_imagen(admin, negocio):  # noqa: F811
    respuesta = admin.put(
        ruta(negocio), json={"ancho_mm": 80, "logo": "https://ejemplo.test/logo.png"}
    )

    assert respuesta.status_code == 422
    assert "imagen" in respuesta.json()["detail"]


def test_los_caracteres_que_la_ticketera_no_imprime_se_quitan(negocio):
    """Salen como basura en el papel, y eso se descubre imprimiendo."""
    limpia = ticket.revisar(ticket.Plantilla(ancho_mm=80, pie=["Gracias\x00\x07 por venir"]))

    assert limpia.pie == ["Gracias por venir"]


def test_no_hay_forma_de_apagar_lo_que_exige_sunat(admin, negocio):  # noqa: F811
    """La plantilla solo agrega. Un campo obligatorio no tiene interruptor.

    Es la propiedad que sostiene todo esto: mientras no exista el campo, no
    hay descuido ni cliente insistente que pueda dejar un ticket sin QR.
    """
    for invento in ("mostrar_qr", "mostrar_igv", "mostrar_ruc", "denominacion", "mostrar_total"):
        respuesta = admin.put(ruta(negocio), json={"ancho_mm": 80, invento: False})
        assert respuesta.status_code == 422, f"{invento} no debería existir"


# --- quién puede tocarla ---------------------------------------------------


def test_la_caja_no_cambia_su_propio_ticket(cliente_api, negocio):
    """Igual que la tasa de IGV: lo configura MINAT, no quien cobra."""
    assert cliente_api.put(ruta(negocio), json={"ancho_mm": 58}).status_code == 401


def test_cada_negocio_tiene_el_suyo(admin, negocio, otro_negocio):  # noqa: F811
    admin.put(ruta(negocio), json={"ancho_mm": 58, "pie": ["Chifa"]})

    assert admin.get(ruta(otro_negocio)).json()["plantilla"]["ancho_mm"] == 80


# --- la caja la recibe -----------------------------------------------------


def test_la_caja_recibe_la_plantilla_al_abrir(admin, cliente_api, negocio):  # noqa: F811
    """Para que la vista previa se vea como el papel desde antes de emitir."""
    admin.put(ruta(negocio), json={"ancho_mm": 58, "pie": ["Gracias"]})

    datos = cliente_api.get("/api/v1/panel/series").json()

    assert datos["plantilla"]["ancho_mm"] == 58
    assert datos["plantilla"]["pie"] == ["Gracias"]


def test_el_ticket_emitido_viaja_con_su_plantilla(admin, cliente_api, sesion, negocio):  # noqa: F811
    """Cualquier caja —la de MINAT o un sistema propio— imprime igual."""
    from tests.test_panel import guardar

    admin.put(ruta(negocio), json={"ancho_mm": 80, "pie": ["Vuelva pronto"]})
    guardar(sesion, negocio, 1)

    papel = cliente_api.get("/api/v1/panel/comprobantes/B001-1/ticket").json()

    assert papel["plantilla"]["pie"] == ["Vuelva pronto"]
    # Y lo que manda la ley sigue viniendo entero, al lado.
    assert papel["denominacion"]
    assert papel["leyenda"]
    assert "qr" in papel


@pytest.mark.parametrize("ancho,columnas", [(58, 32), (80, 48)])
def test_cuantos_caracteres_entran_en_cada_rollo(ancho, columnas):
    assert ticket.COLUMNAS_POR_ANCHO[ancho] == columnas


# --- la venta de muestra de la vista previa --------------------------------


def test_la_muestra_usa_la_tasa_real_del_negocio(admin, sesion, negocio):  # noqa: F811
    """Un chifa al 10,50% tiene que ver 10,50% en su papel.

    Una vista previa que miente sobre el IGV no sirve para revisar nada, y
    el desglose sale del mismo redondeo que usa el motor: se calcula en el
    servidor y no en la pantalla, para que no haya dos sitios haciendo
    cuentas de IGV que puedan separarse.
    """
    from decimal import Decimal

    negocio.tasa_igv = Decimal("10.50")
    sesion.commit()

    muestra = admin.get(ruta(negocio)).json()["muestra"]

    assert muestra["tasa_igv"] == "10.50"
    assert muestra["total"] == "46.00"
    assert muestra["gravado"] == "41.63"
    assert muestra["igv"] == "4.37"
    assert Decimal(muestra["gravado"]) + Decimal(muestra["igv"]) == Decimal("46.00")


def test_la_muestra_trae_un_qr_de_verdad(admin, negocio):  # noqa: F811
    """Antes era un cuadro a cuadros dibujado con CSS.

    Y eso escondía justo lo que hay que mirar en esta pantalla: cuánto
    ocupa el QR en un rollo de 58 mm.
    """
    import base64

    muestra = admin.get(ruta(negocio)).json()["muestra"]

    assert muestra["qr"].startswith("data:image/svg+xml;base64,")
    svg = base64.b64decode(muestra["qr"].split(",", 1)[1]).decode()
    assert "<svg" in svg
    # Un QR de verdad: el SVG lleva el trazado de los módulos, no un cuadro.
    assert "<path" in svg
    assert len(svg) > 1000, "un QR con los diez campos de SUNAT no cabe en menos"


def test_el_qr_de_muestra_no_se_puede_confundir_con_una_venta(admin, negocio):  # noqa: F811
    """Se puede escanear —sale texto— y SUNAT dirá que no existe. Eso está bien.

    Lo que no puede pasar es que parezca un comprobante emitido: por eso el
    valor resumen dice lo que es y la pantalla lo avisa.
    """
    muestra = admin.get(ruta(negocio)).json()["muestra"]

    assert "MUESTRA" in muestra["aviso"].upper() or "ejemplo" in muestra["aviso"]
    assert muestra["letras"]
