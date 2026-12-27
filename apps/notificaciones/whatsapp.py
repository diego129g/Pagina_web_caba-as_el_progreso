import logging
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction

from apps.reservas.models import Cabana, Tarifa, Extra
from apps.reservas.telefonos import normalizar_telefono

from .models import EnvioWhatsapp

logger = logging.getLogger(__name__)

URL_ENVIO = 'https://www.wasenderapi.com/api/send-message'
MAX_INTENTOS = 4
ESPERA_POR_DEFECTO = 5   # segundos, si WaSender no dice cuánto esperar
ESPERA_MAXIMA = 60       # el plan de prueba pide 60 entre mensajes

# Un solo hilo por proceso: los mensajes salen en orden y sin ráfagas.
_cola = ThreadPoolExecutor(max_workers=1, thread_name_prefix='whatsapp')




def mensaje_reserva_formulario(data):
    cabana = Cabana.objects.get(pk=data.get("cabana_id"))
    tarifa = Tarifa.objects.select_related("plan", "temporada").get(pk=data.get("tarifa_id"))

    nombre = data.get("nombre")
    documento = data.get("documento")
    telefono = data.get("telefono")
    fecha_inicio = data.get("fecha_inicio")
    fecha_fin = data.get("fecha_fin")

    extras_ids = data.getlist('extras') if hasattr(data, 'getlist') else data.get('extras', [])
    if isinstance(extras_ids, str):
        extras_ids = [extras_ids]
    extras = Extra.objects.filter(id__in=extras_ids)

    mensaje = f""" *Hola estoy interesad@ en hacer una reserva*

👤 Nombre: {nombre}
👤 Documento: {documento}
📞 Teléfono: {telefono}
🏡 Cabaña: {cabana.nombre}
🎯 Plan: {tarifa.plan.nombre}
🗓️ Temporada: {tarifa.temporada.nombre}"""

    if extras:
        mensaje += "\n🎁 Extras: " + ", ".join([f'{e.nombre} (${e.precio:,.0f})' for e in extras])

    mensaje += f"""
📅 Entrada: {fecha_inicio}
📅 Salida: {fecha_fin}
"""

    return mensaje






def generar_mensaje_reserva(reserva):
    """Genera el texto completo del mensaje de confirmación."""

    extras = reserva.reservaextra_set.select_related('extra').all()

    mensaje = f"""✅ *Reserva recibida — Cabañas El Progreso*

Hola *{reserva.cliente.nombre}*, recibimos tu solicitud de reserva. Aquí están los detalles:

🏡 *Cabaña:* {reserva.cabana.nombre}
🎯 *Plan:* {reserva.nombre_plan_display()}
🗓️ *Temporada:* {reserva.tarifa.temporada.nombre}
📅 *Entrada:* {reserva.fecha_inicio.strftime('%d/%m/%Y')}
📅 *Salida:* {reserva.fecha_fin.strftime('%d/%m/%Y')}
👤 *Cliente:* {reserva.cliente.nombre}
📄 *Documento:* {reserva.cliente.documento}
📞 *Teléfono:* {reserva.cliente.telefono}"""

    if extras:
        mensaje += "\n\n🎁 *Extras solicitados:*"
        for re in extras:
            mensaje += f"\n  • {re.extra.nombre} x{re.cantidad} — ${re.subtotal():,.0f}"

    mensaje += f"""
💰 *Valor del plan:* ${reserva.total_plan():,.0f}"""

    if extras:
        mensaje += f"\n💰 *Valor extras:* ${reserva.total_extras():,.0f}"

    mensaje += f"""
💰 *Subtotal:* ${reserva.subtotal():,.0f}"""

    if reserva.total is not None:
        mensaje += f"\n💰 *Total:* ${reserva.total:,.0f}"

    if reserva.valor_reserva is not None:
        mensaje += f"\n💵 *Valor con el que reservó:* ${reserva.valor_reserva:,.0f}"

    if reserva.valor_restante() is not None:
        mensaje += f"\n📊 *Valor restante:* ${reserva.valor_restante():,.0f}"

    mensaje += f"""
🔖 *Número de reserva:* #{reserva.id}



¡Gracias por elegirnos! 🌿"""

    return mensaje




def _mensaje_cancelada(reserva):
    return f"""❌ *Reserva Cancelada — Cabañas El Progreso*

Hola *{reserva.cliente.nombre}*, lamentamos informarte que tu reserva *#{reserva.id}* ha sido cancelada.

Si tienes alguna duda o deseas hacer una nueva reserva, escríbenos con gusto te ayudamos. 🌿"""





def generar_url_whatsapp(reserva):
    """Genera URL de WhatsApp con mensaje prellenado (para redirección del cliente)."""
    numero  = settings.WASENDERAPPI_PHONE  
    mensaje = generar_mensaje_reserva(reserva)
    return f"https://wa.me/{numero}?text={urllib.parse.quote(mensaje)}"


def generar_url_whatsapp_formulario(data):
    """Genera URL de WhatsApp con mensaje prellenado a partir de datos del formulario."""
    mensaje = mensaje_reserva_formulario(data)
    numero  = settings.WASENDERAPPI_PHONE
    return f"https://wa.me/{numero}?text={urllib.parse.quote(mensaje)}"


def enviar_whatsapp(telefono, mensaje, reserva):
    """Registra el mensaje y lo envía por WaSender en segundo plano.

    No espera la respuesta: el resultado queda en EnvioWhatsapp y se ve en el
    detalle de la reserva en el panel.
    """
    envio = EnvioWhatsapp(reserva=reserva, telefono=(telefono or '')[:20])
    try:
        envio.telefono = normalizar_telefono(telefono)
    except ValidationError:
        return _terminar(envio, EnvioWhatsapp.Estado.FALLIDO, error='El teléfono del cliente no es válido.')
    if not settings.WASENDERAPPI_API_KEY:
        return _terminar(envio, EnvioWhatsapp.Estado.FALLIDO, error='Falta configurar WASENDERAPPI_API_KEY.')

    envio.save()
    transaction.on_commit(lambda: _cola.submit(_enviar_en_segundo_plano, envio.pk, mensaje))
    return envio


def _terminar(envio, estado, msg_id='', error=''):
    envio.estado = estado
    envio.msg_id = str(msg_id or '')[:50]
    envio.error = error[:255]
    envio.save()
    if estado == EnvioWhatsapp.Estado.FALLIDO:
        logger.error('WhatsApp de la reserva #%s no enviado: %s', envio.reserva_id, error)
    return envio


def _enviar_en_segundo_plano(envio_id, mensaje):
    """Lo que corre en el hilo: nada debe escapar y la conexión se cierra."""
    try:
        envio = EnvioWhatsapp.objects.filter(pk=envio_id).first()
        if envio:  # pudo borrarse junto con la reserva
            _enviar(envio, mensaje)
    except Exception as e:
        logger.exception('Error enviando el WhatsApp %s', envio_id)
        EnvioWhatsapp.objects.filter(pk=envio_id, estado=EnvioWhatsapp.Estado.PENDIENTE).update(
            estado=EnvioWhatsapp.Estado.FALLIDO, error=f'Error interno ({type(e).__name__}).')
    finally:
        connection.close()


def _enviar(envio, mensaje):
    """Envía y, si WaSender pide esperar (429) o no se logró conectar, reintenta.

    Otros fallos no se reintentan: tras un corte a mitad de la respuesta el
    mensaje pudo haber salido, y el cliente lo recibiría dos veces.
    """
    Estado = EnvioWhatsapp.Estado
    for intento in range(1, MAX_INTENTOS + 1):
        # Un mensaje más nuevo de la misma reserva ya dice lo vigente: no
        # enviar una confirmación atrasada después de una cancelación.
        if EnvioWhatsapp.objects.filter(reserva_id=envio.reserva_id, pk__gt=envio.pk).exists():
            return _terminar(envio, Estado.REEMPLAZADO)

        espera = ESPERA_POR_DEFECTO
        try:
            respuesta = requests.post(
                URL_ENVIO,
                headers={'Authorization': f'Bearer {settings.WASENDERAPPI_API_KEY}'},
                json={'to': envio.telefono, 'text': mensaje},
                timeout=(5, 20),
            )
        except requests.exceptions.ConnectTimeout:
            error = 'No se pudo conectar con WaSender.'
        except requests.exceptions.RequestException as e:
            return _terminar(envio, Estado.FALLIDO, error=f'Se cortó la conexión con WaSender ({type(e).__name__}).')
        else:
            try:
                datos = respuesta.json()
            except ValueError:
                datos = {}
            if not isinstance(datos, dict):
                datos = {}

            if respuesta.ok and datos.get('success') is not False:
                info = datos.get('data')
                return _terminar(envio, Estado.ENVIADO, msg_id=info.get('msgId') if isinstance(info, dict) else '')

            error = f"WaSender respondió {respuesta.status_code}: {datos.get('message') or 'sin detalle'}"
            if respuesta.status_code != 429:
                return _terminar(envio, Estado.FALLIDO, error=error)
            try:
                espera = min(max(int(datos.get('retry_after') or espera), 1), ESPERA_MAXIMA)
            except (TypeError, ValueError):
                pass

        if intento < MAX_INTENTOS:
            connection.close()  # no retener la conexión a la base mientras espera
            time.sleep(espera)

    return _terminar(envio, Estado.FALLIDO, error=error)
