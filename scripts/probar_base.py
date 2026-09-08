"""Prueba el ciclo completo contra la base que le digas. Sirve para PostgreSQL.

    python -m scripts.probar_base                       # la del .env
    python -m scripts.probar_base --url "postgresql+psycopg://usuario:clave@servidor/minat"

MINAT nació sobre SQLite y ahí está probado de sobra. Centralizando varios
negocios en un servidor toca PostgreSQL, y "el código es portable" es una
afirmación que no vale nada hasta que alguien la ejecuta.

Esto la ejecuta: crea el esquema, da de alta un negocio, reserva
correlativos **en paralelo desde varios hilos** —que es donde los motores
de verdad se diferencian—, escribe y lee importes con decimales, guarda y
recupera fechas, y comprueba que el cifrado en reposo sobrevive al viaje.

Al terminar borra lo que creó. Aun así, **no lo apuntes a una base con
datos reales**: se niega a correr si encuentra comprobantes.
"""

from __future__ import annotations

import argparse
import sys
import threading
from decimal import Decimal

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import Base, registrar_modelos
from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.modelos import Negocio
from app.negocios.servicio import crear_negocio, reservar_correlativo, ultimo_correlativo
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.domain.tiempo import ahora_peru_naive

RUC = "20000000001"
CAJAS = 8
POR_CAJA = 5


def _borrar_lo_de_la_prueba(sesion) -> None:
    """Deja la base como estaba.

    Se borra por el ORM y no con un DELETE masivo: así se arrastran las
    series del negocio. Un DELETE directo se estrella contra la clave
    foránea, que es justo la garantía que uno quiere que esté encendida.
    """
    from app.negocios.accesos import Acceso

    negocio = sesion.scalar(select(Negocio).where(Negocio.ruc == RUC))
    if negocio is None:
        return
    sesion.query(Acceso).filter(Acceso.negocio_id == negocio.id).delete()
    sesion.delete(negocio)
    sesion.commit()


def _paso(titulo: str, detalle: str = "", bien: bool = True) -> bool:
    print(f"  [{'OK  ' if bien else 'FALLA'}] {titulo:<44} {detalle}")
    return bien


def probar(url: str) -> int:
    print(f"\nProbando contra: {url.split('@')[-1]}\n")
    motor = create_engine(url, pool_pre_ping=True)
    dialecto = motor.dialect.name
    _paso("Conecta", f"dialecto {dialecto}")

    registrar_modelos()
    Base.metadata.create_all(bind=motor)
    _paso("Crea el esquema", f"{len(Base.metadata.sorted_tables)} tablas")

    Fabrica = sessionmaker(bind=motor, autoflush=False, expire_on_commit=False)
    sesion = Fabrica()
    fallos = 0
    try:
        emitidos = sesion.scalar(select(func.count(ComprobanteEmitido.id))) or 0
        if emitidos:
            print(
                f"\n  Esta base ya tiene {emitidos} comprobante(s). No se prueba encima "
                "de datos reales."
            )
            return 1

        _borrar_lo_de_la_prueba(sesion)

        creado = crear_negocio(
            sesion,
            ruc=RUC,
            razon_social="NEGOCIO DE PRUEBA DE BASE SAC",
            direccion="Jr. Prueba 1",
            ubigeo="210101",
            departamento="PUNO",
            provincia="PUNO",
            distrito="PUNO",
            tasa_igv="10.50",
        )
        negocio = creado.negocio
        _paso("Da de alta un negocio", negocio.ruc)

        # --- decimales: un centimo mal redondeado es un rechazo de SUNAT ---
        sesion.refresh(negocio)
        bien = negocio.tasa_igv == Decimal("10.50") and isinstance(negocio.tasa_igv, Decimal)
        fallos += not _paso("Decimales van y vuelven exactos", f"{negocio.tasa_igv!r}", bien)

        # --- secretos cifrados ---
        negocio.certificado_password = "clave-del-pfx"
        sesion.commit()
        sesion.refresh(negocio)
        bien = negocio.certificado_password == "clave-del-pfx"
        if settings.MINAT_LLAVE_MAESTRA:
            bien = bien and negocio.certificado_password_cifrada.startswith("enc:")
        fallos += not _paso("Cifrado en reposo sobrevive al viaje", "", bien)

        # --- fechas: lo que se guarda es lo que se lee ---
        momento = ahora_peru_naive()
        negocio.creado_en = momento
        sesion.commit()
        sesion.refresh(negocio)
        desfase = abs((negocio.creado_en - momento).total_seconds())
        bien = desfase < 1
        fallos += not _paso(
            "Las horas no se corren",
            f"desfase {desfase:.0f}s (hora de Lima, sin zona)",
            bien,
        )

        # --- lo que de verdad separa un motor de otro ---
        errores: list[str] = []
        numeros: list[int] = []
        cerrojo = threading.Lock()

        def caja() -> None:
            propia = Fabrica()
            try:
                for _ in range(POR_CAJA):
                    n = reservar_correlativo(propia, negocio, TipoComprobante.BOLETA, "B001")
                    with cerrojo:
                        numeros.append(n)
            except Exception as error:
                with cerrojo:
                    errores.append(f"{type(error).__name__}: {error}")
            finally:
                propia.close()

        hilos = [threading.Thread(target=caja) for _ in range(CAJAS)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

        esperados = CAJAS * POR_CAJA
        bien = not errores and sorted(numeros) == list(range(1, esperados + 1))
        fallos += not _paso(
            f"{CAJAS} cajas reservan {esperados} correlativos",
            f"{len(numeros)} entregados, {len(set(numeros))} distintos"
            + (f" · {errores[0]}" if errores else ""),
            bien,
        )

        ultimo = ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")
        fallos += not _paso("El último correlativo cuadra", str(ultimo), ultimo == esperados)

    finally:
        _borrar_lo_de_la_prueba(sesion)
        sesion.close()
        motor.dispose()

    print()
    if fallos:
        print(f"  {fallos} comprobación(es) fallaron sobre {dialecto}.")
    else:
        print(f"  Todo bien sobre {dialecto}. La base sirve para MINAT.")
    return 1 if fallos else 0


def main() -> int:
    analizador = argparse.ArgumentParser(description="Prueba MINAT contra una base")
    analizador.add_argument("--url", default=settings.DATABASE_URL, help="DATABASE_URL a probar")
    args = analizador.parse_args()
    return probar(args.url)


if __name__ == "__main__":
    sys.exit(main())
