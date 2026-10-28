"""La foto de la base y el espejo de archivos: lo que hace posible restaurar.

Cada prueba trabaja sobre bases y carpetas temporales. Ninguna toca la base
del proyecto ni la carpeta de respaldo del .env.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.core import respaldo
from app.core.config import settings


@pytest.fixture(autouse=True)
def estado_limpio(monkeypatch):
    """Lo que recuerda el bucle es de cada prueba, no de la anterior."""
    monkeypatch.setattr(
        respaldo, "_estado", {"al_dia": None, "ultima_foto": None, "error": None, "error_en": None}
    )


@pytest.fixture
def instalacion(tmp_path, monkeypatch):
    """Una carpeta de datos como la de un local: rutas relativas a ella."""
    carpeta = tmp_path / "local"
    carpeta.mkdir()
    monkeypatch.chdir(carpeta)
    monkeypatch.setattr(settings, "MINAT_ALMACEN", "storage")
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", str(tmp_path / "respaldo"))
    return carpeta


def _base_en_wal(ruta: Path) -> sqlite3.Connection:
    """Una base con lo reciente todavía en el -wal, como la de un local en uso."""
    conexion = sqlite3.connect(ruta)
    conexion.execute("PRAGMA journal_mode=WAL")
    conexion.execute("CREATE TABLE ventas (id INTEGER PRIMARY KEY, total TEXT)")
    conexion.execute("INSERT INTO ventas (total) VALUES ('118.00')")
    conexion.commit()
    return conexion


def test_la_foto_lleva_lo_que_todavia_vive_en_el_wal(tmp_path):
    """El defecto de copiar el archivo: lo de hoy estaba en minat.db-wal."""
    base = tmp_path / "minat.db"
    abierta = _base_en_wal(base)
    try:
        copia_ingenua = tmp_path / "ingenua.db"
        copia_ingenua.write_bytes(base.read_bytes())
        foto = tmp_path / "foto.db"
        datos = respaldo.copiar_base(base, foto)
    finally:
        abierta.close()

    ingenua = sqlite3.connect(copia_ingenua)
    with pytest.raises(sqlite3.OperationalError):
        ingenua.execute("SELECT total FROM ventas").fetchall()
    ingenua.close()

    restaurada = sqlite3.connect(foto)
    assert restaurada.execute("SELECT total FROM ventas").fetchall() == [("118.00",)]
    assert restaurada.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    restaurada.close()
    assert datos["sha256"] == respaldo.huella(foto)
    assert not (tmp_path / "foto.db-wal").exists()


def test_tomar_deja_la_foto_comprimida_y_su_manifiesto(instalacion, tmp_path):
    base = tmp_path / "minat.db"
    _base_en_wal(base).close()

    foto = respaldo.tomar("manual", base=base)

    assert foto.archivo.parent == tmp_path / "respaldo" / "base"
    manifiesto = json.loads(foto.archivo.with_name(f"{foto.nombre}.json").read_text("utf-8"))
    assert manifiesto["motivo"] == "manual"
    assert manifiesto["minat_version"] == settings.APP_VERSION
    assert manifiesto["base"]["tablas"] == {"ventas": 1}
    assert manifiesto["base"]["sha256_comprimido"] == respaldo.huella(foto.archivo)
    descomprimida = tmp_path / "descomprimida.db"
    descomprimida.write_bytes(respaldo.abrir(foto))
    assert respaldo.huella(descomprimida) == manifiesto["base"]["sha256"]


def test_sin_cambios_no_se_repite_la_foto(instalacion, tmp_path):
    """La de cada hora no llena el respaldo de copias iguales con el local cerrado."""
    base = tmp_path / "minat.db"
    _base_en_wal(base).close()

    primera = respaldo.tomar("programado", base=base, si_cambio=True)
    assert primera is not None
    assert respaldo.tomar("programado", base=base, si_cambio=True) is None

    conexion = sqlite3.connect(base)
    conexion.execute("INSERT INTO ventas (total) VALUES ('25.00')")
    conexion.commit()
    conexion.close()
    segunda = respaldo.tomar("programado", base=base, si_cambio=True)
    assert segunda is not None and segunda.nombre != primera.nombre
    assert len(respaldo.fotos()) == 2


def test_una_foto_a_medias_no_cuenta(instalacion, tmp_path):
    """Sin manifiesto, o con el manifiesto y sin la base, la foto se cortó."""
    carpeta = tmp_path / "respaldo" / "base"
    carpeta.mkdir(parents=True)
    (carpeta / "minat-20261027-100000.db.gz").write_bytes(b"cortada")
    (carpeta / "minat-20261027-110000.json").write_text(
        json.dumps(
            {
                "nombre": "minat-20261027-110000",
                "creado_en": "2026-10-27T11:00:00",
                "base": {"archivo": "minat-20261027-110000.db.gz"},
            }
        ),
        encoding="utf-8",
    )
    (carpeta / "minat-20261027-120000.json").write_text("{no es json", encoding="utf-8")

    assert respaldo.fotos() == []
    assert respaldo.ultima() is None


def test_sin_carpeta_de_respaldo_no_hay_foto(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", "")
    with pytest.raises(respaldo.ErrorDeRespaldo, match="MINAT_RESPALDO_RUTA"):
        respaldo.tomar(base=tmp_path / "minat.db")


# --- poda --------------------------------------------------------------------


def _foto_falsa(carpeta: Path, cuando: datetime, motivo: str) -> str:
    nombre = f"minat-{cuando:%Y%m%d-%H%M%S}"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / f"{nombre}.db.gz").write_bytes(b"x")
    (carpeta / f"{nombre}.json").write_text(
        json.dumps(
            {
                "nombre": nombre,
                "creado_en": cuando.isoformat(),
                "motivo": motivo,
                "base": {"archivo": f"{nombre}.db.gz", "sha256": nombre},
            }
        ),
        encoding="utf-8",
    )
    return nombre


def test_la_poda_deja_dos_dias_enteros_una_por_dia_y_una_por_mes(instalacion, tmp_path):
    carpeta = tmp_path / "respaldo" / "base"
    ahora = datetime(2026, 10, 27, 12, 0)
    recientes = [_foto_falsa(carpeta, ahora - timedelta(hours=h), "programado") for h in (1, 7, 30)]
    vieja_del_dia = _foto_falsa(carpeta, datetime(2026, 10, 20, 9, 0), "programado")
    nueva_del_dia = _foto_falsa(carpeta, datetime(2026, 10, 20, 18, 0), "programado")
    vieja_del_mes = _foto_falsa(carpeta, datetime(2026, 6, 3, 9, 0), "programado")
    nueva_del_mes = _foto_falsa(carpeta, datetime(2026, 6, 25, 9, 0), "ensayo")
    de_hace_dos_anios = _foto_falsa(carpeta, datetime(2024, 9, 1, 9, 0), "programado")
    pedida_a_mano = _foto_falsa(carpeta, datetime(2024, 8, 1, 9, 0), "manual")

    borradas = respaldo.podar(ahora=ahora)

    assert sorted(borradas) == sorted([vieja_del_dia, vieja_del_mes, de_hace_dos_anios])
    quedan = {f.nombre for f in respaldo.fotos()}
    assert quedan == {*recientes, nueva_del_dia, nueva_del_mes, pedida_a_mano}
    assert not (carpeta / f"{vieja_del_dia}.db.gz").exists()


def test_la_poda_nunca_deja_sin_foto(instalacion, tmp_path):
    """Un local cerrado un año sigue teniendo su última foto."""
    carpeta = tmp_path / "respaldo" / "base"
    unica = _foto_falsa(carpeta, datetime(2024, 1, 1, 9, 0), "programado")

    assert respaldo.podar(ahora=datetime(2026, 10, 27, 12, 0)) == []
    assert [f.nombre for f in respaldo.fotos()] == [unica]


# --- el espejo ---------------------------------------------------------------


def test_el_espejo_se_completa_sin_pisar_lo_que_ya_tiene(instalacion, tmp_path):
    xml = instalacion / "storage" / "xml" / "20123456789"
    xml.mkdir(parents=True)
    (xml / "20123456789-03-B001-00000001.xml").write_bytes(b"<uno/>")
    (xml / "20123456789-03-B001-00000002.xml").write_bytes(b"<dos/>")
    (xml / "20123456789-03-B001-00000002.xml.anterior-20261027-010000").write_bytes(b"<viejo/>")
    espejo = tmp_path / "respaldo" / "storage" / "xml" / "20123456789"
    espejo.mkdir(parents=True)
    (espejo / "20123456789-03-B001-00000002.xml").write_bytes(b"<otro mas largo/>")

    resultado = respaldo.completar_espejo(tmp_path / "respaldo")

    assert resultado["copiados"] == 1
    assert resultado["distintos"] == ["storage/xml/20123456789/20123456789-03-B001-00000002.xml"]
    assert (espejo / "20123456789-03-B001-00000001.xml").read_bytes() == b"<uno/>"
    assert (espejo / "20123456789-03-B001-00000002.xml").read_bytes() == b"<otro mas largo/>"
    assert not list(espejo.glob("*.anterior-*"))


def test_la_copia_al_emitir_no_pisa_una_distinta(instalacion, tmp_path, negocio):
    """Así se perdieron las copias de B001-1 y B001-2: ahora la vieja queda apartada."""
    from app.tributacion.almacen import guardar_xml

    nombre = f"{negocio.ruc}-03-B001-00000001.xml"
    guardar_xml(nombre, b"<primera/>", negocio)
    guardar_xml(nombre, b"<primera/>", negocio)
    guardar_xml(nombre, b"<segunda/>", negocio)

    espejo = tmp_path / "respaldo" / "storage" / "xml" / negocio.ruc
    assert (espejo / nombre).read_bytes() == b"<segunda/>"
    apartadas = list(espejo.glob(f"{nombre}.anterior-*"))
    assert len(apartadas) == 1
    assert apartadas[0].read_bytes() == b"<primera/>"


def test_con_almacen_absoluto_la_copia_va_al_respaldo_y_no_encima(tmp_path, monkeypatch, negocio):
    """Con MINAT_ALMACEN absoluto, `respaldo / destino` era el mismo archivo."""
    from app.tributacion.almacen import guardar_xml

    monkeypatch.setattr(settings, "MINAT_ALMACEN", str(tmp_path / "datos" / "storage"))
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", str(tmp_path / "respaldo"))

    original = guardar_xml("x.xml", b"<x/>", negocio)

    copia = tmp_path / "respaldo" / "storage" / "xml" / negocio.ruc / "x.xml"
    assert copia.read_bytes() == b"<x/>"
    assert copia != original


def test_la_foto_lleva_los_certificados_al_espejo(instalacion, tmp_path, sesion, negocio):
    certificado = Path("storage/certificates") / f"{negocio.ruc}.pfx"
    certificado.parent.mkdir(parents=True)
    certificado.write_bytes(b"pfx de prueba")
    negocio.certificado_ruta = certificado.as_posix()
    sesion.commit()

    foto = respaldo.tomar(base=tmp_path / "prueba.db")

    copia = tmp_path / "respaldo" / "storage" / "certificates" / f"{negocio.ruc}.pfx"
    assert copia.read_bytes() == b"pfx de prueba"
    (ficha,) = [n for n in foto.manifiesto["negocios"] if n["ruc"] == negocio.ruc]
    assert ficha["certificado"] == {
        "ruta": certificado.as_posix(),
        "sha256": respaldo.huella(certificado),
    }


def test_el_manifiesto_cuenta_secretos_sin_mostrarlos(instalacion, tmp_path, sesion, negocio):
    negocio.certificado_password = "contrasena-que-no-debe-salir"
    negocio.sunat_usuario = "MODDATOS"
    negocio.sunat_password = "clave-sol-que-no-debe-salir"
    sesion.commit()

    foto = respaldo.tomar(base=tmp_path / "prueba.db")

    texto = foto.archivo.with_name(f"{foto.nombre}.json").read_text("utf-8")
    assert "contrasena-que-no-debe-salir" not in texto
    assert "clave-sol-que-no-debe-salir" not in texto
    assert negocio.certificado_password_cifrada not in texto
    assert foto.manifiesto["secretos"] == {"cifrados": 3, "en_claro": 0}


# --- solo, cada tanto --------------------------------------------------------


def test_una_ronda_que_falla_queda_anotada_y_avisa(instalacion, monkeypatch, sesion, negocio):
    from app.negocios.consultas import alertas_de

    monkeypatch.setattr(settings, "DATABASE_URL", "sqlite:///./data/no-existe.db")

    assert respaldo.una_ronda() is None
    assert "No está la base" in respaldo.estado()["error"]
    (alerta,) = [a for a in alertas_de(sesion, negocio) if a.tipo == "respaldo"]
    assert alerta.severidad.value == "alta"
    assert "No está la base" in alerta.detalle


def test_una_ronda_que_sale_bien_limpia_el_aviso(instalacion, tmp_path, monkeypatch):
    base = tmp_path / "minat.db"
    _base_en_wal(base).close()
    monkeypatch.setattr(settings, "DATABASE_URL", "sqlite:///./data/no-existe.db")
    respaldo.una_ronda()
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{base.as_posix()}")

    foto = respaldo.una_ronda()

    assert foto is not None
    estado = respaldo.estado()
    assert estado["error"] is None
    assert estado["ultima_foto"] == foto.manifiesto["creado_en"]


def test_sin_respaldo_en_produccion_es_alerta_critica(monkeypatch, sesion, negocio):
    from app.negocios.consultas import alertas_de

    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    (alerta,) = [a for a in alertas_de(sesion, negocio) if a.tipo == "respaldo"]
    assert alerta.severidad.value == "critica"

    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")
    assert not [a for a in alertas_de(sesion, negocio) if a.tipo == "respaldo"]


def test_la_alerta_de_respaldo_va_una_vez_en_la_bandeja_del_maestro(monkeypatch, sesion, negocio):
    from app.negocios.consultas import alertas_de_todos
    from app.negocios.servicio import crear_negocio

    crear_negocio(
        sesion,
        ruc="20100070970",
        razon_social="Otro Local SAC",
        direccion="Jr. Lima 1",
        ubigeo="150101",
        departamento="LIMA",
        provincia="LIMA",
        distrito="LIMA",
    )
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")

    assert [a.tipo for a in alertas_de_todos(sesion)].count("respaldo") == 1


def test_el_parte_del_central_dice_como_va_el_respaldo(sesion, negocio):
    from app.central.parte import armar_parte

    parte = armar_parte(sesion)

    assert parte["respaldo"] == {
        "configurado": False,
        "ultima_foto": None,
        "al_dia": None,
        "error": None,
    }


async def _vivir_el_servicio() -> None:
    async with respaldo.respaldando():
        pass


def test_el_servicio_no_arranca_el_bucle_sin_carpeta(monkeypatch):
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", "")
    llamadas = []
    monkeypatch.setattr(respaldo, "una_ronda", lambda: llamadas.append(1))

    asyncio.run(_vivir_el_servicio())

    assert llamadas == []


def test_al_cerrar_el_servicio_saca_una_ultima_foto(instalacion, monkeypatch):
    llamadas = []
    monkeypatch.setattr(respaldo, "una_ronda", lambda: llamadas.append(1))

    asyncio.run(_vivir_el_servicio())

    assert llamadas == [1]


def test_la_aplicacion_respalda_mientras_vive(instalacion, monkeypatch):
    """El ciclo de vida de la app de verdad, no solo el del módulo: al cerrar, una foto."""
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(settings, "MINAT_CENTRAL_URL", "")
    monkeypatch.setattr(settings, "MINAT_REINTENTO_MINUTOS", 0)
    llamadas = []
    monkeypatch.setattr(respaldo, "una_ronda", lambda: llamadas.append(1))

    with TestClient(app) as cliente:
        assert cliente.get("/").status_code == 200
        assert llamadas == []

    assert llamadas == [1]


# --- revisar_produccion ------------------------------------------------------


def _revisar(funcion, *argumentos) -> list[tuple[str, str]]:
    from scripts import revisar_produccion

    revision = revisar_produccion.Revision()
    funcion(revision, *argumentos)
    return [(estado.strip(), detalle) for estado, _, detalle in revision.hallazgos]


def test_produccion_sin_foto_de_la_base_es_grave(instalacion, tmp_path):
    from scripts.revisar_produccion import revisar_foto_de_la_base

    ((estado, detalle),) = _revisar(revisar_foto_de_la_base, tmp_path / "respaldo")
    assert estado == "GRAVE"
    assert "scripts.respaldar" in detalle


def test_produccion_con_la_foto_al_dia(instalacion, tmp_path, monkeypatch):
    from scripts.revisar_produccion import revisar_foto_de_la_base

    base = tmp_path / "minat.db"
    _base_en_wal(base).close()
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{base.as_posix()}")
    respaldo.tomar("manual", base=base)

    ((estado, detalle),) = _revisar(revisar_foto_de_la_base, tmp_path / "respaldo")
    assert estado == "BIEN"
    assert detalle.startswith("al día")


def test_produccion_con_postgres_avisa_sin_reventar(instalacion, tmp_path, monkeypatch):
    from scripts.revisar_produccion import revisar_foto_de_la_base

    base = tmp_path / "minat.db"
    _base_en_wal(base).close()
    respaldo.tomar("manual", base=base)
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://minat@localhost/minat")

    ((estado, detalle),) = _revisar(revisar_foto_de_la_base, tmp_path / "respaldo")
    assert estado == "OJO"
    assert "pg_dump" in detalle


def test_produccion_pide_el_ensayo_y_lo_reconoce(instalacion):
    from scripts.revisar_produccion import revisar_ensayo_de_restauracion

    assert _revisar(revisar_ensayo_de_restauracion)[0][0] == "OJO"

    ensayos = instalacion / "data" / "archivo" / "ensayos"
    ensayos.mkdir(parents=True)
    hoy = datetime.now().strftime("%Y-%m-%d")
    evidencia = {"cuando": f"{hoy}T10:00:00", "comparacion": {"fiel": True}}
    (ensayos / "restauracion-1.json").write_text(json.dumps(evidencia), encoding="utf-8")
    assert _revisar(revisar_ensayo_de_restauracion)[0][0] == "BIEN"

    evidencia["comparacion"]["fiel"] = False
    (ensayos / "restauracion-2.json").write_text(json.dumps(evidencia), encoding="utf-8")
    assert _revisar(revisar_ensayo_de_restauracion)[0][0] == "GRAVE"


# --- la foto va cifrada (MIN-05) -------------------------------------------


def test_con_llave_maestra_la_foto_va_cifrada(instalacion, tmp_path):
    base = tmp_path / "minat.db"
    _base_en_wal(base).close()

    foto = respaldo.tomar("manual", base=base)

    assert foto.archivo.name.endswith(".db.gz.cifrado")
    assert foto.manifiesto["base"]["cifrado"] == respaldo.CIFRADO
    crudo = foto.archivo.read_bytes()
    assert not crudo.startswith(b"\x1f\x8b"), "no es un gzip que cualquiera abre"
    assert b"ventas" not in crudo
    assert hashlib.sha256(respaldo.abrir(foto)).hexdigest() == foto.manifiesto["base"]["sha256"]


def test_la_llave_de_las_fotos_no_es_la_maestra(monkeypatch):
    from cryptography.fernet import Fernet

    maestra = Fernet.generate_key().decode()
    token = respaldo.llave_de_respaldo(maestra).encrypt(b"x")
    with pytest.raises(Exception):  # noqa: B017 - cualquier rechazo sirve
        Fernet(maestra.encode()).decrypt(token)


def test_sin_llave_maestra_la_foto_va_sin_cifrar_y_lo_dice(instalacion, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", "")
    base = tmp_path / "minat.db"
    _base_en_wal(base).close()

    foto = respaldo.tomar("manual", base=base)

    assert foto.archivo.name.endswith(".db.gz")
    assert foto.manifiesto["base"]["cifrado"] is None
    assert hashlib.sha256(respaldo.abrir(foto)).hexdigest() == foto.manifiesto["base"]["sha256"]


def test_una_foto_vieja_sin_cifrar_se_sigue_abriendo(instalacion, tmp_path, monkeypatch):
    """Las fotos de antes de cifrar no tienen la marca en el manifiesto."""
    monkeypatch.setattr(settings, "MINAT_RESPALDO_CIFRADO", False)
    base = tmp_path / "minat.db"
    _base_en_wal(base).close()
    foto = respaldo.tomar("manual", base=base)
    del foto.manifiesto["base"]["cifrado"]

    assert hashlib.sha256(respaldo.abrir(foto)).hexdigest() == foto.manifiesto["base"]["sha256"]


def test_una_carpeta_sincronizada_sale_del_equipo(tmp_path):
    carpeta = tmp_path / "OneDrive" / "MINAT-respaldo"
    carpeta.mkdir(parents=True)
    assert respaldo.sale_del_equipo(carpeta)


def test_una_carpeta_cualquiera_del_mismo_disco_no_sale(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    carpeta = tmp_path / "copias"
    carpeta.mkdir()
    assert not respaldo.sale_del_equipo(carpeta)
