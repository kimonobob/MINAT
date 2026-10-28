"""Qué cuenta como producción para `scripts.auditar`.

Un aviso en un paquete de producción hace fallar el análisis; uno de
desarrollo solo se informa. Contar de menos es lo peligroso: un paquete que
viaja a los locales con un aviso pasaría como "solo desarrollo".
"""

from scripts import auditar


def test_lo_que_viaja_en_el_exe_cuenta_como_produccion():
    produccion = auditar.paquetes_de_produccion()

    assert {"fastapi", "uvicorn", "cryptography"} <= produccion, "el servidor"
    assert "pywebview" in produccion, "la ventana del .exe, aunque esté en requirements-dev"
    assert "bottle" in produccion, "y lo que ella arrastra"


def test_las_herramientas_de_desarrollo_no_cuentan():
    produccion = auditar.paquetes_de_produccion()

    assert not {"ruff", "pip-audit", "bandit", "pyinstaller", "pillow"} & produccion


def test_una_falla_no_se_esconde_en_el_resumen():
    """Pasó el 28/10: el informe decía "984 passed" y la corrida había fallado."""
    salida = (
        "....F....\n"
        "TOTAL                                             6794    513    92%\n"
        "=========================== short test summary info ===========================\n"
        "FAILED tests/test_x.py::test_y[a-b] - AssertionError: assert 'dato' == 'otro'\n"
        "1 failed, 984 passed, 1 skipped, 3 deselected in 245.84s (0:04:05)\n"
    )

    leido = auditar.leer_pytest(salida)

    assert leido["resumen"] == "1 failed, 984 passed, 1 skipped, 3 deselected in 245.84s (0:04:05)"
    assert leido["fallidas"] == ["tests/test_x.py::test_y[a-b]"], "sin el mensaje"
    assert leido["porcentaje"] == 92


def test_el_resumen_sin_fallas_y_con_marco():
    leido = auditar.leer_pytest("===== 986 passed, 3 deselected in 160.07s (0:02:40) =====\n")
    assert (leido["resumen"], leido["fallidas"]) == (
        "986 passed, 3 deselected in 160.07s (0:02:40)",
        [],
    )
