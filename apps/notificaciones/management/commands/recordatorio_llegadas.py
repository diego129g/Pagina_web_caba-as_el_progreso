"""Recordatorio diario: quién llega hoy.

Se programa a las 8:00 (hora de Colombia) con deploy/recordatorio-llegadas.timer.
Si ese día no entra ninguna reserva (sin contar las canceladas), no envía nada.

    ./deploy/manage_prod.sh recordatorio_llegadas
    ./deploy/manage_prod.sh recordatorio_llegadas --fecha 2026-12-24 --simular
"""
import datetime

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.notificaciones import push


class Command(BaseCommand):
    help = 'Envía a la app de gestión el aviso de las reservas que llegan hoy.'

    def add_arguments(self, parser):
        parser.add_argument('--fecha', help='Otro día (AAAA-MM-DD), para pruebas. Por defecto, hoy.')
        parser.add_argument('--simular', action='store_true', help='Muestra el aviso sin enviarlo.')

    def handle(self, *args, fecha=None, simular=False, **opciones):
        if fecha:
            try:
                dia = datetime.date.fromisoformat(fecha)
            except ValueError:
                raise CommandError('La fecha debe tener el formato AAAA-MM-DD.')
        else:
            dia = timezone.localdate()

        reservas = push.llegadas_del_dia(dia)
        if not reservas:
            self.stdout.write(f'{dia}: no llega ninguna reserva; no se envía el recordatorio.')
            return

        titulo, texto = push.mensaje_llegadas(reservas)
        if simular:
            self.stdout.write(f'{titulo}\n{texto}')
            return

        enviados = push.enviar_a_todos(titulo, texto, {'tipo': 'llegadas', 'fecha': dia.isoformat()})
        self.stdout.write(f'{dia}: {len(reservas)} llegada(s); aviso enviado a {enviados} teléfono(s).')
