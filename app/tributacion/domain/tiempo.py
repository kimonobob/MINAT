from datetime import date, datetime, time, timedelta, timezone

# Perú mantiene UTC-5 todo el año (no aplica horario de verano), por lo que un
# desfase fijo es exacto y evita depender de la base de datos de zonas horarias
# del sistema operativo.
ZONA_HORARIA_PERU = timezone(timedelta(hours=-5), name="America/Lima")


def ahora_peru() -> datetime:
    """Fecha y hora actuales en hora peruana, independiente del reloj del servidor.

    La fecha de emisión es un dato tributario: si el servidor corre en UTC (lo
    habitual en un VPS), a partir de las 19:00 hora peruana el comprobante
    saldría fechado al día siguiente y SUNAT lo rechazaría por fecha futura.
    """
    return datetime.now(ZONA_HORARIA_PERU)


def fecha_emision_peru() -> date:
    return ahora_peru().date()


def hora_emision_peru() -> time:
    return ahora_peru().time().replace(microsecond=0)
