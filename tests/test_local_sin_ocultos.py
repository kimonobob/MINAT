"""El POS del local se sirve sin su repositorio ni sus herramientas.

La auditoría del 28/10 (AUD-01) encontró el `.git` del POS dentro del .exe y
servido en /local: su historial tenía una llave de Supabase.
"""

from fastapi.testclient import TestClient

from app.core.config import settings
from despliegue.construir_escritorio import preparar_interfaz


def _pos(carpeta):
    (carpeta / "assets").mkdir(parents=True)
    (carpeta / "index.html").write_text("<h1>caja</h1>", encoding="utf-8")
    (carpeta / "assets" / "store.js").write_text("// store", encoding="utf-8")
    (carpeta / ".git").mkdir()
    (carpeta / ".git" / "HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
    (carpeta / ".git" / "config").write_text("[core]", encoding="utf-8")
    (carpeta / ".env").write_text("SECRETO=1", encoding="utf-8")
    (carpeta / "emulador").mkdir()
    (carpeta / "emulador" / "index.html").write_text("emulador", encoding="utf-8")
    for nombre in ("servir.py", "arrancar.bat", "README.md", "supabase.sql"):
        (carpeta / nombre).write_text("x", encoding="utf-8")
    return carpeta


def _cliente(monkeypatch, carpeta):
    monkeypatch.setattr(settings, "MINAT_POS_RUTA", str(carpeta))
    from app.main import create_app

    return TestClient(create_app())


def test_local_no_sirve_nada_que_empiece_con_punto(tmp_path, monkeypatch):
    cliente = _cliente(monkeypatch, _pos(tmp_path / "chifa"))

    assert cliente.get("/local/index.html").status_code == 200
    assert cliente.get("/local/assets/store.js").status_code == 200
    for ruta in (
        "/local/.git/HEAD",
        "/local/.git/config",
        "/local/.env",
        "/local/assets/../.git/HEAD",
    ):
        assert cliente.get(ruta).status_code == 404, ruta


def test_el_exe_lleva_el_pos_sin_lo_de_desarrollo(tmp_path):
    limpia = preparar_interfaz(_pos(tmp_path / "chifa"), tmp_path / "limpia")

    nombres = {p.relative_to(limpia).as_posix() for p in limpia.rglob("*")}
    assert nombres == {"index.html", "assets", "assets/store.js"}


def test_preparar_dos_veces_no_deja_restos(tmp_path):
    origen = _pos(tmp_path / "chifa")
    destino = tmp_path / "limpia"
    preparar_interfaz(origen, destino)
    (destino / "viejo.txt").write_text("de antes", encoding="utf-8")

    preparar_interfaz(origen, destino)

    assert not (destino / "viejo.txt").exists()


def test_toda_respuesta_lleva_las_cabeceras_de_seguridad(tmp_path, monkeypatch):
    """AUD-06: ni la consola ni el POS se pueden incrustar en otra página."""
    cliente = _cliente(monkeypatch, _pos(tmp_path / "chifa"))

    for ruta in ("/local/index.html", "/consola/", "/api/v1/health"):
        cabeceras = cliente.get(ruta).headers
        assert "frame-ancestors 'self'" in cabeceras["content-security-policy"], ruta
        assert cabeceras["x-frame-options"] == "SAMEORIGIN", ruta
        assert cabeceras["x-content-type-options"] == "nosniff", ruta
        assert cabeceras["referrer-policy"] == "same-origin", ruta
        assert "strict-transport-security" not in cabeceras, "por http no se manda"
