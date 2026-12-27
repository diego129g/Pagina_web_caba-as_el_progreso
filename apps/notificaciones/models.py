from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Dispositivo(models.Model):
    """Teléfono con la app de gestión que recibe notificaciones push.

    El token lo entrega Firebase Cloud Messaging a la app; la app lo registra
    al iniciar sesión y lo da de baja al cerrarla.
    """

    token = models.CharField(max_length=512, unique=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='dispositivos'
    )
    plataforma = models.CharField(max_length=20, default='android')
    creado_at = models.DateTimeField(auto_now_add=True)
    actualizado_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Dispositivo'
        verbose_name_plural = 'Dispositivos'

    def __str__(self):
        return f'{self.usuario} · {self.plataforma} · …{self.token[-8:]}'


class EnvioWhatsapp(models.Model):
    """Resultado de cada WhatsApp enviado al cliente de una reserva."""

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Enviando'
        ENVIADO = 'enviado', 'Enviado'
        FALLIDO = 'fallido', 'No enviado'
        REEMPLAZADO = 'reemplazado', 'Reemplazado por uno más reciente'

    reserva = models.ForeignKey(
        'reservas.Reserva', on_delete=models.CASCADE, related_name='envios_whatsapp'
    )
    telefono = models.CharField(max_length=20)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    # Id de WaSender, para consultar después qué pasó con el mensaje.
    msg_id = models.CharField(max_length=50, blank=True)
    error = models.CharField(max_length=255, blank=True)
    creado_at = models.DateTimeField(auto_now_add=True)
    actualizado_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Envío de WhatsApp'
        verbose_name_plural = 'Envíos de WhatsApp'
        ordering = ['-id']

    def __str__(self):
        return f'Reserva #{self.reserva_id} · {self.get_estado_display()}'

    @property
    def interrumpido(self):
        """Quedó a medias: el servidor se reinició mientras se enviaba."""
        return (
            self.estado == self.Estado.PENDIENTE
            and timezone.now() - self.creado_at > timedelta(minutes=10)
        )
