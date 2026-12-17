"""Administração do campus: índice, informações e logotipo do campus, e promoção do administrador."""

import struct

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from accounts.models import Membership, User
from accounts.tests.roles import management_role, requester_role
from audit import catalog
from audit.models import AuditLog
from config.testing import IsolatedCasesMixin
from system_settings.tests.base import smtp_settings
from tenancy.context import tenant_context
from tenancy.models import Tenant

JANUARIA = {'host': 'januaria.testserver'}


def png(width=400, height=100, padding=0):
    """PNG mínimo, com o cabeçalho que a validação lê."""
    header = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\x0dIHDR' + struct.pack('>II', width, height)
    return SimpleUploadedFile('logo.png', header + b'\x08\x06\x00\x00\x00' + b'\x00' * (4 + padding), 'image/png')


class CampusAdminTestCase(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.salinas = Tenant.objects.get(slug='salinas')
        cls.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')
        cls.admin = User.objects.register(email='admin@ifnmg.edu.br', name='Admin', role=requester_role())
        cls.admin.set_tenant_admin(True)
        cls.manager = User.objects.register(email='gestor@ifnmg.edu.br', name='Gestor', role=management_role())
        cls.teacher = User.objects.register(email='docente@ifnmg.edu.br', name='Docente', role=requester_role())
        with tenant_context(cls.januaria):
            cls.joao = User.objects.register(email='joao@ifnmg.edu.br', name='João', role=requester_role())

    def identity(self, **data):
        values = {'name': 'IFNMG Campus Salinas', 'short_name': 'Salinas', 'sender_name': ''} | data
        return self.client.post('/admin/campus/', {key: value for key, value in values.items() if value is not None})

    def stored(self, tenant):
        return Tenant.objects.get(pk=tenant.pk)


class TenantIdentityTests(CampusAdminTestCase):
    def setUp(self):
        self.client.force_login(self.admin)

    def test_admin_changes_the_campus_of_the_address_only(self):
        with self.case('nome, sigla e remetente'):
            self.assertRedirects(self.identity(name='IFNMG Campus Salinas Sede', sender_name='IFAgenda Salinas'), '/admin/campus/')
            salinas = self.stored(self.salinas)
            self.assertEqual((salinas.name, salinas.sender_name), ('IFNMG Campus Salinas Sede', 'IFAgenda Salinas'))
            self.assertEqual(self.stored(self.januaria).name, 'IFNMG Campus Januária')
            log = AuditLog.objects.get(resource=catalog.TENANT, action=catalog.UPDATE)
            self.assertEqual((log.old_values['nome'], log.new_values['nome']), ('IFNMG Campus Salinas', 'IFNMG Campus Salinas Sede'))
            self.client.logout()
            self.assertContains(self.client.get('/contas/login/'), 'IFNMG Campus Salinas Sede')
        with self.case('nome obrigatório'):
            self.client.force_login(self.admin)
            response = self.identity(name='')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.stored(self.salinas).name, 'IFNMG Campus Salinas')

    def test_logo_is_validated_served_and_replaced(self):
        with self.subTest('recusas'):
            for upload, message in (
                (SimpleUploadedFile('logo.svg', b'<svg onload="alert(1)"/>', 'image/svg+xml'), 'Envie o logotipo em PNG.'),
                (png(width=4000), 'Envie um logotipo de até 2000 × 1000 pixels.'),
                (png(padding=600 * 1024), 'Envie um logotipo de até 512 KB.'),
            ):
                self.assertContains(self.identity(logo=upload), message)
            self.assertEqual(self.stored(self.salinas).logo_version, 0)
        with self.subTest('envio'):
            self.identity(logo=png())
            version = self.stored(self.salinas).logo_version
            response = self.client.get(f'/campus/logotipo/{version}.png')
            self.assertEqual((response.status_code, response['Content-Type']), (200, 'image/png'))
            self.assertIn('immutable', response['Cache-Control'])
            self.client.logout()
            self.assertContains(self.client.get('/contas/login/'), f'src="/campus/logotipo/{version}.png"')
            self.assertEqual(self.client.get(f'/campus/logotipo/{version}.png', headers=JANUARIA).status_code, 404)
        with self.subTest('remoção'):
            self.client.force_login(self.admin)
            self.identity(remove_logo='on')
            self.assertEqual(self.stored(self.salinas).logo_version, 0)
            self.assertEqual(self.client.get(f'/campus/logotipo/{version}.png').status_code, 404)
            self.client.logout()
            self.assertContains(self.client.get('/contas/login/'), 'logo-horizontal-negativo')

    def test_sender_name_of_the_campus_signs_its_emails(self):
        Tenant.objects.filter(pk=self.salinas.pk).update(sender_name='IFAgenda Salinas')
        smtp = smtp_settings(from_email='IFAgenda <agenda@ifnmg.edu.br>')
        message = mail.EmailMessage('Assunto', 'Corpo', to=['ana@ifnmg.edu.br'])
        with tenant_context(self.stored(self.salinas)):
            self.assertEqual(smtp.prepare(message, None).from_email, 'IFAgenda Salinas <agenda@ifnmg.edu.br>')
        with tenant_context(self.januaria):
            self.assertEqual(smtp.prepare(message, None).from_email, 'IFAgenda <agenda@ifnmg.edu.br>')


class CampusAdminAccessTests(CampusAdminTestCase):
    def test_only_the_campus_admin_reaches_the_campus_settings(self):
        for user, index, identity in ((self.admin, 200, 200), (self.manager, 200, 403), (self.teacher, 403, 403)):
            with self.case(user=user.email):
                self.client.force_login(user)
                self.assertEqual(self.client.get('/admin/').status_code, index)
                self.assertEqual(self.client.get('/admin/campus/').status_code, identity)
        self.client.force_login(self.admin)
        response = self.client.get('/admin/')
        self.assertContains(response, 'href="/admin/campus/"')
        self.assertContains(response, 'href="/usuarios/"')

    def test_campus_admin_promotes_and_demotes_within_the_campus(self):
        def admin_of(user):
            return Membership.objects.get(user=user).is_tenant_admin

        teacher = self.teacher.pk
        with self.subTest('não administrador'):
            self.client.force_login(self.manager)
            self.assertEqual(self.client.post(f'/usuarios/{teacher}/administrador/conceder/').status_code, 403)
            self.assertFalse(admin_of(self.teacher))
        self.client.force_login(self.admin)
        with self.subTest('promove'):
            self.assertRedirects(self.client.post(f'/usuarios/{teacher}/administrador/conceder/'), '/usuarios/')
            self.assertTrue(admin_of(self.teacher))
            self.assertContains(self.client.get('/usuarios/'), f'/usuarios/{teacher}/administrador/retirar/')
        with self.subTest('rebaixa'):
            self.client.post(f'/usuarios/{teacher}/administrador/retirar/')
            self.assertFalse(admin_of(self.teacher))
        with self.subTest('último administrador'):
            Membership.objects.filter(user=self.manager).update(is_active=False)
            response = self.client.post(f'/usuarios/{self.admin.pk}/administrador/retirar/', follow=True)
            self.assertContains(response, 'capacidade administrativa')
            self.assertTrue(admin_of(self.admin))
        with self.subTest('conta de outro campus'):
            self.assertEqual(self.client.post(f'/usuarios/{self.joao.pk}/administrador/conceder/').status_code, 404)
