"""Guarda el encabezado X-Dispositivo de la petición en curso.

La app manda en cada petición su token de notificaciones; así, cuando una
reserva cambia, el aviso push no se le envía al mismo teléfono que hizo el
cambio. Se usa un ContextVar porque las señales no reciben la petición.
"""
from contextvars import ContextVar

dispositivo_actual: ContextVar[str | None] = ContextVar('dispositivo_actual', default=None)


class DispositivoActualMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        marca = dispositivo_actual.set(request.headers.get('X-Dispositivo') or None)
        try:
            return self.get_response(request)
        finally:
            dispositivo_actual.reset(marca)
