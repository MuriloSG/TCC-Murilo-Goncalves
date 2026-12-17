"""Domínio base com a página institucional e o login central, e a escolha entre os campi da conta."""

from django.test import TestCase

from accounts.models import Membership, User
from accounts.tests.roles import requester_role
from config.testing import IsolatedCasesMixin
from tenancy.context import tenant_context
from tenancy.models import Tenant

APEX = {'host': 'testserver'}
JANUARIA = {'host': 'januaria.testserver'}
PASSWORD = 'Senha-forte-123'


class ApexTestCase(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.salinas = Tenant.objects.get(slug='salinas')
        cls.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')
        Tenant.objects.create(name='IFNMG Campus Pirapora', short_name='Pirapora', slug='pirapora', is_active=False)
        cls.ana = User.objects.register(email='ana@ifnmg.edu.br', name='Ana', role=requester_role(), password=PASSWORD)
        with tenant_context(cls.januaria):
            User.objects.register(email='ana@ifnmg.edu.br', name='Ana', role=requester_role())
        cls.ana.activate_tenant(cls.salinas)

    def login(self):
        return self.client.post('/contas/login/', {'login': 'ana@ifnmg.edu.br', 'password': PASSWORD}, headers=APEX)


class ApexTests(ApexTestCase):
    def test_visitor_sees_the_active_campi_and_the_central_login(self):
        response = self.client.get('/', headers=APEX)
        self.assertContains(response, 'href="http://salinas.testserver/"')
        self.assertContains(response, 'href="http://januaria.testserver/"')
        self.assertNotContains(response, 'Pirapora')
        self.assertContains(response, 'href="/contas/login/"')
        self.assertContains(response, '<p class="auth-foot">IFNMG</p>', html=True)
        self.assertEqual(self.client.get('/contas/senha/recuperar/', headers=APEX).status_code, 200)
        self.assertEqual(self.client.get('/inicio/', headers=APEX).status_code, 404)

    def test_central_login_leads_to_the_campi_of_the_account(self):
        with self.case('vários campi'):
            self.assertRedirects(self.login(), '/', fetch_redirect_response=False)
            response = self.client.get('/', headers=APEX)
            self.assertContains(response, 'IFNMG Campus Salinas (campus ativo)')
            self.assertContains(response, 'href="http://januaria.testserver/inicio/"')
            self.assertEqual(User.objects.get(pk=self.ana.pk).active_tenant_id, self.salinas.pk)
        with self.case('um campus'):
            with tenant_context(self.januaria):
                Membership.objects.filter(user=self.ana).update(is_active=False)
            self.login()
            self.assertRedirects(
                self.client.get('/', headers=APEX), 'http://salinas.testserver/inicio/', fetch_redirect_response=False,
            )
        with self.case('nenhum campus'):
            with tenant_context(self.januaria):
                Membership.objects.filter(user=self.ana).update(is_active=False)
            Membership.objects.filter(user=self.ana).update(is_active=False)
            self.login()
            response = self.client.get('/', headers=APEX)
            self.assertContains(response, 'Sem acesso a nenhum campus')
            self.assertNotContains(response, 'testserver/inicio/')


class CampusChoiceTests(ApexTestCase):
    def test_menu_offers_only_the_other_campi_of_the_account(self):
        self.client.force_login(self.ana)
        with self.case('outro campus'):
            response = self.client.get('/perfil/')
            self.assertContains(response, 'href="http://januaria.testserver/campus/trocar/"')
            self.assertContains(response, 'Trocar para Januária')
            self.assertNotContains(response, 'Trocar para Salinas')
        with self.case('um campus só'):
            with tenant_context(self.januaria):
                Membership.objects.filter(user=self.ana).update(is_active=False)
            self.assertNotContains(self.client.get('/perfil/'), 'Trocar para')
        with self.case('campus desativado'):
            Tenant.objects.filter(pk=self.januaria.pk).update(is_active=False)
            self.assertNotContains(self.client.get('/perfil/'), 'Trocar para')

    def test_switch_from_the_menu_and_the_page_without_access(self):
        self.client.force_login(self.ana)
        with self.subTest('confirmação no outro campus'):
            response = self.client.post('/campus/trocar/', {'next': 'https://outro.example/'}, headers=JANUARIA)
            self.assertRedirects(response, '/inicio/', fetch_redirect_response=False)
            self.assertEqual(User.objects.get(pk=self.ana.pk).active_tenant_id, self.januaria.pk)
        with self.subTest('sem acesso oferece os outros campi'):
            Membership.objects.filter(user=self.ana).update(is_active=False)
            response = self.client.get('/perfil/', headers={'host': 'salinas.testserver'})
            self.assertContains(response, 'A sua conta não tem acesso a este campus', status_code=403)
            self.assertContains(response, 'href="http://januaria.testserver/campus/trocar/"', status_code=403)
