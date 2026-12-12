import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Cabana, Cliente, Extra, Plan, Reserva, Tarifa, Temporada


@mock.patch('apps.notificaciones.signals.enviar_whatsapp')
@mock.patch('apps.reservas.api_views.enviar_whatsapp')
class NotificacionReservaApiTests(TestCase):
    """Crear una reserva desde la API (app) avisa al cliente por WhatsApp,
    igual que el panel web."""

    def setUp(self):
        self.api = APIClient()
        usuario = get_user_model().objects.create_user('admin', password='x', is_staff=True)
        self.api.force_authenticate(usuario)
        self.cliente = Cliente.objects.create(nombre='Ana Pérez', documento='1020', telefono='573001112233')
        self.cabana = Cabana.objects.create(nombre='Cabaña el Mirador')
        plan = Plan.objects.create(nombre='24 horas', duracion_horas=24)
        temporada = Temporada.objects.create(nombre='Baja')
        self.tarifa = Tarifa.objects.create(plan=plan, temporada=temporada, precio=Decimal('390000'))
        self.extra = Extra.objects.create(nombre='Decoración', precio=Decimal('60000'))
        inicio = datetime.date.today() + datetime.timedelta(days=10)
        self.datos = {
            'cliente': self.cliente.id, 'cabana': self.cabana.id, 'tarifa': self.tarifa.id,
            'fecha_inicio': inicio.isoformat(),
            'fecha_fin': (inicio + datetime.timedelta(days=1)).isoformat(),
            'estado': 'confirmada',
            'extras': [{'extra': self.extra.id, 'cantidad': 1}],
        }

    def test_crear_reserva_envia_whatsapp_al_telefono_del_cliente(self, enviar_api, enviar_signal):
        r = self.api.post('/api/reservas/', self.datos, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        enviar_api.assert_called_once()
        telefono, mensaje = enviar_api.call_args.args
        self.assertEqual(telefono, '573001112233')
        self.assertIn('Ana Pérez', mensaje)
        self.assertIn('Decoración', mensaje)  # se envía con los extras ya guardados
        enviar_signal.assert_not_called()  # sin mensajes duplicados

    def test_reserva_invalida_no_envia_nada(self, enviar_api, enviar_signal):
        datos = dict(self.datos, fecha_fin=self.datos['fecha_inicio'], fecha_inicio=self.datos['fecha_fin'])
        r = self.api.post('/api/reservas/', datos, format='json')
        self.assertEqual(r.status_code, 400)
        enviar_api.assert_not_called()
        self.assertFalse(Reserva.objects.exists())

    def test_fallo_del_envio_no_impide_crear_la_reserva(self, enviar_api, enviar_signal):
        enviar_api.side_effect = RuntimeError('sin conexión')
        r = self.api.post('/api/reservas/', self.datos, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Reserva.objects.count(), 1)

    def _crear(self, **cambios):
        return Reserva.objects.create(
            cliente=self.cliente, cabana=self.cabana, tarifa=self.tarifa,
            fecha_inicio=self.datos['fecha_inicio'], fecha_fin=self.datos['fecha_fin'], **cambios)

    def test_editar_reserva_confirmada_reenvia_el_resumen(self, enviar_api, enviar_signal):
        reserva = self._crear(estado='confirmada')
        nueva_entrada = datetime.date.today() + datetime.timedelta(days=20)
        datos = dict(self.datos, fecha_inicio=nueva_entrada.isoformat(),
                     fecha_fin=(nueva_entrada + datetime.timedelta(days=1)).isoformat())
        r = self.api.put(f'/api/reservas/{reserva.id}/', datos, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        enviar_api.assert_called_once()
        telefono, mensaje = enviar_api.call_args.args
        self.assertEqual(telefono, '573001112233')
        self.assertIn('Decoración', mensaje)  # con los extras nuevos
        enviar_signal.assert_not_called()

    def test_cambio_parcial_de_una_confirmada_tambien_avisa(self, enviar_api, enviar_signal):
        reserva = self._crear(estado='confirmada')
        r = self.api.patch(f'/api/reservas/{reserva.id}/', {'notas': 'Llega tarde'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        enviar_api.assert_called_once()
        enviar_signal.assert_not_called()

    def test_cancelar_envia_aviso_de_cancelacion_una_sola_vez(self, enviar_api, enviar_signal):
        reserva = self._crear(estado='confirmada')
        r = self.api.patch(f'/api/reservas/{reserva.id}/', {'estado': 'cancelada'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        enviar_api.assert_called_once()
        self.assertIn('cancelada', enviar_api.call_args.args[1])
        enviar_api.reset_mock()
        self.api.patch(f'/api/reservas/{reserva.id}/', {'notas': 'x'}, format='json')
        enviar_api.assert_not_called()  # ya estaba cancelada
        enviar_signal.assert_not_called()

    def test_editar_pendiente_no_avisa(self, enviar_api, enviar_signal):
        reserva = self._crear(estado='pendiente')
        self.api.patch(f'/api/reservas/{reserva.id}/', {'notas': 'x'}, format='json')
        enviar_api.assert_not_called()
        enviar_signal.assert_not_called()
