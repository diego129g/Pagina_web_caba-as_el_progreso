from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Cabana, Cliente


class ClienteApiTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        usuario = get_user_model().objects.create_user('admin', password='x', is_staff=True)
        self.api.force_authenticate(usuario)
        self.ana = Cliente.objects.create(nombre='Ana Pérez', documento='1020', telefono='3001112233')
        Cliente.objects.create(nombre='Juan García', documento='2030', telefono='3004445566')

    def test_requiere_autenticacion(self):
        self.assertEqual(APIClient().get('/api/clientes/').status_code, 401)

    def test_busca_por_documento_exacto(self):
        r = self.api.get('/api/clientes/', {'documento': '1020'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['count'], 1)
        self.assertEqual(r.data['results'][0]['nombre'], 'Ana Pérez')
        self.assertEqual(r.data['results'][0]['id'], self.ana.id)

    def test_documento_inexistente_no_devuelve_nada(self):
        r = self.api.get('/api/clientes/', {'documento': '9999'})
        self.assertEqual(r.data['count'], 0)

    def test_busqueda_por_nombre(self):
        r = self.api.get('/api/clientes/', {'search': 'garc'})
        self.assertEqual([c['documento'] for c in r.data['results']], ['2030'])

    def test_crea_cliente_y_limpia_espacios(self):
        r = self.api.post('/api/clientes/', {'nombre': ' Luis ', 'documento': ' 3040 ', 'telefono': '300 111 2233'}, format='json')
        self.assertEqual(r.status_code, 201)
        cliente = Cliente.objects.get(pk=r.data['id'])
        self.assertEqual((cliente.nombre, cliente.documento), ('Luis', '3040'))

    def test_documento_duplicado_es_error_400(self):
        r = self.api.post('/api/clientes/', {'nombre': 'Otra', 'documento': '1020', 'telefono': '1'}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('documento', r.data)

    def test_actualiza_telefono(self):
        r = self.api.patch(f'/api/clientes/{self.ana.id}/', {'telefono': '3109998877'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.telefono, '+573109998877')

    def test_no_permite_eliminar(self):
        r = self.api.delete(f'/api/clientes/{self.ana.id}/')
        self.assertEqual(r.status_code, 405)

    def test_cabanas_incluyen_id(self):
        cabana = Cabana.objects.create(nombre='El Mirador')
        r = self.api.get('/api/cabanas/')
        self.assertEqual(r.data['results'][0]['id'], cabana.id)
