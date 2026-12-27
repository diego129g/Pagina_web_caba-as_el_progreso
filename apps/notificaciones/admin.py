from django.contrib import admin

from .models import Dispositivo, EnvioWhatsapp


@admin.register(Dispositivo)
class DispositivoAdmin(admin.ModelAdmin):
    list_display = ('usuario', 'plataforma', 'creado_at', 'actualizado_at')
    list_filter = ('plataforma',)
    readonly_fields = ('token', 'creado_at', 'actualizado_at')


@admin.register(EnvioWhatsapp)
class EnvioWhatsappAdmin(admin.ModelAdmin):
    list_display = ('reserva', 'telefono', 'estado', 'error', 'creado_at')
    list_filter = ('estado', 'creado_at')
    readonly_fields = ('reserva', 'telefono', 'estado', 'msg_id', 'error', 'creado_at', 'actualizado_at')

    def has_add_permission(self, request):
        return False
