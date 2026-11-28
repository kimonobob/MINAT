"""El camino que recorre una venta hasta ser un comprobante aceptado.

Esto vivía dentro de la capa de rutas. Estaba bien mientras eran cuatro
funciones; cuando llegó a novecientas líneas, las rutas habían dejado de
ser rutas: adentro había reglas de negocio, orquestación, criptografía y
decisiones sobre correlativos.

El problema no es estético. Una regla escondida en un manejador HTTP no se
puede probar sin levantar un servidor, no se puede reutilizar desde un
script, y no se encuentra cuando hace falta cambiarla.

Acá está el pipeline completo y en un solo sitio:

    componer  ->  calcular  ->  reservar el número  ->  firmar
              ->  empaquetar  ->  enviar a SUNAT  ->  leer el CDR
              ->  registrar

Y las tres reglas que cuestan caro si se implementan dos veces y distinto:

1. El XML que se guarda es **el mismo** que se envió, byte a byte. La firma
   cubre esos octetos y no otros.
2. Un envío caído deja el comprobante **pendiente**, no perdido: el número
   ya se gastó y hay que poder reintentar.
3. Un rechazo queda registrado con su código, porque es lo único que
   explica después por qué ese número tiene un hueco.

Sobre `HTTPException`: sigue usándose acá en vez de excepciones propias.
Es una concesión deliberada —convertir cada error en una excepción de
dominio y mapearla en la ruta sería más limpio y son unas cuarenta— pero
mientras el único consumidor sea la API, cambiarlo movería código sin
cambiar comportamiento. Cuando haya un segundo consumidor (una tarea de
fondo, una cola), ese es el momento y no antes.
"""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.registro import obtener
from app.negocios.comprobantes import anotar_constancia, marcar_rechazado, registrar
from app.negocios.consultas import buscar_comprobante, comprobante_con_referencia, nota_que_anula
from app.negocios.en_curso import soltar_turno, tomar_turno
from app.negocios.modelos import Negocio
from app.negocios.servicio import ErrorDeNegocio, reservar_correlativo, ultimo_correlativo
from app.tributacion import ambiente, cambio
from app.tributacion.almacen import guardar_cdr, guardar_xml
from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.comprobante import Comprobante, ComprobanteCalculado
from app.tributacion.domain.enums import Moneda, TipoComprobante
from app.tributacion.domain.item import ComprobanteItem
from app.tributacion.domain.nota import NotaCredito
from app.tributacion.domain.solicitud import SolicitudComprobante, SolicitudNotaCredito
from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat.cdr import (
    ErrorDeCDR,
    clasificar,
    discrepancia_de_comprobante,
    fallo_definitivo,
    leer_cdr,
)
from app.tributacion.sunat.cliente_soap import (
    URL_BETA,
    URL_PRODUCCION,
    Credenciales,
    ErrorDeEnvio,
    RechazoSunat,
    cliente_para,
)
from app.tributacion.sunat.empaquetado import (
    ErrorDeEmpaquetado,
    codificar,
    empaquetar,
    extraer_xml,
    nombre_zip,
)
from app.tributacion.sunat.firma import CertificadoDigital, ErrorDeFirma, firmar_xml
from app.tributacion.sunat.representacion import resumen_de_firma
from app.tributacion.sunat.xml_builder import generar_xml, nombre_archivo, numeracion

registro = obtener("emision")


def componer(
    negocio: Negocio,
    solicitud: SolicitudComprobante,
    numero: int,
    sesion: Session | None = None,
) -> Comprobante:
    """Arma el comprobante: lo del negocio + lo de la solicitud.

    El emisor, el establecimiento y el número los pone MINAT. La caja solo
    aporta qué se vendió y a quién.

    Las reglas del dominio (serie que no corresponde al tipo, factura sin
    RUC…) se traducen a 422: son datos que el emisor puede corregir, no
    fallos del servicio.
    """
    try:
        return _construir(negocio, solicitud, numero, _tipo_cambio_de(solicitud, sesion))
    except (ValidationError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error


def _tipo_cambio_de(solicitud: SolicitudComprobante, sesion: Session | None) -> Decimal | None:
    """El tipo de cambio que rige, buscándolo solo si de verdad hace falta.

    Manda el que trajo la solicitud: quien lo mandó tiene un motivo —su
    sistema ya lo sabía, o el servicio estaba caído— y además se guarda,
    para que la siguiente factura del mismo día use exactamente el mismo.

    Si no vino, se consulta. Y si no se puede consultar, se dice y no se
    emite: es preferible una factura que no salió a una factura en dólares
    con un tipo de cambio inventado, que declara mal el IGV y no se puede
    corregir sin una nota de crédito.
    """
    if solicitud.moneda is Moneda.PEN:
        # Descartarlo en silencio sería lo peor: quien lo mandó cree que se
        # está aplicando. Casi siempre significa que armó la venta pensando
        # en otra moneda y se olvidó de cambiarla.
        if solicitud.tipo_cambio is not None:
            raise ValueError(
                "Una venta en soles no lleva tipo de cambio: no hay nada que convertir. "
                "Si la venta es en otra moneda, mándala en `moneda`"
            )
        return None
    if solicitud.tipo_cambio is not None:
        if sesion is not None:
            cambio.registrar_a_mano(sesion, fecha_emision_peru(), solicitud.tipo_cambio)
        return solicitud.tipo_cambio
    if sesion is None:
        raise ValueError(
            f"Un comprobante en {solicitud.moneda.value} necesita el tipo de cambio del día"
        )
    try:
        return cambio.consultar(sesion, fecha_emision_peru()).venta
    except cambio.ErrorDeTipoCambio as error:
        raise ValueError(str(error)) from error


def _con_tasa_del_negocio(item: ComprobanteItem, tasa: Decimal) -> ComprobanteItem:
    """Completa la tasa de IGV del ítem con la que tiene configurada el negocio.

    Manda el ítem si trae la suya: en una misma carta puede haber platos a
    una tasa especial y otra cosa a la general, y la caja tiene que poder
    decirlo línea por línea.

    Si no la trae —que es el caso normal— rige la del negocio. Por eso no
    se puede confiar en el valor por defecto del modelo: sería 18% para
    todos, incluido el negocio configurado a otra tasa.
    """
    if "tasa_igv" in item.model_fields_set:
        return item
    return item.model_copy(update={"tasa_igv": tasa})


def _construir(
    negocio: Negocio,
    solicitud: SolicitudComprobante,
    numero: int,
    tipo_cambio: Decimal | None = None,
) -> Comprobante:
    return Comprobante(
        tipo=solicitud.tipo,
        serie=solicitud.serie,
        numero=numero,
        moneda=solicitud.moneda,
        tipo_cambio=tipo_cambio,
        tipo_operacion=solicitud.tipo_operacion,
        forma_pago=solicitud.forma_pago,
        emisor=negocio.como_emisor(),
        establecimiento=negocio.establecimiento_principal(),
        cliente=solicitud.cliente,
        items=[
            _con_tasa_del_negocio(item, negocio.tasa_igv_en(fecha_emision_peru()))
            for item in solicitud.items
        ],
        observaciones=solicitud.observaciones,
    )


def calcular(comprobante: Comprobante) -> ComprobanteCalculado:
    """Calcula, traduciendo las reglas del documento a 422.

    Las validaciones que corren en el motor —tasa única, por ejemplo— son
    datos que el emisor puede corregir, no fallos del servicio. Sin esto
    salían como 500 y el mensaje útil se perdía en el camino.
    """
    try:
        return TaxCalculator().calcular(comprobante)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error


def previsualizar(
    negocio: Negocio, sesion: Session, solicitud: SolicitudComprobante
) -> ComprobanteCalculado:
    """Compone el comprobante SIN consumir el correlativo.

    Muestra el número que *tocaría*, para que la vista previa coincida con
    lo que se emitiría. Reservarlo aquí dejaría un hueco cada vez que
    alguien recalcula un pedido.
    """
    try:
        siguiente = ultimo_correlativo(sesion, negocio, solicitud.tipo, solicitud.serie) + 1
    except ErrorDeNegocio as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return calcular(componer(negocio, solicitud, siguiente, sesion))


def _revisar_antes_de_gastar_numero(
    negocio: Negocio, sesion: Session, solicitud: SolicitudComprobante
) -> None:
    """Las reglas del documento, antes de reservar el correlativo.

    Reservar es irreversible: el número se gasta aunque después falle todo,
    y eso está bien cuando lo que falla es el envío —un hueco en la
    numeración SUNAT lo admite, un duplicado no—. Pero un comprobante que
    ni siquiera podía emitirse no debería costar un número.

    Todo lo que se puede saber sin el correlativo (serie que no
    corresponde al tipo, factura sin RUC, dos tasas de IGV, boleta de más
    de S/ 700 sin documento) se revisa acá. Se calcula entero, porque hay
    reglas que dependen del total.
    """
    siguiente = ultimo_correlativo(sesion, negocio, solicitud.tipo, solicitud.serie) + 1
    try:
        TaxCalculator().calcular(componer(negocio, solicitud, siguiente, sesion))
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error


def _revisar_ambiente(sesion: Session) -> None:
    """Una instalación emite en un solo ambiente: pruebas o producción.

    La barrera del arranque ya lo frena; esto es por si alguien cambió el
    ambiente con MINAT en marcha. Y la primera emisión es la que lo anota
    (`app/tributacion/ambiente.py`).
    """
    motivo = ambiente.choque(sesion, settings.SUNAT_ENV)
    if motivo:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=motivo)
    ambiente.anotar_si_falta(sesion, settings.SUNAT_ENV)


def _revisar_licencia(negocio: Negocio) -> None:
    """El candado de cobro: sin suscripción vigente, no se emite.

    Es "bloqueo suave": solo frena emitir comprobantes NUEVOS. Ver y
    exportar lo ya emitido sigue abierto (eso se maneja en otras rutas), así
    que el negocio nunca pierde acceso a sus propios registros -eso sería un
    problema legal-, solo deja de operar hasta ponerse al día.

    Se exige en producción salvo que `MINAT_EXIGIR_LICENCIA` diga otra cosa
    (ver `settings.exige_licencia`). En beta no se revisa nada y todo emite
    como siempre.
    """
    if not settings.exige_licencia:
        return
    from app.core import licencia

    if not licencia.puede_emitir(negocio):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                "La suscripción de este negocio venció. No se pueden emitir comprobantes "
                "nuevos hasta renovarla; lo ya emitido se puede ver y exportar. "
                "Contacta a MINAT para reactivarla."
            ),
        )


def _revisar_respaldo() -> None:
    """En producción no se gasta un número sin respaldo configurado.

    Si el equipo del local se pierde sin respaldo, se pierde la numeración y
    MINAT volvería a emitir números ya usados; además se van los XML y las
    constancias que hay obligación de conservar. Antes MINAT avisaba y
    seguía. Solo frena lo NUEVO: reintentar e informar lo ya emitido sigue,
    porque dejarlo sin informar sería la infracción.
    """
    if not settings.en_produccion or settings.MINAT_RESPALDO_RUTA.strip():
        return
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=(
            "Producción necesita respaldo: configura MINAT_RESPALDO_RUTA con una carpeta "
            "que salga de este equipo (OneDrive, Drive, un disco de red). Sin respaldo, "
            "perder esta PC es perder la numeración y los comprobantes."
        ),
    )


def emitir(
    negocio: Negocio, sesion: Session, solicitud: SolicitudComprobante
) -> ComprobanteCalculado:
    """Compone el comprobante consumiendo el correlativo de verdad."""
    _revisar_respaldo()
    _revisar_licencia(negocio)
    _revisar_ambiente(sesion)
    _revisar_antes_de_gastar_numero(negocio, sesion, solicitud)
    try:
        numero = reservar_correlativo(sesion, negocio, solicitud.tipo, solicitud.serie)
    except ErrorDeNegocio as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return calcular(componer(negocio, solicitud, numero, sesion))


def certificado_de(negocio: Negocio) -> CertificadoDigital:
    """Certificado del negocio.

    Cada inquilino firma con el suyo; nunca se comparte. Si el negocio aún
    no lo tiene cargado se usa el del `.env`, que es una comodidad de
    desarrollo y no debería sobrevivir a la primera instalación real.
    """
    ruta = negocio.certificado_ruta or settings.CERTIFICATE_PATH
    clave = negocio.certificado_password or settings.CERTIFICATE_PASSWORD
    if not ruta:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"El negocio {negocio.ruc} no tiene certificado digital cargado. "
                "Para desarrollo puedes generar uno con: "
                "python -m scripts.certificado_pruebas --ruc <RUC>"
            ),
        )
    try:
        return CertificadoDigital.desde_pfx(ruta, clave or None)
    except ErrorDeFirma as error:
        # El motivo completo —que incluye la ruta en el servidor— va al
        # registro, no a la respuesta. Un negocio no tiene por qué saber
        # cómo se llama la carpeta donde están los certificados de los
        # demás; con la convención (un .pfx por RUC) eso es media pista.
        registro.error("No se pudo abrir el certificado de %s: %s", negocio.ruc, error)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"No se pudo abrir el certificado digital del negocio {negocio.ruc}. "
                "Revisa que el archivo esté cargado y que la contraseña sea la correcta."
            ),
        ) from error


AMBIENTES = ("simulado", "beta", "produccion")


def conexion(negocio: Negocio) -> tuple[Credenciales, str]:
    """Credenciales del negocio y dirección de la SUNAT a la que se envía.

    Producción tiene dos candados: SUNAT_ENV=produccion y además
    SUNAT_ALLOW_PRODUCTION=true. Y un ambiente que no es uno de los tres no
    emite: antes cualquier valor distinto de "beta" era producción, así que
    un error de tipeo mandaba comprobantes reales.
    """
    ambiente = settings.SUNAT_ENV.strip().lower()
    if ambiente not in AMBIENTES:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"SUNAT_ENV={settings.SUNAT_ENV!r} no es un ambiente válido "
                f"({', '.join(AMBIENTES)}). Por seguridad no se emite nada."
            ),
        )
    if ambiente == "simulado":
        from app.tributacion.sunat.simulado import URL_SIMULADA

        return Credenciales.beta(negocio.ruc), URL_SIMULADA
    if ambiente == "beta":
        return (
            Credenciales(
                ruc=negocio.ruc,
                usuario=settings.SUNAT_BETA_USERNAME,
                password=settings.SUNAT_BETA_PASSWORD,
            ),
            settings.SUNAT_BETA_URL or URL_BETA,
        )
    if not settings.SUNAT_ALLOW_PRODUCTION:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Producción está bloqueada en esta instalación: falta "
                "SUNAT_ALLOW_PRODUCTION=true. Se habilita a propósito, después de "
                "revisar el certificado, la clave SOL y la inscripción del negocio."
            ),
        )
    from app.core import secretos

    if not secretos.hay_llave():
        # Sin llave maestra, la clave SOL y la del certificado se guardan en
        # claro (cómodo en desarrollo). Con datos reales de un contribuyente,
        # no: producción no se habilita sin MINAT_LLAVE_MAESTRA.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Producción necesita MINAT_LLAVE_MAESTRA: sin ella la clave SOL y la del "
                "certificado quedarían guardadas sin cifrar."
            ),
        )
    usuario = negocio.sunat_usuario or settings.SUNAT_USER
    password = negocio.sunat_password or settings.SUNAT_PASSWORD
    if not usuario or not password:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"El negocio {negocio.ruc} no tiene clave SOL configurada; "
                "sin ella no se puede emitir en producción"
            ),
        )
    return (
        Credenciales(ruc=negocio.ruc, usuario=usuario, password=password),
        settings.SUNAT_PRODUCCION_URL or URL_PRODUCCION,
    )


def archivo_de(calculado: ComprobanteCalculado) -> tuple[str, str]:
    xml = nombre_archivo(calculado)
    return xml, nombre_zip(xml)


@contextmanager
def turno(negocio: Negocio, sesion: Session, referencia: str | None):
    """Toma el turno para emitir esa venta, y lo suelta al terminar.

    Cierra la ventana que la referencia sola no cubre: dos peticiones
    simultáneas de la misma venta. Sin esto, las dos pasan el control de
    duplicados, las dos gastan un correlativo y las dos llegan a SUNAT; la
    segunda choca contra el índice único **después** de haber emitido, y
    queda un comprobante aceptado que no está en el registro.

    Quien pierde la carrera recibe un 409 en milisegundos, sin haber
    gastado un número ni haber hablado con SUNAT.
    """
    if not tomar_turno(sesion, negocio, referencia):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Esa misma venta se está emitiendo en este momento. "
                "Espera unos segundos: si ya salió, el reintento te devolverá "
                "el mismo comprobante en vez de emitir otro."
            ),
        )
    try:
        yield
    finally:
        soltar_turno(sesion, negocio, referencia)


def ya_emitida(negocio: Negocio, sesion: Session, referencia: str | None) -> dict | None:
    """Lo que ya se emitió para esa venta, si es que se emitió.

    El caso real: la caja del local pide emitir, se corta la conexión antes
    de que llegue la respuesta y la cajera vuelve a darle a cobrar. Sin
    esto, el cliente se lleva dos boletas de la misma comida y las dos
    quedan informadas a SUNAT.

    Un comprobante rechazado no se guarda con su referencia, así que ese sí
    se puede volver a emitir con los datos corregidos —que es justo lo que
    hay que hacer con un rechazo—.
    """
    if not referencia:
        return None
    fila = comprobante_con_referencia(sesion, negocio, referencia)
    if fila is None:
        return None
    return {
        "estado": fila.estado,
        "aceptado": fila.aceptado,
        "codigo": fila.codigo_sunat,
        "descripcion": fila.descripcion_sunat,
        "comprobante": fila.numeracion,
        "ambiente": settings.SUNAT_ENV,
        "observaciones": fila.observaciones,
        "hash": fila.hash_firma,
        "xml": {"guardado_en": fila.xml_archivo},
        "cdr": {"guardado_en": fila.cdr_archivo},
        # La señal para quien llamó: no se emitió nada nuevo, esta ya estaba.
        "repetida": True,
    }


def firmar_enviar_y_registrar(
    negocio: Negocio,
    sesion: Session,
    calculado: ComprobanteCalculado,
    certificado: CertificadoDigital,
    credenciales: Credenciales,
    url: str,
    referencia_externa: str | None = None,
) -> dict:
    """Firma, empaqueta, manda a SUNAT, lee la constancia y registra.

    Es el mismo camino para una venta y para una nota de crédito: cambia el
    documento que entra, no lo que hay que hacer con él. Tenerlo en un solo
    sitio importa más de lo que parece - acá viven las reglas que cuestan
    caro si se implementan dos veces y distinto: que el XML que se guarda
    sea el MISMO que se envió, que un envío caído deje el comprobante
    pendiente en vez de perderlo, y que un rechazo quede registrado con su
    código.

    El registro se escribe ANTES de hablar con SUNAT, como pendiente, y
    cada desenlace lo actualiza. Antes se escribía después de la respuesta,
    y entonces un proceso que moría esperando a SUNAT dejaba el número
    gastado y el XML en disco, pero ninguna fila: nada lo reintentaba y el
    comprobante desaparecía del panel. Ahora lo peor que puede pasar es un
    pendiente, y de eso se encarga el reintento.
    """
    archivo, paquete_nombre = archivo_de(calculado)
    firmado = firmar_xml(generar_xml(calculado), certificado)
    # Se guardan los MISMOS bytes que van dentro del ZIP, con la declaración
    # ya ajustada a ISO-8859-1: un archivo distinto al enviado no sirve de
    # respaldo, porque la firma cubre esos octetos y no otros.
    xml_guardado = str(guardar_xml(archivo, codificar(firmado), negocio))
    resumen_firma = resumen_de_firma(firmado)
    paquete = empaquetar(archivo, firmado)

    fila = registrar(
        negocio,
        calculado,
        constancia=None,
        xml_archivo=xml_guardado,
        hash_firma=resumen_firma,
        referencia_externa=referencia_externa,
    )
    sesion.add(fila)
    sesion.commit()

    try:
        respuesta = cliente_para(credenciales, url).enviar_comprobante(paquete_nombre, paquete)
    except RechazoSunat as rechazo:
        if not fallo_definitivo(rechazo.codigo):
            # SUNAT no pudo procesarlo (0100-0999) o contestó algo que no se
            # entiende: no dice que el comprobante esté mal. Sigue pendiente,
            # con el motivo anotado, y el reintento lo vuelve a mandar con el
            # mismo número.
            fila.codigo_sunat = rechazo.codigo
            fila.descripcion_sunat = rechazo.mensaje[:500]
            sesion.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=(
                    f"SUNAT no pudo procesar {numeracion(calculado)} todavía "
                    f"[{rechazo.codigo}]: {rechazo.mensaje}. Quedó pendiente y MINAT "
                    "lo reenvía solo con el mismo número."
                ),
            ) from rechazo
        marcar_rechazado(fila, rechazo.codigo, rechazo.mensaje)
        sesion.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "estado": "rechazado",
                "tipo": clasificar(rechazo.codigo).value,
                "codigo": rechazo.codigo,
                "mensaje": rechazo.mensaje,
                "comprobante": numeracion(calculado),
            },
        ) from rechazo
    except ErrorDeEnvio as error:
        # El comprobante se emitió y consumió su número, pero SUNAT no lo
        # tiene. Ya está registrado como pendiente: el panel lo muestra y el
        # reintento lo vuelve a mandar.
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    try:
        nombre_cdr, cdr = extraer_xml(respuesta.contenido_zip)
        constancia = leer_cdr(cdr)
        constancia.estado  # noqa: B018 - un código fuera de rango revienta acá
    except (ErrorDeEmpaquetado, ErrorDeCDR) as error:
        # SUNAT contestó, pero no algo que se pueda leer: no se sabe si lo
        # aceptó. Sigue pendiente; el reintento pregunta o reenvía.
        fila.descripcion_sunat = f"Respuesta de SUNAT ilegible: {error}"[:500]
        sesion.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"SUNAT respondió algo que no se pudo leer ({error}). "
                f"{numeracion(calculado)} quedó pendiente y se vuelve a consultar solo."
            ),
        ) from error
    motivo = discrepancia_de_comprobante(
        constancia,
        nombre_cdr,
        ruc=negocio.ruc,
        tipo=calculado.comprobante.tipo.value,
        serie=fila.serie,
        numero=fila.numero,
    )
    if motivo:
        # La misma regla que en el reintento: una constancia que no es de este
        # comprobante no se anota ni se guarda. Sigue pendiente y el reintento
        # consulta o reenvía; lo peor que pasa es esperar a la de verdad.
        fila.descripcion_sunat = f"Constancia que no corresponde: {motivo}"[:500]
        sesion.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"La constancia que devolvió SUNAT no es de {numeracion(calculado)}: "
                f"{motivo}. Quedó pendiente y MINAT la vuelve a consultar sola."
            ),
        )
    destino = guardar_cdr(respuesta.nombre_zip, respuesta.contenido_zip, negocio)
    anotar_constancia(fila, constancia, str(destino))
    sesion.commit()

    cuerpo = {
        "estado": constancia.estado.value,
        "aceptado": constancia.aceptado,
        "codigo": constancia.codigo,
        "descripcion": constancia.descripcion,
        "comprobante": constancia.comprobante or numeracion(calculado),
        "ambiente": settings.SUNAT_ENV,
        "observaciones": [
            {"codigo": o.codigo, "descripcion": o.descripcion} for o in constancia.observaciones
        ],
        "archivo": archivo,
        "xml": {"guardado_en": xml_guardado},
        "hash": resumen_firma,
        "cdr": {"archivo": nombre_cdr, "guardado_en": str(destino)},
    }
    if not constancia.aceptado:
        cuerpo["reemitir_con_otro_numero"] = constancia.consume_numeracion(
            calculado.comprobante.tipo
        )
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=cuerpo)
    return cuerpo


def original_de(negocio: Negocio, sesion: Session, solicitud: SolicitudNotaCredito):
    """El comprobante que la nota corrige, con todas sus objeciones.

    Cuatro cosas tienen que ser ciertas antes de gastar un correlativo:
    que exista, que sea de este negocio, que SUNAT lo haya aceptado, y que
    no esté anulado ya. Ninguna se puede comprobar después.
    """
    afectado = solicitud.afectado
    original = buscar_comprobante(sesion, negocio, afectado.serie, afectado.numero)
    if original is None or original.tipo != afectado.tipo.value:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"{negocio.razon_social} no emitió el comprobante "
                f"{afectado.numeracion}. Una nota de crédito solo puede corregir "
                "algo que existe en este registro."
            ),
        )
    if original.estado == "rechazado":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"{afectado.numeracion} fue rechazado por SUNAT, así que nunca existió "
                "como comprobante: no hay nada que anular. Vuelve a emitir la venta corregida."
            ),
        )
    if original.estado == "pendiente":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{afectado.numeracion} todavía no llegó a SUNAT: está pendiente de envío. "
                "No se puede anular algo que SUNAT aún no recibió; primero hay que "
                "reintentar el envío."
            ),
        )
    ya = nota_que_anula(sesion, negocio, afectado.numeracion_con_tipo)
    if ya is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{afectado.numeracion} ya fue anulado con la nota de crédito "
                f"{ya.numeracion}. Anularlo dos veces sería informarle a SUNAT una "
                "devolución que no ocurrió."
            ),
        )
    return original


def _items_del_original(original) -> list[ComprobanteItem]:
    """Copia las líneas del comprobante que se anula.

    Se reconstruyen desde lo guardado y no desde lo que mande la caja: la
    nota tiene que anular exactamente lo que se emitió. Un céntimo de
    diferencia deja al cliente con una devolución que no cuadra.

    `precio_unitario` sale del precio de venta unitario que quedó
    registrado —el que ya tiene repartido cualquier descuento—, así que la
    nota reproduce el importe final sin volver a aplicarlo.
    """
    return [
        ComprobanteItem(
            codigo=linea["codigo"],
            descripcion=linea["descripcion"],
            unidad_medida=linea["unidad_medida"],
            cantidad=Decimal(linea["cantidad"]),
            precio_unitario=Decimal(linea["precio_unitario"]),
            afectacion_igv=linea["afectacion_igv"],
            tasa_igv=Decimal(linea["tasa_igv"]),
        )
        for linea in original.items
    ]


def componer_nota(
    negocio: Negocio, solicitud: SolicitudNotaCredito, original, numero: int
) -> Comprobante:
    """Arma la nota: lo del negocio, lo del original y el motivo."""
    try:
        return Comprobante(
            tipo=TipoComprobante.NOTA_CREDITO,
            serie=solicitud.serie,
            numero=numero,
            moneda=Moneda(original.moneda),
            # El de la factura original, no el de hoy: la nota revierte
            # aquel importe en soles, no uno recalculado a otra fecha.
            tipo_cambio=(Decimal(original.tipo_cambio) if original.tipo_cambio else None),
            emisor=negocio.como_emisor(),
            establecimiento=negocio.establecimiento_principal(),
            # El cliente es el del comprobante original, siempre. Una nota a
            # nombre de otro no corrige nada.
            cliente=Cliente(
                tipo_documento=original.cliente_tipo_documento,
                numero_documento=original.cliente_numero_documento,
                nombre_razon_social=original.cliente_nombre,
            ),
            items=solicitud.items or _items_del_original(original),
            nota=NotaCredito(
                tipo_nota=solicitud.tipo_nota,
                motivo=solicitud.motivo,
                afectado=solicitud.afectado,
            ),
        )
    except (ValidationError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error


def emitir_la_nota(negocio: Negocio, sesion: Session, solicitud, original) -> dict:
    _revisar_respaldo()
    certificado = certificado_de(negocio)
    credenciales, url = conexion(negocio)

    # Igual que en una venta: lo que se puede saber sin gastar el número, se
    # sabe antes de gastarlo.
    siguiente = (
        ultimo_correlativo(sesion, negocio, TipoComprobante.NOTA_CREDITO, solicitud.serie) + 1
    )
    calcular(componer_nota(negocio, solicitud, original, siguiente))

    try:
        numero = reservar_correlativo(
            sesion, negocio, TipoComprobante.NOTA_CREDITO, solicitud.serie
        )
    except ErrorDeNegocio as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error

    calculado = calcular(componer_nota(negocio, solicitud, original, numero))
    return firmar_enviar_y_registrar(
        negocio,
        sesion,
        calculado,
        certificado,
        credenciales,
        url,
        referencia_externa=solicitud.referencia_externa,
    )


__all__ = [
    "calcular",
    "certificado_de",
    "componer",
    "componer_nota",
    "conexion",
    "emitir",
    "emitir_la_nota",
    "firmar_enviar_y_registrar",
    "original_de",
    "previsualizar",
    "turno",
    "ya_emitida",
]
