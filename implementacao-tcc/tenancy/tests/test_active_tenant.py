"""Acesso ao campus pelo vínculo e campus ativo da conta: um campus por vez, com a troca só pela confirmação."""

from django.test import TestCase

from accounts.models import Membership, Role, User
from audit import catalog
from audit.models import AuditLog
from config.testing import IsolatedCasesMixin
from tenancy.context import tenant_context
from tenancy.models import Tenant

PASSWORD = 'Senha-forte-123'
JANUARIA = {'host': 'januaria.testserver'}
SWITCH_URL = '/campus/trocar/'


class ActiveTenantTests(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.salinas = Tenant.objects.get(slug='salinas')
        cls.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')
        cls.user = User.objects.create(email='ana@ifnmg.edu.br', name='Ana Souza')
        cls.user.set_password(PASSWORD)
        cls.user.save()
        for tenant in (cls.salinas, cls.januaria):
            with tenant_context(tenant):
                Membership.objects.create(user=cls.user, role=Role.objects.create(code='VISITANTE', name='Visitante'))

    def active_slug(self):
        self.user.refresh_from_db()
        return self.user.active_tenant and self.user.active_tenant.slug

    def login_in_salinas(self):
        self.user.activate_tenant(self.salinas)
        self.client.force_login(self.user)

    def test_first_request_adopts_the_campus_of_the_address(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/perfil/').status_code, 200)
        self.assertEqual(self.active_slug(), 'salinas')

    def test_another_campus_asks_for_the_switch_before_any_action(self):
        self.login_in_salinas()
        with self.case('página'):
            response = self.client.get('/perfil/?aba=1', headers=JANUARIA)
            self.assertRedirects(response, f'{SWITCH_URL}?next=%2Fperfil%2F%3Faba%3D1', fetch_redirect_response=False)
        with self.case('htmx'):
            response = self.client.get('/perfil/', headers={
                **JANUARIA, 'HX-Request': 'true', 'HX-Current-URL': 'http://januaria.testserver/inicio/',
            })
            self.assertEqual(response['HX-Redirect'], f'{SWITCH_URL}?next=%2Finicio%2F')
        with self.case('formulário'):
            response = self.client.post('/perfil/nome/', {'name': 'Outro nome'}, headers=JANUARIA)
            self.assertRedirects(response, SWITCH_URL, fetch_redirect_response=False)
            self.user.refresh_from_db()
            self.assertEqual(self.user.name, 'Ana Souza')
        for url in ('/', '/contas/logout/'):
            with self.case(f'liberada: {url}'):
                self.assertEqual(self.client.get(url, headers=JANUARIA).status_code, 200)
        self.assertEqual(self.active_slug(), 'salinas')

    def test_confirmation_switches_the_account_in_every_tab(self):
        """Os passos dependem um do outro, por isso usam `subTest`, que não desfaz o anterior."""
        self.login_in_salinas()
        with self.subTest('confirmação'):
            response = self.client.get(f'{SWITCH_URL}?next=/perfil/', headers=JANUARIA)
            self.assertContains(response, 'Trocar para IFNMG Campus Januária?')
            self.assertContains(response, 'href="http://salinas.testserver/"')
        with self.subTest('troca'):
            response = self.client.post(SWITCH_URL, {'next': '/perfil/'}, headers=JANUARIA)
            self.assertRedirects(response, '/perfil/', fetch_redirect_response=False)
            self.assertEqual(self.active_slug(), 'januaria')
            with tenant_context(self.januaria):
                entry = AuditLog.objects.get(action=catalog.SWITCH_TENANT)
            self.assertEqual(
                (entry.old_values, entry.new_values),
                ({'campus': 'IFNMG Campus Salinas'}, {'campus': 'IFNMG Campus Januária'}),
            )
        with self.subTest('aba que ficou no campus anterior'):
            response = self.client.get('/perfil/')
            self.assertRedirects(response, f'{SWITCH_URL}?next=%2Fperfil%2F', fetch_redirect_response=False)
        with self.subTest('destino de outro endereço'):
            response = self.client.post(SWITCH_URL, {'next': 'https://exemplo.com/'})
            self.assertRedirects(response, '/inicio/', fetch_redirect_response=False)
            self.assertEqual(self.active_slug(), 'salinas')
        with self.subTest('campus já ativo'):
            response = self.client.get(f'{SWITCH_URL}?next=/perfil/')
            self.assertRedirects(response, '/perfil/', fetch_redirect_response=False)

    def test_login_chooses_the_campus_of_the_address(self):
        self.user.activate_tenant(self.salinas)
        self.client.post('/contas/login/', {'login': self.user.email, 'password': PASSWORD}, headers=JANUARIA)
        self.assertEqual(self.active_slug(), 'januaria')

    def test_campus_without_an_active_membership_has_no_access(self):
        self.login_in_salinas()
        with tenant_context(self.januaria):
            membership = Membership.objects.get(user=self.user)
        for name, change in (('vínculo inativo', {'is_active': False}), ('sem vínculo', None)):
            with self.subTest(name):
                with tenant_context(self.januaria):
                    if change:
                        Membership.objects.filter(pk=membership.pk).update(**change)
                    else:
                        Membership.objects.filter(pk=membership.pk).delete()
                for url in ('/perfil/', SWITCH_URL):
                    response = self.client.get(url, headers=JANUARIA)
                    self.assertContains(response, 'A sua conta não tem acesso a este campus', status_code=403)
                htmx = self.client.get('/perfil/', headers={**JANUARIA, 'HX-Request': 'true'})
                self.assertEqual((htmx.status_code, htmx['HX-Refresh']), (403, 'true'))
                self.assertEqual(self.client.get('/', headers=JANUARIA).status_code, 200)
                self.client.post('/contas/login/', {'login': self.user.email, 'password': PASSWORD}, headers=JANUARIA)
                self.assertEqual(self.active_slug(), 'salinas')
