"""MINAT no atiende en producción sin lo que no puede faltar (REAUD-01, REAUD-02).

Antes la app de escritorio abría igual: sin respaldo parecía lista, y una
migración que fallaba (y se deshacía) terminaba con la consola abierta sobre
una base vieja. Ahora falla cerrado, y en vez de la consola muestra qué
falta y dónde se arregla.
"""

import importlib.util
import os
from pathlib import Path

import pytest

from app.core import preparacion
from app.core.config import settings


@pytest.fixture
def produccion_lista(monkeypatch, tmp_path):
    from app.core import respaldo

    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", str(tmp_path / "respaldo"))
    monkeypatch.setattr(settings, "MINAT_RESPALDO_MINUTOS", 60)
    # Los permisos tienen sus propias pruebas, abajo, con la carpeta de verdad.
    monkeypatch.setattr(respaldo, "permisos_abiertos", lambda carpeta: [])
    assert settings.MINAT_LLAVE_MAESTRA, "las pruebas corren con llave maestra"


def _que(bloqueos) -> list[str]:
    return [b.que for b in bloqueos]


def test_en_beta_no_se_bloquea_nada(monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", "")
    assert preparacion.bloqueos_de_arranque() == []


def test_produccion_lista_arranca(produccion_lista):
    assert preparacion.bloqueos_de_arranque() == []


def test_produccion_sin_respaldo_no_arranca(produccion_lista, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", "")
    (bloqueo,) = preparacion.bloqueos_de_arranque()
    assert bloqueo.que == "Respaldo"
    assert "MINAT_RESPALDO_RUTA" in bloqueo.como_texto()


def test_produccion_con_un_respaldo_donde_no_se_puede_escribir(
    produccion_lista, monkeypatch, tmp_path
):
    archivo = tmp_path / "no-es-carpeta"
    archivo.write_text("x", encoding="utf-8")
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", str(archivo / "respaldo"))

    (bloqueo,) = preparacion.bloqueos_de_arranque(espera=0)

    assert bloqueo.que == "Respaldo"
    assert "no se puede escribir" in bloqueo.detalle


def test_produccion_sin_fotos_automaticas_no_arranca(produccion_lista, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_RESPALDO_MINUTOS", 0)
    assert _que(preparacion.bloqueos_de_arranque()) == ["Respaldo"]


def test_produccion_sin_llave_maestra_no_arranca(produccion_lista, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", "")
    assert _que(preparacion.bloqueos_de_arranque()) == ["Llave maestra"]


def test_produccion_con_un_respaldo_que_otros_pueden_leer_no_arranca(produccion_lista, monkeypatch):
    """REAUD-05: el espejo lleva los comprobantes en claro; lo protege quién entra."""
    from app.core import respaldo

    monkeypatch.setattr(respaldo, "permisos_abiertos", lambda carpeta: ["Todos"])
    (bloqueo,) = preparacion.bloqueos_de_arranque()
    assert bloqueo.que == "Respaldo"
    assert "Todos" in bloqueo.detalle
    assert "proteger_respaldo" in bloqueo.arreglo


@pytest.mark.skipif(os.name != "nt", reason="los permisos de Windows")
def test_cerrar_los_permisos_deja_solo_a_los_que_deben(tmp_path):
    """Sobre una carpeta de verdad: la temporal hereda grupos de más."""
    from app.core import respaldo

    carpeta = tmp_path / "respaldo"
    carpeta.mkdir()
    (carpeta / "antes.xml").write_text("x", encoding="utf-8")

    respaldo.cerrar_permisos(carpeta)

    assert respaldo.permisos_abiertos(carpeta) == []
    assert (carpeta / "antes.xml").read_text(encoding="utf-8") == "x"
    (carpeta / "despues.xml").write_text("y", encoding="utf-8")
    assert respaldo.permisos_abiertos(carpeta / "antes.xml") == []


def test_una_carpeta_que_tarda_en_aparecer_se_espera(tmp_path, monkeypatch):
    """Una unidad de red recién montada al encender puede tardar un poco."""
    intentos = []
    real = Path.mkdir

    def tarda(self, *a, **k):
        intentos.append(self)
        if len(intentos) < 2:
            raise OSError("todavía no está")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "mkdir", tarda)
    assert preparacion.escribible(tmp_path / "red", intentos=3, espera=0) is None
    assert len(intentos) >= 2


# --- la app de escritorio falla cerrado ---------------------------------------


def _escritorio():
    ruta = Path("despliegue/escritorio_app.py")
    especificacion = importlib.util.spec_from_file_location("escritorio_app", ruta)
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def escritorio(tmp_path, monkeypatch):
    modulo = _escritorio()
    monkeypatch.setattr(modulo, "_preparar_datos", lambda: tmp_path)
    monkeypatch.setattr(modulo, "_asegurar_salida", lambda datos: None)
    monkeypatch.setattr(modulo, "_configurar_entorno", lambda datos: None)
    monkeypatch.setattr(modulo, "_primer_ingreso", lambda datos: None)
    mostrados = []
    monkeypatch.setattr(modulo, "_mostrar_bloqueo", lambda d, p: mostrados.append(p))

    def no_se_atiende(*a, **k):
        raise AssertionError("no debía levantar el servidor")

    monkeypatch.setattr(modulo, "_puertas", no_se_atiende)
    modulo.mostrados = mostrados
    return modulo


def test_si_la_base_no_se_pudo_poner_al_dia_no_abre_la_consola(escritorio, monkeypatch):
    from app.core.migracion import ErrorDeMigracion

    def falla(datos):
        raise ErrorDeMigracion("Quedó como estaba; la copia previa está en x.db.")

    monkeypatch.setattr(escritorio, "_primer_ingreso", falla)

    assert escritorio.main([]) == 1
    (problemas,) = escritorio.mostrados
    assert "no se pudo poner al día" in problemas[0]


def test_si_la_configuracion_no_se_pudo_guardar_no_abre(escritorio, monkeypatch):
    def falla(datos):
        raise PermissionError("acceso denegado")

    monkeypatch.setattr(escritorio, "_configurar_entorno", falla)

    assert escritorio.main([]) == 1
    assert "configuración" in escritorio.mostrados[0][0]


def test_en_produccion_sin_respaldo_el_escritorio_no_abre(escritorio, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", "")

    assert escritorio.main([]) == 1
    assert "Respaldo" in escritorio.mostrados[0][0]


def test_preparar_base_deja_lista_la_base_y_sale_sin_ventana(escritorio):
    assert escritorio.main(["--preparar-base"]) == 0
    assert escritorio.mostrados == []


def test_preparar_base_dice_si_no_quedo_lista(escritorio, monkeypatch):
    from app.core.migracion import ErrorDeMigracion

    def falla(datos):
        raise ErrorDeMigracion("revisión desconocida")

    monkeypatch.setattr(escritorio, "_primer_ingreso", falla)
    assert escritorio.main(["--preparar-base"]) == 1
    assert escritorio.mostrados == [], "sin ventana: es para guiones y soporte"


def test_la_pagina_de_bloqueo_no_interpreta_lo_que_muestra(tmp_path):
    pagina = _escritorio()._pagina_de_bloqueo(tmp_path, ["<script>alert(1)</script>"])
    assert "<script>alert" not in pagina
    assert "&lt;script&gt;" in pagina
