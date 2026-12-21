"""Notificaciones push a la app de gestión (Firebase Cloud Messaging).

La clave de la cuenta de servicio NO va en el repositorio: settings lee su
ruta de la variable FIREBASE_CREDENCIALES del .env. Si no está, no se envía
nada (por ejemplo, en desarrollo o en las pruebas).
"""
import logging

from django.conf import settings

logger = logging.getLogger(__name__)

_MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
_app = None


def _firebase():
    """App de firebase_admin, creada una sola vez. None si no hay clave."""
    global _app
    if _app is not None:
        return _app
    ruta = getattr(settings, 'FIREBASE_CREDENCIALES', '')
    if not ruta:
        return None
    import firebase_admin
    from firebase_admin import credentials

    _app = firebase_admin.initialize_app(credentials.Certificate(ruta), name='push-reservas')
    return _app


def formato_rango(inicio, fin):
    """'23 – 24 dic', '30 dic – 2 ene' o '15 dic' si es el mismo día."""
    if inicio == fin:
        return f'{inicio.day} {_MESES[inicio.month - 1]}'
    if inicio.month == fin.month and inicio.year == fin.year:
        return f'{inicio.day} – {fin.day} {_MESES[fin.month - 1]}'
    return f'{inicio.day} {_MESES[inicio.month - 1]} – {fin.day} {_MESES[fin.month - 1]}'


def _nombre_cliente(reserva):
    return reserva.cliente.nombre if reserva.cliente_id else 'Sin cliente'


def mensaje_reserva(reserva, evento):
    """Título y texto del aviso. evento: 'nueva' o 'estado'."""
    fechas = formato_rango(reserva.fecha_inicio, reserva.fecha_fin)
    estado = reserva.get_estado_display().lower()
    if evento == 'nueva':
        titulo = f'Nueva reserva · {reserva.cabana.nombre}'
        texto = f'{_nombre_cliente(reserva)} · {fechas} · {estado}'
    else:
        titulo = f'Reserva {estado} · {reserva.cabana.nombre}'
        texto = f'{_nombre_cliente(reserva)} · {fechas}'
    return titulo, texto


def enviar_a_todos(titulo, texto, data, excluir_token=None):
    """Envía un aviso a todos los teléfonos registrados menos excluir_token.

    Devuelve cuántos teléfonos lo recibieron. Borra los tokens que Firebase
    reporta como inválidos. Lanza las excepciones de Firebase: quien llama
    decide si las ignora.
    """
    from .models import Dispositivo

    tokens = list(Dispositivo.objects.exclude(token=excluir_token or '').values_list('token', flat=True))
    if not tokens:
        return 0
    app = _firebase()
    if app is None:
        logger.info('Push desactivado: falta FIREBASE_CREDENCIALES.')
        return 0

    from firebase_admin import messaging

    enviados = 0
    invalidos = []
    for i in range(0, len(tokens), 500):  # límite de FCM por envío
        lote = tokens[i:i + 500]
        respuesta = messaging.send_each_for_multicast(
            messaging.MulticastMessage(
                tokens=lote,
                notification=messaging.Notification(title=titulo, body=texto),
                data=data,
                android=messaging.AndroidConfig(
                    priority='high',
                    notification=messaging.AndroidNotification(channel_id='reservas'),
                ),
            ),
            app=app,
        )
        for token, r in zip(lote, respuesta.responses):
            if r.success:
                enviados += 1
            elif isinstance(r.exception, (messaging.UnregisteredError, messaging.SenderIdMismatchError)):
                invalidos.append(token)
            else:
                logger.warning('Push a …%s falló: %s', token[-8:], r.exception)
    if invalidos:
        Dispositivo.objects.filter(token__in=invalidos).delete()
    return enviados


def notificar_reserva(reserva, evento, excluir_token=None):
    """Aviso de reserva nueva o cambio de estado.

    Nunca lanza excepciones: un fallo del push no debe afectar la reserva.
    """
    try:
        titulo, texto = mensaje_reserva(reserva, evento)
        enviar_a_todos(
            titulo, texto, {'reserva_id': str(reserva.pk), 'evento': evento}, excluir_token=excluir_token
        )
    except Exception:
        logger.exception('Error enviando el push de la reserva #%s', reserva.pk)


def llegadas_del_dia(fecha):
    """Reservas no canceladas cuya entrada es ese día, por cabaña."""
    from apps.reservas.models import Reserva

    return list(
        Reserva.objects.filter(fecha_inicio=fecha)
        .exclude(estado='cancelada')
        .select_related('cliente', 'cabana')
        .order_by('cabana__nombre', 'id')
    )


def mensaje_llegadas(reservas):
    """Título y texto del recordatorio: una línea por reserva."""
    n = len(reservas)
    titulo = 'Hoy llega 1 reserva' if n == 1 else f'Hoy llegan {n} reservas'
    lineas = []
    for r in reservas:
        linea = f'{r.cabana.nombre}: {_nombre_cliente(r)}'
        if r.fecha_fin == r.fecha_inicio:
            linea += ' (día de sol)'
        if r.estado == 'pendiente':
            linea += ' · pendiente'
        lineas.append(linea)
    return titulo, '\n'.join(lineas)
