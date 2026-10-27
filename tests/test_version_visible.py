"""La versión que corre esta máquina, y si está al día.

Va bajo el nombre en la esquina de la consola, así que tiene que salir
SIEMPRE, no solo cuando hay una actualización esperando.

Lo que se cuida acá es una distinción que desde afuera se ve igual: estar al
día y no haber podido preguntar. Si las dos dijeran «al día», un local sin
internet se quedaría atrás convencido de que está bien.
"""

import pytest

from app.api.routes import maestro
from app.core import actualizacion as act
from app.core.config import settings
from tests.test_maestro import admin  # noqa: F401  (fixture del maestro)

BASE_M = "/api/v1/maestro"


@pytest.fixture(autouse=True)
def con_fuente(monkeypatch):
    """Sin fuente configurada no se puede revisar; acá sí hay una."""
    monkeypatch.setattr(settings, "MINAT_REPO_ACTUALIZACIONES", "kimonobob/MINAT")
    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_URL", "")


def test_siempre_dice_que_version_corre(admin, sesion, monkeypatch):  # noqa: F811
    """Aunque no haya nada nuevo, la versión actual viaja igual."""
    monkeypatch.setattr(act, "revisar", lambda: None)
    d = admin.get(f"{BASE_M}/actualizacion").json()
    assert d["version_actual"] == settings.APP_VERSION


def test_al_dia_dice_que_si_reviso(admin, sesion, monkeypatch):  # noqa: F811
    monkeypatch.setattr(act, "revisar", lambda: None)
    d = admin.get(f"{BASE_M}/actualizacion").json()
    assert d["disponible"] is False
    assert d["revisado"] is True


def test_sin_poder_preguntar_no_se_hace_pasar_por_al_dia(admin, sesion, monkeypatch):  # noqa: F811
    """El caso que importa: sin internet NO es lo mismo que estar al día."""

    def _revienta():
        raise act.ErrorDeActualizacion("No se pudo consultar las actualizaciones.")

    monkeypatch.setattr(act, "revisar", _revienta)
    d = admin.get(f"{BASE_M}/actualizacion").json()
    assert d["disponible"] is False
    assert d["revisado"] is False  # <- la diferencia
    assert d["version_actual"] == settings.APP_VERSION


def test_con_novedad_dice_las_dos_versiones(admin, sesion, monkeypatch):  # noqa: F811
    """Para poder escribir «v0.4.6 · hay 0.4.7» hacen falta las dos."""
    monkeypatch.setattr(
        act,
        "revisar",
        lambda: act.Actualizacion(
            version="9.9.9",
            notas="prueba",
            hay_interfaz=True,
            hay_motor=False,
            url_interfaz="http://x/i.zip",
            sha_interfaz=None,
            url_motor=None,
            sha_motor=None,
        ),
    )
    d = admin.get(f"{BASE_M}/actualizacion").json()
    assert d["disponible"] is True
    assert d["revisado"] is True
    assert d["version"] == "9.9.9"
    assert d["version_actual"] == settings.APP_VERSION


def test_sin_fuente_configurada_tampoco_miente(admin, sesion, monkeypatch):  # noqa: F811
    """Una instalación recién puesta no tiene de dónde bajar: eso no es estar al día."""
    monkeypatch.setattr(settings, "MINAT_REPO_ACTUALIZACIONES", "")
    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_URL", "")
    d = admin.get(f"{BASE_M}/actualizacion").json()
    assert d["revisado"] is False
    assert d["version_actual"] == settings.APP_VERSION


def test_la_version_esta_escrita_igual_en_los_tres_sitios():
    """La versión se sube a mano en tres archivos y es fácil olvidar uno.

    Si el instalador dice 0.4.6 y el motor 0.4.5, el local ve una versión y
    corre otra, y la línea de la esquina miente. Esto lo caza acá y no en la
    máquina de un cliente.
    """
    import re
    from pathlib import Path

    def _buscar(ruta: str, patron: str) -> str:
        texto = Path(ruta).read_text(encoding="utf-8", errors="ignore")
        hallado = re.search(patron, texto)
        assert hallado, f"No encontré la versión en {ruta}"
        return hallado.group(1)

    del_motor = settings.APP_VERSION
    del_paquete = _buscar("pyproject.toml", r'(?m)^version\s*=\s*"([^"]+)"')
    del_instalador = _buscar(
        "despliegue/minat_instalador.iss", r'(?m)^#define\s+MiVersion\s+"([^"]+)"'
    )

    assert del_motor == del_paquete == del_instalador, (
        f"motor={del_motor} pyproject={del_paquete} instalador={del_instalador}"
    )


assert maestro  # el módulo se importa para que el router exista
