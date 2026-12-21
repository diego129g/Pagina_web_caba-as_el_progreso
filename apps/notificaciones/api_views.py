from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Dispositivo


class _TokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)
    plataforma = serializers.CharField(max_length=20, required=False, default='android')


class DispositivoRegistroView(APIView):
    """POST /api/dispositivos/ {token, plataforma}: el teléfono recibirá avisos.

    Si el token ya existía (por ejemplo, otro usuario inició sesión en ese
    teléfono) se le reasigna al usuario actual.
    """

    def post(self, request):
        datos = _TokenSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        _, creado = Dispositivo.objects.update_or_create(
            token=datos.validated_data['token'],
            defaults={'usuario': request.user, 'plataforma': datos.validated_data['plataforma']},
        )
        return Response(status=status.HTTP_201_CREATED if creado else status.HTTP_200_OK)


class DispositivoBajaView(APIView):
    """POST /api/dispositivos/baja/ {token}: deja de enviarle avisos."""

    def post(self, request):
        datos = _TokenSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        Dispositivo.objects.filter(token=datos.validated_data['token'], usuario=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
