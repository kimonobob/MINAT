"""Restaurar un local desde su respaldo, y seguir emitiendo donde iba.

El montaje imita al de un local de verdad: una carpeta de datos con rutas
relativas a ella, un certificado cargado como lo carga el alta, emisiones
por la API y una carpeta de respaldo aparte. Se restaura en otra carpeta y
desde ahí se vuelve a emitir.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core import respaldo
from app.core.config import settings
from app.core.restauracion import ErrorDeRestauracion, restaurar
from tests.conftest import solicitud_boleta
from tests.test_cdr import construir_cdr
from tests.test_panel import _sunat_responde

ENVIAR = "/api/v1/tributacion/enviar"
CLAVE_DEL_CERTIFICADO = "clave-del-certificado-de-prueba"


@pytest.fixture
def local(tmp_path, monkeypatch, sesion, negocio):
    """La carpeta de datos del local, con el certificado cargado como en el alta."""
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    carpeta = tmp_path / "local"
    carpeta.mkdir()
    monkeypatch.chdir(carpeta)
    monkeypatch.setattr(settings, "MINAT_ALMACEN", "storage")
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", str(tmp_path / "respaldo"))
    monkeypatch.setattr(
        respaldo, "_estado", {"al_dia": None, "ultima_foto": None, "error": None, "error_en": None}
    )

    certificado = Path("storage/certificates") / f"{negocio.ruc}.pfx"
    certificado.parent.mkdir(parents=True)
    certificado.write_bytes(
        crear_certificado_autofirmado(ruc=negocio.ruc, password=CLAVE_DEL_CERTIFICADO)
    )
    negocio.certificado_ruta = certificado.as_posix()
    negocio.certificado_password = CLAVE_DEL_CERTIFICADO
    sesion.commit()
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    return carpeta


def _numero(respuesta) -> int:
    """El número que se le dio, leído del nombre del XML: RUC-03-B001-00000003.xml."""
    assert respuesta.status_code == 200, respuesta.text
    return int(Path(respuesta.json()["archivo"]).stem.rsplit("-", 1)[1])


def _emitir(cliente, cuantas: int) -> list[int]:
    return [_numero(cliente.post(ENVIAR, json=solicitud_boleta())) for _ in range(cuantas)]


def _foto(tmp_path) -> respaldo.Foto:
    return respaldo.tomar("manual", base=tmp_path / "prueba.db")


@pytest.fixture
def emitir_en_la_restaurada(monkeypatch, negocio_y_llave):
    """Emite en la instalación restaurada, con la llave de siempre de la caja."""
    from fastapi.testclient import TestClient

    from app.core.database import obtener_sesion
    from app.main import app

    def emitir(carpeta: Path) -> int:
        monkeypatch.chdir(carpeta)
        motor = create_engine(f"sqlite:///{(carpeta / 'data' / 'minat.db').as_posix()}")
        fabrica = sessionmaker(bind=motor, autoflush=False, expire_on_commit=False)
        sesion = fabrica()
        app.dependency_overrides[obtener_sesion] = lambda: sesion
        try:
            cliente = TestClient(app)
            cliente.headers.update({"Authorization": f"Bearer {negocio_y_llave[1]}"})
            return _numero(cliente.post(ENVIAR, json=solicitud_boleta()))
        finally:
            app.dependency_overrides.clear()
            sesion.close()
            motor.dispose()

    return emitir


def test_restaurar_trae_todo_y_se_sigue_emitiendo_donde_iba(
    local, tmp_path, cliente_api, emitir_en_la_restaurada
):
    _emitir(cliente_api, 2)
    _foto(tmp_path)
    destino = tmp_path / "pc-nueva" / "MINAT-datos"

    informe = restaurar(tmp_path / "respaldo", destino)

    assert informe.lista_para_emitir, informe.revision.problemas
    assert informe.revision.problemas == []
    assert informe.revision.avisos == []
    assert informe.revision.conteos["comprobantes"] == 2
    assert informe.archivos == {"xml": 2, "cdr": 2, "certificates": 1}
    assert informe.correlativos_adelantados == []
    assert informe.revision.secretos == {"cifrados": 2, "abren": 2, "no_abren": [], "en_claro": 0}
    (certificado,) = informe.revision.certificados
    assert certificado["estado"] == "abre"
    assert list(destino.glob("restauracion-*.json"))

    assert emitir_en_la_restaurada(destino) == 3
    xml = destino / "storage" / "xml" / "20123456789"
    assert (xml / "20123456789-03-B001-00000003.xml").exists()


def test_lo_emitido_despues_de_la_foto_no_se_vuelve_a_numerar(
    local, tmp_path, cliente_api, emitir_en_la_restaurada
):
    """La foto es de las 2 y el disco se quemó a las 4: el espejo tiene las de las 3."""
    _emitir(cliente_api, 2)
    _foto(tmp_path)
    _emitir(cliente_api, 2)

    destino = tmp_path / "pc-nueva"
    informe = restaurar(tmp_path / "respaldo", destino)

    assert informe.correlativos_adelantados == [
        {"ruc": "20123456789", "tipo": "03", "serie": "B001", "antes": 2, "ahora": 4}
    ]
    assert informe.lista_para_emitir
    sin_registro = [h for h in informe.revision.hallazgos if h["tipo"] == "xml_sin_registro"]
    assert [h["comprobante"] for h in sin_registro] == ["03-B001-00000003", "03-B001-00000004"]
    assert "tiene constancia" in sin_registro[0]["detalle"]

    assert emitir_en_la_restaurada(destino) == 5


def test_una_foto_cifrada_no_se_abre_con_otra_llave_maestra(
    local, tmp_path, cliente_api, monkeypatch
):
    """MIN-05: la foto va cifrada. Sin la llave del local no se abre, y lo dice."""
    from cryptography.fernet import Fernet

    _emitir(cliente_api, 1)
    _foto(tmp_path)
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", Fernet.generate_key().decode())

    with pytest.raises(ErrorDeRestauracion, match="otra llave maestra"):
        restaurar(tmp_path / "respaldo", tmp_path / "pc-nueva")
    assert not (tmp_path / "pc-nueva" / "data" / "minat.db").exists()


def test_sin_cifrar_y_sin_la_llave_de_antes_no_queda_lista(
    local, tmp_path, cliente_api, monkeypatch
):
    """Con la foto sin cifrar se restaura, pero sin la llave no firma, y lo dice."""
    from cryptography.fernet import Fernet

    monkeypatch.setattr(settings, "MINAT_RESPALDO_CIFRADO", False)
    _emitir(cliente_api, 1)
    _foto(tmp_path)
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", Fernet.generate_key().decode())

    informe = restaurar(tmp_path / "respaldo", tmp_path / "pc-nueva")

    assert not informe.lista_para_emitir
    assert informe.revision.secretos["no_abren"] == [
        "llave de acceso de la caja de 20123456789",
        "contraseña del certificado de 20123456789",
    ]
    (certificado,) = informe.revision.certificados
    assert certificado["estado"] == "su contraseña no abre con la llave maestra"
    texto = json.dumps(informe.como_dict(), ensure_ascii=False)
    assert CLAVE_DEL_CERTIFICADO not in texto


def test_no_escribe_encima_de_una_instalacion_con_datos(local, tmp_path, cliente_api):
    _emitir(cliente_api, 1)
    _foto(tmp_path)
    destino = tmp_path / "pc-nueva"
    restaurar(tmp_path / "respaldo", destino)
    (destino / "data" / "marca.txt").write_text("estaba antes", encoding="utf-8")

    with pytest.raises(ErrorDeRestauracion, match="ya tiene datos"):
        restaurar(tmp_path / "respaldo", destino)
    assert (destino / "data" / "marca.txt").exists()

    informe = restaurar(tmp_path / "respaldo", destino, reemplazar=True)

    apartado = Path(informe.apartado)
    assert (apartado / "data" / "marca.txt").read_text(encoding="utf-8") == "estaba antes"
    assert (apartado / "storage" / "xml").is_dir()
    assert not (destino / "data" / "marca.txt").exists()
    assert informe.lista_para_emitir


def test_una_foto_danada_no_se_restaura(local, tmp_path, cliente_api):
    _emitir(cliente_api, 1)
    foto = _foto(tmp_path)
    foto.archivo.write_bytes(foto.archivo.read_bytes() + b"basura")
    destino = tmp_path / "pc-nueva"

    with pytest.raises(ErrorDeRestauracion, match="no coincide con su manifiesto"):
        restaurar(tmp_path / "respaldo", destino)
    assert not destino.exists()


def test_sin_foto_de_la_base_no_hay_restauracion(local, tmp_path, cliente_api):
    """Los XML solos no alcanzan: no traen la numeración ni los negocios."""
    _emitir(cliente_api, 1)

    with pytest.raises(ErrorDeRestauracion, match="No hay ninguna foto"):
        restaurar(tmp_path / "respaldo", tmp_path / "pc-nueva")


def test_se_puede_elegir_una_foto_anterior(local, tmp_path, cliente_api):
    _emitir(cliente_api, 1)
    primera = _foto(tmp_path)
    _emitir(cliente_api, 1)
    _foto(tmp_path)

    informe = restaurar(tmp_path / "respaldo", tmp_path / "pc-nueva", foto=primera.nombre)

    assert informe.foto["nombre"] == primera.nombre
    assert informe.revision.conteos["comprobantes"] == 1
    assert informe.correlativos_adelantados[0]["ahora"] == 2

    with pytest.raises(ErrorDeRestauracion, match="No está la foto"):
        restaurar(tmp_path / "respaldo", tmp_path / "otra", foto="minat-19990101-000000")


def test_un_certificado_que_no_volvio_se_dice(local, tmp_path, cliente_api, negocio):
    _emitir(cliente_api, 1)
    _foto(tmp_path)
    (tmp_path / "respaldo" / "storage" / "certificates" / f"{negocio.ruc}.pfx").unlink()

    informe = restaurar(tmp_path / "respaldo", tmp_path / "pc-nueva")

    assert informe.revision.problemas == ["certificado de 20123456789: falta el archivo"]


# --- el ensayo completo ------------------------------------------------------


@pytest.fixture
def ensayo(local, tmp_path, monkeypatch):
    """El script del ensayo, apuntado a la base de la prueba y no a la del proyecto."""
    from scripts import ensayo_restauracion

    motor = create_engine(f"sqlite:///{(tmp_path / 'prueba.db').as_posix()}")
    monkeypatch.setattr(
        ensayo_restauracion, "SesionLocal", sessionmaker(bind=motor, expire_on_commit=False)
    )
    monkeypatch.setattr(ensayo_restauracion, "crear_tablas", lambda: None)
    monkeypatch.setattr(
        settings, "DATABASE_URL", f"sqlite:///{(tmp_path / 'prueba.db').as_posix()}"
    )
    yield ensayo_restauracion
    motor.dispose()


def _evidencia(local: Path) -> dict:
    (archivo,) = (local / "data" / "archivo" / "ensayos").glob("restauracion-*.json")
    return json.loads(archivo.read_text(encoding="utf-8"))


def test_el_ensayo_restaura_arranca_y_compara(ensayo, local, cliente_api):
    _emitir(cliente_api, 2)

    assert ensayo.main([]) == 0

    evidencia = _evidencia(local)
    assert evidencia["comparacion"]["fiel"] is True
    assert evidencia["comparacion"]["limpia"] is True
    assert evidencia["arranque"] == {"raiz": 200, "version": settings.APP_VERSION, "salud": 200}
    assert evidencia["llaves"] == [
        {
            "ruc": "20123456789",
            "activo": True,
            "estado": "entra con su llave y calcula una venta",
            "ok": True,
        }
    ]
    assert evidencia["restaurada"]["comprobantes"] == 2
    assert evidencia["comparacion"]["archivos"] == {"xml": 2, "cdr": 2, "certificados": 1}
    assert not Path(evidencia["carpeta_restaurada"]).exists()
    texto = json.dumps(evidencia, ensure_ascii=False)
    assert CLAVE_DEL_CERTIFICADO not in texto


def test_el_ensayo_dice_cuando_el_respaldo_perdio_algo(ensayo, local, tmp_path, cliente_api):
    _emitir(cliente_api, 2)
    respaldo.tomar("manual", base=tmp_path / "prueba.db")
    perdido = next((tmp_path / "respaldo" / "storage" / "cdr").rglob("*.zip"))
    perdido.unlink()

    assert ensayo.main(["--sin-foto-nueva"]) == 2

    fallas = _evidencia(local)["comparacion"]["fallas"]
    assert any(f.startswith("No volvió: cdr/") for f in fallas)


def _xmls(sesion) -> list[Path]:
    """Los XML emitidos, en orden: rutas relativas a la carpeta del local."""
    from app.negocios.comprobantes import ComprobanteEmitido

    filas = sesion.scalars(select(ComprobanteEmitido).order_by(ComprobanteEmitido.id))
    return [Path(fila.xml_archivo) for fila in filas]


def _primer_xml(sesion) -> Path:
    return _xmls(sesion)[0]


def test_la_foto_a_fondo_repone_la_copia_que_no_es_la_registrada(
    local, tmp_path, cliente_api, sesion
):
    """Lo de B001-3: el equipo tiene la buena; el respaldo, una que dejó una prueba."""
    _emitir(cliente_api, 2)
    primero, segundo = _xmls(sesion)
    copia = tmp_path / "respaldo" / primero
    copia.write_bytes(segundo.read_bytes())

    foto = respaldo.tomar("manual", a_fondo=True, base=tmp_path / "prueba.db")

    assert foto.manifiesto["espejo"]["reparados"] == [primero.as_posix()]
    assert copia.read_bytes() == primero.read_bytes()
    (apartada,) = copia.parent.glob(f"{primero.name}.anterior-*")
    assert apartada.read_bytes() == segundo.read_bytes()


def test_la_foto_a_fondo_no_cambia_la_copia_buena_por_la_danada(
    local, tmp_path, cliente_api, sesion
):
    _emitir(cliente_api, 1)
    (primero,) = _xmls(sesion)
    bueno = primero.read_bytes()
    primero.write_bytes(bueno.replace(b"118.00", b"18.00", 1))

    foto = respaldo.tomar("manual", a_fondo=True, base=tmp_path / "prueba.db")

    assert foto.manifiesto["espejo"]["reparados"] == []
    assert foto.manifiesto["espejo"]["distintos"] == [primero.as_posix()]
    assert (tmp_path / "respaldo" / primero).read_bytes() == bueno


def test_el_ensayo_descubre_una_copia_mala_en_el_respaldo(
    ensayo, local, tmp_path, cliente_api, sesion
):
    """Sin revisar el espejo a fondo, volvería la copia de la prueba y no la buena."""
    _emitir(cliente_api, 2)
    primero, segundo = _xmls(sesion)
    (tmp_path / "respaldo" / primero).write_bytes(segundo.read_bytes())
    respaldo.tomar("manual", base=tmp_path / "prueba.db")

    assert ensayo.main(["--sin-foto-nueva"]) == 2

    fallas = _evidencia(local)["comparacion"]["fallas"]
    assert f"Volvió distinto: xml/20123456789/{primero.name}" in fallas
    assert "Hallazgo nuevo: xml_reemplazado 20123456789 B001-00000001" in fallas


def test_el_ensayo_con_foto_nueva_repone_la_copia_mala_y_queda_fiel(
    ensayo, local, tmp_path, cliente_api, sesion
):
    _emitir(cliente_api, 2)
    primero, segundo = _xmls(sesion)
    (tmp_path / "respaldo" / primero).write_bytes(segundo.read_bytes())

    assert ensayo.main([]) == 0

    evidencia = _evidencia(local)
    assert evidencia["comparacion"]["fiel"] is True
    assert evidencia["espejo"]["reparados"] == [primero.as_posix()]


def test_lo_que_solo_esta_en_el_respaldo_no_es_una_perdida(
    ensayo, local, tmp_path, cliente_api, sesion
):
    """Lo de B001-24 a 27, de antes de un reinicio: vuelve, adelanta la serie y se avisa."""
    _emitir(cliente_api, 2)
    primero, _ = _xmls(sesion)
    nombre = "20123456789-03-B001-00000009.xml"
    (tmp_path / "respaldo" / primero.parent / nombre).write_bytes(primero.read_bytes())

    assert ensayo.main([]) == 1

    evidencia = _evidencia(local)
    comparacion = evidencia["comparacion"]
    assert comparacion["fiel"] is True
    assert comparacion["limpia"] is False
    assert comparacion["solo_en_el_respaldo"] == [f"xml/20123456789/{nombre}"]
    assert comparacion["hallazgos_traidos_del_respaldo"] == [
        "xml_sin_registro|20123456789|03-B001-00000009"
    ]
    assert evidencia["correlativos_adelantados"] == [
        {"ruc": "20123456789", "tipo": "03", "serie": "B001", "antes": 2, "ahora": 9}
    ]


def test_danado_en_los_dos_lados_no_es_culpa_del_respaldo(
    ensayo, local, tmp_path, cliente_api, sesion
):
    """Lo de B001-1 y B001-2: ni el equipo ni el respaldo tienen el original."""
    _emitir(cliente_api, 3)
    primero, segundo, tercero = _xmls(sesion)
    primero.write_bytes(segundo.read_bytes())
    (tmp_path / "respaldo" / primero).write_bytes(tercero.read_bytes())

    assert ensayo.main([]) == 1

    comparacion = _evidencia(local)["comparacion"]
    assert comparacion["fiel"] is True
    assert comparacion["danados_en_el_equipo_y_en_el_respaldo"] == [
        f"xml/20123456789/{primero.name}"
    ]
    assert comparacion["hallazgos_que_ya_estaban"] == ["xml_reemplazado|20123456789|B001-00000001"]


def test_el_ensayo_arrastra_lo_que_ya_estaba_mal_sin_culpar_al_respaldo(
    ensayo, local, tmp_path, cliente_api, sesion
):
    """Lo de B001-1: el daño llegó al equipo y también a su copia."""
    _emitir(cliente_api, 2)
    local_xml = _primer_xml(sesion)
    danado = local_xml.read_bytes().replace(b"118.00", b"18.00", 1)
    local_xml.write_bytes(danado)
    (tmp_path / "respaldo" / local_xml).write_bytes(danado)

    assert ensayo.main([]) == 1

    evidencia = _evidencia(local)
    assert evidencia["comparacion"]["fiel"] is True
    assert evidencia["comparacion"]["limpia"] is False
    assert [h["tipo"] for h in evidencia["restaurada"]["hallazgos"]] == ["xml_alterado"]
    assert [h["tipo"] for h in evidencia["origen"]["hallazgos"]] == ["xml_alterado"]


def test_si_el_equipo_se_dano_el_respaldo_trae_la_version_buena(ensayo, local, cliente_api, sesion):
    """El XML del equipo se tocó después de emitirse; el espejo guarda el firmado."""
    _emitir(cliente_api, 2)
    local_xml = _primer_xml(sesion)
    local_xml.write_bytes(local_xml.read_bytes().replace(b"118.00", b"18.00", 1))

    assert ensayo.main([]) == 0

    comparacion = _evidencia(local)["comparacion"]
    assert comparacion["fiel"] is True
    assert comparacion["reparados_por_el_respaldo"] == [
        "xml/20123456789/20123456789-03-B001-00000001.xml"
    ]


def test_restaurar_desde_la_linea_de_comandos(local, tmp_path, cliente_api, capsys):
    from scripts import restaurar as comando

    _emitir(cliente_api, 1)
    _foto(tmp_path)

    codigo = comando.main(["--desde", str(tmp_path / "respaldo"), "--hacia", str(tmp_path / "n")])

    salida = capsys.readouterr().out
    assert codigo == 0
    assert "Lista para emitir" in salida
    assert CLAVE_DEL_CERTIFICADO not in salida


def test_ensayo_con_session_de_otra_base_no_toca_la_del_proyecto(ensayo):
    """La red: el ensayo de las pruebas nunca abre data/minat.db del proyecto."""
    assert isinstance(ensayo.SesionLocal(), Session)
    assert "prueba.db" in str(ensayo.SesionLocal().get_bind().url)


def test_el_ensayo_arranca_bien_tambien_en_produccion(
    ensayo, local, tmp_path, cliente_api, monkeypatch
):
    """En la PC de un local MINAT corre en producción, y ahí rechaza HTTP de
    otro equipo. El ensayo prueba el arranque como la ventana de la misma PC."""
    monkeypatch.setenv("APP_ENV", "production")
    _emitir(cliente_api, 1)

    assert ensayo.main([]) == 0
