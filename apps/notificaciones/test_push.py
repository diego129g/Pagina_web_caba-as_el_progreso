import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from firebase_admin import messaging
from rest_framework.test import APIClient

from apps.reservas.models import Cabana, Cliente, Plan, Reserva, Tarifa, Temporada

from . import push
from .models import Dispositivo


class _Base(TestCase):
    def setUp(self):
        # Nunca enviar WhatsApp reales desde las pruebas.
        for ruta in ('apps.notificaciones.signals.enviar_whatsapp',
                     'apps.reservas.api_views.enviar_whatsapp',
                     'apps.reservas.services.enviar_whatsapp'):
            p = mock.patch(ruta)
            p.start()
            self.addCleanup(p.stop)

        self.usuario = get_user_model().objects.create_user('admin', password='x', is_staff=True)
        self.api = APIClient()
        self.api.force_authenticate(self.usuario)
        self.cliente = Cliente.objects.create(nombre='Ana Pérez', documento='1020', telefono='573001112233')
        self.cabana = Cabana.objects.create(nombre='Cabaña el Mirador')
        plan = Plan.objects.create(nombre='24 horas', duracion_horas=24)
        temporada = Temporada.objects.create(nombre='Baja')
        self.tarifa = Tarifa.objects.create(plan=plan, temporada=temporada, precio=Decimal('390000'))
        self.inicio = datetime.date.today() + datetime.timedelta(days=10)
        self.datos = {
            'cliente': self.cliente.id, 'cabana': self.cabana.id, 'tarifa': self.tarifa.id,
            'fecha_inicio': self.inicio.isoformat(),
            'fecha_fin': (self.inicio + datetime.timedelta(days=1)).isoformat(),
            'estado': 'pendiente',
        }

    def _crear(self, estado='pendiente'):
        return Reserva.objects.create(
            cliente=self.cliente, cabana=self.cabana, tarifa=self.tarifa, estado=estado,
            fecha_inicio=self.inicio, fecha_fin=self.inicio + datetime.timedelta(days=1))


class DispositivoApiTests(_Base):
    def test_registrar_y_volver_a_registrar_el_mismo_token(self):
        r = self.api.post('/api/dispositivos/', {'token': 'tok-1', 'plataforma': 'android'}, format='json')
        self.assertEqual(r.status_code, 201)
        r = self.api.post('/api/dispositivos/', {'token': 'tok-1'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Dispositivo.objects.get().usuario, self.usuario)

    def test_el_token_pasa_al_usuario_que_inicia_sesion(self):
        otro = get_user_model().objects.create_user('otro', password='x')
        Dispositivo.objects.create(token='tok-1', usuario=otro)
        self.api.post('/api/dispositivos/', {'token': 'tok-1'}, format='json')
        self.assertEqual(Dispositivo.objects.get().usuario, self.usuario)

    def test_baja_borra_solo_el_token_propio(self):
        otro = get_user_model().objects.create_user('otro', password='x')
        Dispositivo.objects.create(token='mio', usuario=self.usuario)
        Dispositivo.objects.create(token='ajeno', usuario=otro)
        self.assertEqual(self.api.post('/api/dispositivos/baja/', {'token': 'mio'}, format='json').status_code, 204)
        self.api.post('/api/dispositivos/baja/', {'token': 'ajeno'}, format='json')
        self.assertEqual(list(Dispositivo.objects.values_list('token', flat=True)), ['ajeno'])

    def test_requiere_sesion(self):
        r = APIClient().post('/api/dispositivos/', {'token': 'tok-1'}, format='json')
        self.assertEqual(r.status_code, 401)


@mock.patch('apps.notificaciones.signals.notificar_reserva_push')
class SenalPushTests(_Base):
    """Cuándo se dispara el aviso (el envío real está simulado)."""

    def test_crear_desde_la_api_avisa_y_excluye_al_telefono_que_la_creo(self, enviar):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.api.post('/api/reservas/', self.datos, format='json', HTTP_X_DISPOSITIVO='tok-app')
        self.assertEqual(r.status_code, 201, r.data)
        enviar.assert_called_once()
        reserva, evento = enviar.call_args.args
        self.assertEqual((reserva.id, evento), (r.data['id'], 'nueva'))
        self.assertEqual(enviar.call_args.kwargs['excluir_token'], 'tok-app')

    def test_cambio_de_estado_avisa(self, enviar):
        reserva = self._crear('pendiente')
        enviar.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.api.patch(f'/api/reservas/{reserva.id}/', {'estado': 'confirmada'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        enviar.assert_called_once()
        self.assertEqual(enviar.call_args.args[1], 'estado')
        self.assertIsNone(enviar.call_args.kwargs['excluir_token'])

    def test_editar_sin_cambiar_estado_no_avisa(self, enviar):
        reserva = self._crear('confirmada')
        enviar.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.api.patch(f'/api/reservas/{reserva.id}/', {'notas': 'Llega tarde'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        enviar.assert_not_called()

    def test_confirmar_desde_el_panel_web_avisa(self, enviar):
        reserva = self._crear('pendiente')
        reserva.estado = 'confirmada'
        with self.captureOnCommitCallbacks(execute=True):
            reserva.save()
        self.assertEqual(enviar.call_args.args[1], 'estado')

    def test_reserva_invalida_no_avisa(self, enviar):
        datos = dict(self.datos, fecha_fin=self.datos['fecha_inicio'], fecha_inicio=self.datos['fecha_fin'])
        with self.captureOnCommitCallbacks(execute=True):
            r = self.api.post('/api/reservas/', datos, format='json')
        self.assertEqual(r.status_code, 400)
        enviar.assert_not_called()


def _respuesta(*resultados):
    return SimpleNamespace(responses=[SimpleNamespace(success=e is None, exception=e) for e in resultados])


@override_settings(FIREBASE_CREDENCIALES='clave.json')
@mock.patch.object(push, '_firebase', return_value=object())
@mock.patch('firebase_admin.messaging.send_each_for_multicast')
class EnvioPushTests(_Base):
    """El envío a Firebase (simulado): a quién, qué dice y limpieza de tokens."""

    def setUp(self):
        super().setUp()
        with mock.patch('apps.notificaciones.signals.notificar_reserva_push'):
            self.reserva = self._crear('confirmada')
        for t in ('tok-a', 'tok-b', 'tok-yo'):
            Dispositivo.objects.create(token=t, usuario=self.usuario)

    def test_envia_a_todos_menos_al_excluido_con_el_texto_de_la_reserva(self, enviar, _):
        enviar.return_value = _respuesta(None, None)
        push.notificar_reserva(self.reserva, 'nueva', excluir_token='tok-yo')
        mensaje = enviar.call_args.args[0]
        self.assertCountEqual(mensaje.tokens, ['tok-a', 'tok-b'])
        self.assertEqual(mensaje.notification.title, 'Nueva reserva · Cabaña el Mirador')
        self.assertIn('Ana Pérez', mensaje.notification.body)
        self.assertIn('confirmada', mensaje.notification.body)
        self.assertEqual(mensaje.data, {'reserva_id': str(self.reserva.id), 'evento': 'nueva'})
        self.assertEqual(mensaje.android.notification.channel_id, 'reservas')

    def test_borra_los_tokens_que_firebase_ya_no_reconoce(self, enviar, _):
        enviar.return_value = _respuesta(None, messaging.UnregisteredError('no existe'), None)
        push.notificar_reserva(self.reserva, 'estado')
        enviados = enviar.call_args.args[0].tokens
        self.assertFalse(Dispositivo.objects.filter(token=enviados[1]).exists())
        self.assertEqual(Dispositivo.objects.count(), 2)

    def test_un_error_de_firebase_no_se_propaga(self, enviar, _):
        enviar.side_effect = RuntimeError('sin conexión')
        push.notificar_reserva(self.reserva, 'nueva')  # no lanza
        self.assertEqual(Dispositivo.objects.count(), 3)

    def test_sin_clave_no_envia(self, enviar, firebase):
        firebase.return_value = None
        push.notificar_reserva(self.reserva, 'nueva')
        enviar.assert_not_called()


class TextoPushTests(TestCase):
    def test_rangos_de_fechas(self):
        d = datetime.date
        self.assertEqual(push.formato_rango(d(2026, 12, 23), d(2026, 12, 24)), '23 – 24 dic')
        self.assertEqual(push.formato_rango(d(2026, 12, 30), d(2027, 1, 2)), '30 dic – 2 ene')
        self.assertEqual(push.formato_rango(d(2026, 12, 15), d(2026, 12, 15)), '15 dic')


@mock.patch.object(push, 'enviar_a_todos', return_value=2)
class RecordatorioLlegadasTests(_Base):
    """Comando recordatorio_llegadas: solo avisa si alguien llega ese día."""

    def _llamar(self, *args):
        from io import StringIO

        from django.core.management import call_command

        salida = StringIO()
        call_command('recordatorio_llegadas', *args, stdout=salida)
        return salida.getvalue()

    def _reserva(self, nombre_cabana, inicio, dias=1, estado='confirmada', cliente=None):
        cabana = Cabana.objects.create(nombre=nombre_cabana)
        with mock.patch('apps.notificaciones.signals.notificar_reserva_push'):
            return Reserva.objects.create(
                cliente=cliente or self.cliente, cabana=cabana, tarifa=self.tarifa, estado=estado,
                fecha_inicio=inicio, fecha_fin=inicio + datetime.timedelta(days=dias))

    def test_sin_llegadas_no_envia_nada(self, enviar):
        hoy = datetime.date(2026, 12, 22)
        # Una estadía en curso y una que sale hoy: no son llegadas.
        self._reserva('Bambú', hoy - datetime.timedelta(days=1), dias=3)
        self._reserva('Roble', hoy - datetime.timedelta(days=2), dias=2)
        salida = self._llamar('--fecha', '2026-12-22')
        enviar.assert_not_called()
        self.assertIn('no llega ninguna reserva', salida)

    def test_avisa_las_llegadas_del_dia_sin_las_canceladas(self, enviar):
        hoy = datetime.date(2026, 12, 22)
        luis = Cliente.objects.create(nombre='Luis Díaz', documento='3030', telefono='573004445566')
        self._reserva('Mirador', hoy)
        self._reserva('Premium 1', hoy, estado='pendiente', cliente=luis)
        self._reserva('Roble', hoy, estado='cancelada')
        self._reserva('Bambú', hoy + datetime.timedelta(days=1))  # llega mañana
        self._llamar('--fecha', '2026-12-22')

        titulo, texto, data = enviar.call_args.args
        self.assertEqual(titulo, 'Hoy llegan 2 reservas')
        self.assertEqual(texto, 'Mirador: Ana Pérez\nPremium 1: Luis Díaz · pendiente')
        self.assertEqual(data, {'tipo': 'llegadas', 'fecha': '2026-12-22'})

    def test_una_sola_llegada_y_dia_de_sol(self, enviar):
        self._reserva('Mirador', datetime.date(2026, 12, 22), dias=0)
        self._llamar('--fecha', '2026-12-22')
        titulo, texto, _ = enviar.call_args.args
        self.assertEqual(titulo, 'Hoy llega 1 reserva')
        self.assertEqual(texto, 'Mirador: Ana Pérez (día de sol)')

    def test_simular_no_envia(self, enviar):
        self._reserva('Mirador', datetime.date(2026, 12, 22))
        salida = self._llamar('--fecha', '2026-12-22', '--simular')
        enviar.assert_not_called()
        self.assertIn('Hoy llega 1 reserva', salida)

    def test_sin_fecha_usa_el_dia_de_colombia(self, enviar):
        with mock.patch('django.utils.timezone.localdate', return_value=datetime.date(2026, 12, 22)):
            self._reserva('Mirador', datetime.date(2026, 12, 22))
            self._llamar()
        enviar.assert_called_once()
