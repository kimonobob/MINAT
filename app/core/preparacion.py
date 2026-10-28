"""Lo que tiene que estar listo para que MINAT atienda en producción.

`scripts.revisar_produccion` revisa todo y le dice a una persona qué mirar.
Esto es lo poco que no se puede dejar para después: si falta, MINAT no
arranca en producción, ni desde `run.py` ni desde la app de escritorio, y
dice por qué y cómo se arregla. Antes la app de escritorio abría igual, y
una instalación sin respaldo parecía lista (reauditoría, REAUD-01).

Solo bloquea lo que es configuración de la instalación. Un certificado que
no abre o una boleta atrasada no: para arreglarlos hace falta justamente la
consola abierta, y para eso están las alertas. Y fuera de producción no
bloquea nada: en beta se prueba, y probar no puede costar un arranque.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from app.core.config import settings


@dataclass(frozen=True)
class Bloqueo:
    que: str
    detalle: str
    arreglo: str

    def como_texto(self) -> str:
        return f"{self.que}: {self.detalle}. {self.arreglo}"


def escribible(carpeta: Path, intentos: int = 3, espera: float = 2.0) -> str | None:
    """None si se puede escribir en la carpeta; si no, el motivo.

    Unos pocos intentos: una unidad de red recién montada al encender el
    equipo puede tardar unos segundos en aparecer.
    """
    motivo = None
    for vuelta in range(max(1, intentos)):
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            prueba = carpeta / ".minat-escritura"
            prueba.write_text("ok", encoding="utf-8")
            prueba.unlink()
            return None
        except OSError as error:
            motivo = str(error)
            if vuelta + 1 < intentos:
                time.sleep(espera)
    return motivo


def bloqueos_de_arranque(*, espera: float = 2.0) -> list[Bloqueo]:
    """Lo que impide atender en producción. Vacío si se puede arrancar."""
    if not settings.en_produccion:
        return []

    bloqueos = []
    if not settings.MINAT_LLAVE_MAESTRA.strip():
        bloqueos.append(
            Bloqueo(
                "Llave maestra",
                "falta MINAT_LLAVE_MAESTRA",
                "Sin ella la Clave SOL y la contraseña del certificado quedarían sin "
                "cifrar. Pon la del local en el .env (o genera una con "
                "python -m scripts.llave_maestra si es una instalación nueva).",
            )
        )

    ruta = settings.MINAT_RESPALDO_RUTA.strip()
    if not ruta:
        bloqueos.append(
            Bloqueo(
                "Respaldo",
                "falta MINAT_RESPALDO_RUTA",
                "Apúntalo a una carpeta que salga de este equipo (OneDrive, Drive o un "
                "disco de red). Sin respaldo, perder esta PC es perder la numeración y "
                "los comprobantes.",
            )
        )
    else:
        motivo = escribible(Path(ruta).expanduser(), espera=espera)
        if motivo:
            bloqueos.append(
                Bloqueo(
                    "Respaldo",
                    f"no se puede escribir en {ruta} ({motivo})",
                    "Revisa que la carpeta exista y que el usuario que corre MINAT pueda "
                    "escribir en ella.",
                )
            )
        else:
            bloqueos += _permisos_del_respaldo(Path(ruta).expanduser())
    if settings.MINAT_RESPALDO_MINUTOS <= 0:
        bloqueos.append(
            Bloqueo(
                "Respaldo",
                "MINAT_RESPALDO_MINUTOS en 0: la base no se respalda sola",
                "Ponlo en 60 (una foto por hora, solo si la base cambió).",
            )
        )
    return bloqueos


def bloqueo_de_ambiente(motor) -> Bloqueo | None:
    """Que la instalación no mezcle pruebas y producción (`app/tributacion/ambiente.py`).

    Va aparte de `bloqueos_de_arranque` porque mira la base, y vale en
    cualquier ambiente: también frena probar en beta sobre una instalación de
    producción. Recibe el motor para que quien llama diga qué base es.
    """
    from sqlalchemy.orm import Session

    from app.tributacion import ambiente

    with Session(motor) as sesion:
        ambiente.reconocer(sesion, settings.SUNAT_ENV)
        motivo = ambiente.choque(sesion, settings.SUNAT_ENV)
    if motivo is None:
        return None
    return Bloqueo(
        "Ambiente",
        motivo,
        "Para producción, instala MINAT en una carpeta de datos nueva. Para seguir probando, "
        "vuelve SUNAT_ENV a lo que era o usa otra instalación.",
    )


def _permisos_del_respaldo(carpeta: Path) -> list[Bloqueo]:
    """El respaldo lleva los comprobantes en claro: que no lo lea cualquiera."""
    from app.core import respaldo

    try:
        otros = respaldo.permisos_abiertos(carpeta)
    except (respaldo.ErrorDeRespaldo, OSError) as error:
        return [
            Bloqueo(
                "Respaldo",
                f"no se pudo revisar quién puede entrar a {carpeta} ({error})",
                "Revísalo a mano, o corre MINAT.exe --proteger-respaldo.",
            )
        ]
    if not otros:
        return []
    return [
        Bloqueo(
            "Respaldo",
            f"además de los que deben, pueden entrar: {', '.join(otros)}",
            "Ahí van los comprobantes con los datos de los clientes. Ciérralo con "
            "MINAT.exe --proteger-respaldo (o python -m scripts.proteger_respaldo "
            "--aplicar).",
        )
    ]


__all__ = ["Bloqueo", "bloqueo_de_ambiente", "bloqueos_de_arranque", "escribible"]
