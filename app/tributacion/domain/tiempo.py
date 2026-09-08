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


def ahora_peru_naive() -> datetime:
    """La misma hora peruana, pero sin la etiqueta de zona.

    Es lo que se guarda en la base, y la razón es de portabilidad, no de
    gusto: las columnas DateTime no llevan zona. SQLite descarta el desfase
    en silencio y guarda la hora de Lima —que es lo correcto—, pero
    PostgreSQL, con TIMESTAMP WITHOUT TIME ZONE, **convierte según la zona
    de la sesión**: en un servidor en UTC, las 11:41 de Lima quedarían
    guardadas como las 16:41.

    Eso no se nota en pruebas y aparece el día que el sistema se muda a un
    VPS: horas de emisión corridas cinco horas y, peor, comparaciones de
    tiempo que empiezan a dar media hora de más —lo suficiente para dar por
    caída una instalación que está reportando bien.

    Guardando siempre la hora de Lima sin zona, los dos motores hacen lo
    mismo y no hay nada que interpretar.
    """
    return ahora_peru().replace(tzinfo=None)


def fecha_emision_peru() -> date:
    return ahora_peru().date()


def hora_emision_peru() -> time:
    return ahora_peru().time().replace(microsecond=0)
