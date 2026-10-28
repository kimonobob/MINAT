"""La medición de carga corre aislada y cuenta bien (REAUD-08).

Lo que más importa no es el número sino dónde se mide: la medición emite
cientos de boletas, y si alguna cayera en la base de verdad sería basura de
pruebas mezclada con comprobantes reales.
"""

from pathlib import Path

from scripts import medir_carga


def test_mide_en_una_carpeta_aparte_y_la_borra():
    resultado = medir_carga.medir([1, 2], rondas=1, sostenido=0, cajas_sostenidas=1)

    assert [n["errores"] for n in resultado["niveles"]] == [0, 0]
    assert resultado["pedidas"] == 4, "la de calentamiento, una sola y dos a la vez"
    assert resultado["base"]["estados"] == {"aceptado": 4}
    assert medir_carga.bien(resultado)
    assert not Path(resultado["carpeta"]).exists()


def test_lo_medido_no_hereda_la_configuracion_de_quien_mide(monkeypatch, tmp_path):
    monkeypatch.setenv("MINAT_RESPALDO_RUTA", r"C:\el-respaldo-de-verdad")
    monkeypatch.setenv("MINAT_ADMIN_KEY", "la-de-verdad")
    monkeypatch.setenv("SUNAT_ENV", "produccion")
    monkeypatch.setenv("SUNAT_ALLOW_PRODUCTION", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./data/minat.db")

    entorno = medir_carga._entorno(tmp_path)

    assert entorno["SUNAT_ENV"] == "simulado"
    assert entorno["MINAT_RESPALDO_RUTA"] == ""
    assert entorno["DATABASE_URL"] == f"sqlite:///{(tmp_path / 'data' / 'minat.db').as_posix()}"
    assert "MINAT_ADMIN_KEY" not in entorno
    assert "SUNAT_ALLOW_PRODUCTION" not in entorno
    assert entorno["HTTPS_PROXY"] == "http://127.0.0.1:9", "si algo sale a la red, choca"
