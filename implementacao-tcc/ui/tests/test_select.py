"""Marcação do componente de seleção, que é renderizada pelo servidor."""

from django.test import Client, TestCase

from accounts.models import User
from accounts.tests.roles import management_role


class SelectComponentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.administrator = management_role()
        cls.admin = User.objects.register(email='admin@ifnmg.edu.br', name='Admin', role=cls.administrator)
        cls.admin.set_tenant_admin(True)

    def setUp(self):
        self.client = Client()
        self.client.force_login(self.admin)

    def content(self, url='/usuarios/novo/'):
        return self.client.get(url).content.decode()

    def test_component_wraps_the_native_select(self):
        with self.subTest('envolve o select'):
            content = self.content()
            self.assertIn('<div class="select" data-select>', content)
            self.assertIn('<div class="select-native select-wrap"><select name="role"', content)
        with self.subTest('oculto sem JavaScript'):
            content = self.content()
            self.assertIn('id="id_role_gatilho" aria-haspopup="listbox" aria-expanded="false"', content)
            self.assertIn('hidden data-select-trigger', content)
            self.assertIn('hidden data-select-panel', content)
        with self.subTest('rótulo associado'):
            content = self.content()
            self.assertIn('<label id="id_role_rotulo" for="id_role">Perfil</label>', content)
            self.assertIn('aria-labelledby="id_role_rotulo id_role_gatilho"', content)

    def test_every_choice_field_of_the_project_uses_the_component(self):
        for url in ('/usuarios/novo/', '/usuarios/', '/auditoria/', '/relatorios/mapa-de-calor/', '/relatorios/solicitacoes/'):
            with self.subTest(url=url):
                content = self.content(url)
                self.assertEqual(content.count('<select '), content.count('data-select-trigger'))
