import logging

from django.db import transaction
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics
from apps.reservas.models import Reserva,Plan,Cabana,Extra,Temporada,Tarifa,Cliente
from apps.reservas.serializers import ReservaSerializer,PlanSerializer,CabanaSerializer,ExtraSerializer,TemporadaSerializer,TarifaSerializer,ClienteSerializer
from rest_framework.exceptions import ValidationError
from django.db.models import ProtectedError
from apps.notificaciones.whatsapp import _mensaje_cancelada, enviar_whatsapp, generar_mensaje_reserva

logger = logging.getLogger(__name__)


class PlanDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Plan.objects.all()
    serializer_class = PlanSerializer

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            raise ValidationError(
                'No se puede eliminar: este plan tiene tarifas asociadas.'
            )
class ReservaListCreateAPIView(generics.ListCreateAPIView):
    queryset = Reserva.objects.select_related('cliente', 'cabana', 'tarifa').all()
    serializer_class = ReservaSerializer
    filterset_fields = ['estado', 'cabana', 'cliente', 'fecha_inicio']

    def perform_create(self, serializer):
        # Reserva y extras en una sola transacción: si falla un extra no
        # queda una reserva a medias ni se avisa al cliente.
        with transaction.atomic():
            reserva = serializer.save()

        # Igual que el panel web (ReservaService.crear_reserva): avisar al
        # cliente por WhatsApp cuando ya están guardados los extras. Fuera de
        # la transacción porque es I/O externo, y un fallo del envío no
        # debe impedir crear la reserva.
        try:
            enviar_whatsapp(reserva.cliente.telefono, generar_mensaje_reserva(reserva), reserva=reserva)
        except Exception:
            logger.exception("Error notificando por WhatsApp la reserva #%s", reserva.id)

class ReservaDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Reserva.objects.select_related('cliente', 'cabana', 'tarifa').all()
    serializer_class = ReservaSerializer

    def perform_update(self, serializer):
        reserva = serializer.instance
        # De la base y no de la instancia: ReservaSerializer.validate() ya
        # le copió los valores nuevos para validar.
        estado_anterior = Reserva.objects.filter(pk=reserva.pk).values_list('estado', flat=True).first()
        # El aviso se envía aquí, con los extras ya actualizados; la señal
        # no debe enviar otro.
        reserva._skip_notificacion = True
        with transaction.atomic():
            reserva = serializer.save()

        # Igual que el panel web (ReservaService.editar_reserva): si la reserva
        # queda confirmada se reenvía el resumen (por si cambiaron fechas,
        # cabaña, extras...); si pasa a cancelada se avisa la cancelación.
        try:
            if reserva.estado == 'confirmada':
                mensaje = generar_mensaje_reserva(reserva)
            elif reserva.estado == 'cancelada' and estado_anterior != 'cancelada':
                mensaje = _mensaje_cancelada(reserva)
            else:
                mensaje = None
            if mensaje:
                enviar_whatsapp(reserva.cliente.telefono, mensaje, reserva=reserva)
        except Exception:
            logger.exception("Error notificando por WhatsApp la reserva #%s", reserva.id)

class PlanListCreateView(generics.ListCreateAPIView):
    queryset = Plan.objects.all()
    serializer_class = PlanSerializer



class CabanaListCreateView(generics.ListCreateAPIView):
    queryset = Cabana.objects.all()
    serializer_class = CabanaSerializer

class CabanaDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Cabana.objects.all()
    serializer_class = CabanaSerializer

class ExtraListCreateView(generics.ListCreateAPIView):
    queryset = Extra.objects.all()
    serializer_class = ExtraSerializer

class ExtraDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Extra.objects.all()
    serializer_class = ExtraSerializer

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            raise ValidationError(
                'No se puede eliminar: este extra está asociado a reservas.'
            )

class TemporadaListCreateView(generics.ListCreateAPIView):
    queryset = Temporada.objects.all()
    serializer_class = TemporadaSerializer

class TemporadaDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Temporada.objects.all()
    serializer_class = TemporadaSerializer

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            raise ValidationError(
                'No se puede eliminar: esta temporada tiene tarifas asociadas.'
            )

class TarifaListCreateView(generics.ListCreateAPIView):
    queryset = Tarifa.objects.select_related('plan', 'temporada').all()
    serializer_class = TarifaSerializer

class TarifaDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Tarifa.objects.select_related('plan', 'temporada').all()
    serializer_class = TarifaSerializer


class ClienteListCreateView(generics.ListCreateAPIView):
    """Lista y crea clientes.

    - ?documento=123 busca por documento exacto (para autocompletar).
    - ?search=texto busca por nombre o documento.
    """
    queryset = Cliente.objects.all()
    serializer_class = ClienteSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['documento']
    search_fields = ['nombre', 'documento']


class ClienteDetailView(generics.RetrieveUpdateAPIView):
    """Consulta y edita un cliente. No se elimina desde la API: tiene reservas asociadas."""
    queryset = Cliente.objects.all()
    serializer_class = ClienteSerializer
