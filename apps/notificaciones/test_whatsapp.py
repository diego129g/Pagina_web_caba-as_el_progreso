"""Envío de WhatsApp por WaSender. Nunca sale a la red: requests está simulado."""
import datetime
from decimal import Decimal
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.reservas.models import Cabana, Cliente, Plan, Reserva, Tarifa, Temporada
from apps.reservas.telefonos import normalizar_telefono

from . import whatsapp
from .models import EnvioWhatsapp


class NormalizarTelefonoTests(SimpleTestCase):

    def test_validos(self):
        casos = {
            '3001112233': '+573001112233',
            '300 111 2233': '+573001112233',
            '(300) 111-2233': '+573001112233',
            '03001112233': '+573001112233',
            '573001112233': '+573001112233',
            '+57 300 111 2233': '+573001112233',
            '0057 300 111 2233': '+573001112233',
            '6011234567': '+576011234567',
            '+1 415 555 1234': '+14155551234',
            '14155551234': '+14155551234',
            '+34 612 345 678': '+34612345678',
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada):
                self.assertEqual(normalizar_telefono(entrada), esperado)

    def test_invalidos(self):
        for entrada in ('', None, '300', '30011122', '30011122334', '57300111223',
                        '+57 300 111 22', '4155551234', 'no tiene', '300111+2233'):
            with self.subTest(entrada), self.assertRaises(ValidationError):
                normalizar_telefono(entrada)


def _respuesta(status, datos):
    r = requests.Response()
    r.status_code = status
    r.json = lambda: datos
    return r


OK = {'success': True, 'data': {'msgId': 100000, 'jid': '+573001112233', 'status': 'in_progress'}}


class _Base(TestCase):

    def setUp(self):
        self.cliente = Cliente.objects.create(nombre='Ana Pérez', documento='1020', telefono='3001112233')
        self.cabana = Cabana.objects.create(nombre='Mirador')
        plan = Plan.objects.create(nombre='24 horas', duracion_horas=24)
        self.tarifa = Tarifa.objects.create(
            plan=plan, temporada=Temporada.objects.create(nombre='Baja'), precio=Decimal('390000'))
        self.inicio = timezone.localdate() + datetime.timedelta(days=10)
        self.reserva = Reserva.objects.create(
            cliente=self.cliente, cabana=self.cabana, tarifa=self.tarifa, estado='pendiente',
            fecha_inicio=self.inicio, fecha_fin=self.inicio + datetime.timedelta(days=1))
        self.admin = get_user_model().objects.create_superuser('admin', password='x')


@override_settings(WASENDERAPPI_API_KEY='prueba')
@mock.patch.object(whatsapp.time, 'sleep')
@mock.patch.object(whatsapp.requests, 'post')
class EnviarTests(_Base):

    def setUp(self):
        super().setUp()
        # En pruebas la cola corre en el mismo hilo y no cierra la conexión.
        for p in (mock.patch.object(whatsapp._cola, 'submit', side_effect=lambda f, *a: f(*a)),
                  mock.patch.object(whatsapp, 'connection')):
            p.start()
            self.addCleanup(p.stop)

    def _enviar(self, telefono='3001112233'):
        with self.captureOnCommitCallbacks(execute=True):
            envio = whatsapp.enviar_whatsapp(telefono, 'hola', reserva=self.reserva)
        envio.refresh_from_db()
        return envio

    def test_envia_con_indicativo_y_guarda_el_id(self, post, sleep):
        post.return_value = _respuesta(200, OK)
        envio = self._enviar()
        self.assertEqual(post.call_args.kwargs['json'], {'to': '+573001112233', 'text': 'hola'})
        self.assertEqual((envio.estado, envio.msg_id, envio.error), ('enviado', '100000', ''))

    def test_429_espera_lo_que_pide_wasender_y_reintenta(self, post, sleep):
        post.side_effect = [_respuesta(429, {'message': 'x', 'retry_after': 7}), _respuesta(200, OK)]
        self.assertEqual(self._enviar().estado, 'enviado')
        sleep.assert_called_once_with(7)

    def test_429_se_rinde_tras_los_intentos(self, post, sleep):
        post.return_value = _respuesta(429, {'message': 'protección', 'retry_after': 9999})
        envio = self._enviar()
        self.assertEqual(post.call_count, whatsapp.MAX_INTENTOS)
        self.assertEqual(sleep.call_args.args, (whatsapp.ESPERA_MAXIMA,))
        self.assertEqual(envio.estado, 'fallido')
        self.assertIn('protección', envio.error)

    def test_error_de_wasender_no_se_reintenta(self, post, sleep):
        for respuesta in (_respuesta(401, {'message': 'sesión desconectada'}),
                          _respuesta(200, {'success': False, 'message': 'sesión desconectada'})):
            post.reset_mock()
            post.return_value = respuesta
            envio = self._enviar()
            self.assertEqual((post.call_count, envio.estado), (1, 'fallido'))
            self.assertIn('sesión desconectada', envio.error)

    def test_corte_a_mitad_no_se_reintenta_para_no_duplicar(self, post, sleep):
        post.side_effect = requests.exceptions.ReadTimeout()
        self.assertEqual(self._enviar().estado, 'fallido')
        self.assertEqual(post.call_count, 1)

    def test_sin_conexion_reintenta(self, post, sleep):
        post.side_effect = [requests.exceptions.ConnectTimeout(), _respuesta(200, OK)]
        self.assertEqual(self._enviar().estado, 'enviado')

    def test_no_envia_un_mensaje_atrasado_si_ya_hay_uno_nuevo(self, post, sleep):
        def llega_otro(_):
            EnvioWhatsapp.objects.create(reserva=self.reserva, telefono='+573001112233')
        sleep.side_effect = llega_otro
        post.return_value = _respuesta(429, {'retry_after': 5})
        self.assertEqual(self._enviar().estado, 'reemplazado')
        self.assertEqual(post.call_count, 1)

    def test_telefono_invalido_o_sin_clave_queda_como_fallido(self, post, sleep):
        self.assertEqual(self._enviar('300').estado, 'fallido')
        with override_settings(WASENDERAPPI_API_KEY=''):
            self.assertEqual(self._enviar().estado, 'fallido')
        post.assert_not_called()

    def test_error_inesperado_queda_como_fallido(self, post, sleep):
        post.side_effect = RuntimeError('x')
        self.assertEqual(self._enviar().estado, 'fallido')

    def test_confirmar_en_el_panel_envia_y_se_ve_en_el_detalle(self, post, sleep):
        post.return_value = _respuesta(401, {'message': 'sesión desconectada'})
        self.client.force_login(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('confirmar_reserva', args=[self.reserva.pk]))
        self.assertEqual(post.call_count, 1)
        r = self.client.get(reverse('reserva_detail', args=[self.reserva.pk]))
        self.assertContains(r, 'Mensajes de WhatsApp')
        self.assertContains(r, 'sesión desconectada')

    def test_confirmar_desde_la_app_envia_una_vez(self, post, sleep):
        post.return_value = _respuesta(200, OK)
        api = APIClient()
        api.force_authenticate(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            r = api.patch(f'/api/reservas/{self.reserva.pk}/', {'estado': 'confirmada'}, format='json')
        self.assertEqual((r.status_code, post.call_count), (200, 1))
        self.assertEqual(self.reserva.envios_whatsapp.get().estado, 'enviado')


class ValidacionTests(_Base):

    def test_la_api_rechaza_un_telefono_invalido(self):
        api = APIClient()
        api.force_authenticate(self.admin)
        r = api.post('/api/clientes/', {'nombre': 'Luis', 'documento': '7', 'telefono': '300'}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('telefono', r.data)

    def test_el_panel_explica_el_telefono_invalido(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse('reserva_nueva_admin'), {
            'cabana_id': self.cabana.pk, 'tarifa_id': self.tarifa.pk, 'documento': '7', 'nombre': 'Luis',
            'telefono': '300', 'fecha_inicio': '2030-01-01', 'fecha_fin': '2030-01-02'})
        self.assertContains(r, 'celular colombiano de 10 dígitos')
        self.assertFalse(Cliente.objects.filter(documento='7').exists())

    def test_envio_interrumpido(self):
        envio = EnvioWhatsapp.objects.create(reserva=self.reserva, telefono='+573001112233')
        self.assertFalse(envio.interrumpido)
        envio.creado_at -= datetime.timedelta(minutes=11)
        self.assertTrue(envio.interrumpido)
