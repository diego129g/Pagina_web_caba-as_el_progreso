from django.conf import settings
from django.db import models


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
