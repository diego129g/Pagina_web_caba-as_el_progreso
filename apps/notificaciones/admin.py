from django.contrib import admin

from .models import Dispositivo


@admin.register(Dispositivo)
class DispositivoAdmin(admin.ModelAdmin):
    list_display = ('usuario', 'plataforma', 'creado_at', 'actualizado_at')
    list_filter = ('plataforma',)
    readonly_fields = ('token', 'creado_at', 'actualizado_at')
