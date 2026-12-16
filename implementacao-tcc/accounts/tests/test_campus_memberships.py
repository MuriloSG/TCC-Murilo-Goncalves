"""Vínculo da conta com cada campus: perfil, administração e situação por campus, e a conta compartilhada."""

from django.core.exceptions import ValidationError
from django.test import TestCase

from accounts import permissions
from accounts.models import SHARED_ACCOUNT_MESSAGE, Membership, User
from accounts.tests.roles import management_role, requester_role
from config.testing import IsolatedCasesMixin
from tenancy.context import tenant_context
from tenancy.models import Tenant

JANUARIA = {'host': 'januaria.testserver'}


class CampusMembershipTests(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')
        cls.admin = User.objects.register(email='admin@ifnmg.edu.br', name='Admin', role=management_role())
        cls.teacher = requester_role()
        cls.maria = User.objects.register(email='maria@ifnmg.edu.br', name='Maria', role=cls.teacher)
        with tenant_context(cls.januaria):
            cls.januaria_teacher = requester_role()
            cls.januaria_admin = User.objects.register(
                email='chefe@ifnmg.edu.br', name='Chefe', role=management_role(),
            )
            cls.joao = User.objects.register(email='joao@ifnmg.edu.br', name='João', role=cls.januaria_teacher)

    def test_role_and_administration_belong_to_each_campus(self):
        with tenant_context(self.januaria):
            User.objects.register(email='maria@ifnmg.edu.br', name='Ignorado', role=self.januaria_teacher)
            Membership.objects.filter(user=self.maria).update(is_tenant_admin=True)
        maria = User.objects.get(pk=self.maria.pk)
        self.assertFalse(maria.has_perm(permissions.USER_VIEW))
        self.assertNotIn(maria, User.objects.with_permission(permissions.USER_VIEW))
        with tenant_context(self.januaria):
            self.assertTrue(maria.has_perm(permissions.USER_VIEW))
            self.assertIn(maria, User.objects.with_permission(permissions.USER_VIEW))
            self.assertEqual(maria.role, self.januaria_teacher)
        self.assertEqual(maria.role, self.teacher)
        with self.subTest('desativar em um campus não afeta o outro'):
            maria.deactivate(self.admin)
            self.assertFalse(maria.has_perm(permissions.BOOKING_VIEW))
            with tenant_context(self.januaria):
                self.assertTrue(maria.has_perm(permissions.USER_VIEW))
            self.assertTrue(User.objects.get(pk=maria.pk).is_active)

    def test_campus_screens_only_reach_the_campus_accounts(self):
        self.client.force_login(self.admin)
        with self.case('lista'):
            emails = [user.email for user in self.client.get('/usuarios/').context['users']]
            self.assertEqual(sorted(emails), ['admin@ifnmg.edu.br', 'maria@ifnmg.edu.br'])
        for route in ('editar', 'perfil', 'desativar'):
            with self.case(f'conta de outro campus: {route}'):
                self.assertEqual(self.client.get(f'/usuarios/{self.joao.pk}/{route}/').status_code, 404)
        with self.case('administrador de outro campus'):
            self.client.force_login(self.januaria_admin)
            self.assertContains(self.client.get('/usuarios/'), 'não tem acesso a este campus', status_code=403)

    def test_existing_account_is_associated_without_changing_it(self):
        with self.case('associa'):
            user = User.objects.register(
                email='JOAO@ifnmg.edu.br', name='Outro nome', role=self.teacher, password='Outra-senha-123',
            )
            self.assertTrue(user.associated)
            joao = User.objects.get(pk=self.joao.pk)
            self.assertEqual((joao.name, joao.has_usable_password()), ('João', False))
            self.assertEqual(joao.role, self.teacher)
            with tenant_context(self.januaria):
                self.assertEqual(joao.role, self.januaria_teacher)
        with self.case('já vinculada'):
            with self.assertRaises(ValidationError) as raised:
                User.objects.register(email='maria@ifnmg.edu.br', name='Maria', role=self.teacher)
            self.assertEqual(raised.exception.message_dict, {'email': ['Já existe um usuário com este e-mail.']})

    def test_shared_account_data_only_change_by_the_platform_admin(self):
        User.objects.register(email='joao@ifnmg.edu.br', name='João', role=self.teacher)
        joao = User.objects.get(pk=self.joao.pk)
        with self.case('administrador do campus'):
            with self.assertRaisesMessage(ValidationError, SHARED_ACCOUNT_MESSAGE):
                joao.update_details(self.admin, name='João Lima', email=joao.email)
        with self.case('a própria conta'):
            joao.update_details(joao, name='João Lima', email=joao.email)
            self.assertEqual(User.objects.get(pk=joao.pk).name, 'João Lima')
        with self.case('conta só deste campus'):
            maria = User.objects.get(pk=self.maria.pk)
            maria.update_details(self.admin, name='Maria Lima', email=maria.email)
            self.assertEqual(User.objects.get(pk=maria.pk).name, 'Maria Lima')
