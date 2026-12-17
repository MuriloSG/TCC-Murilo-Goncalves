from django.test import TestCase
from config.testing import IsolatedCasesMixin
from django.urls import reverse

from accounts.models import User
from accounts.tests.roles import management_role
from audit import catalog as audit_catalog
from audit.models import AuditLog
from outbox.models import OutboxEntry
from system_settings.models import PASSWORD_FOR_NEW_DESTINATION_MESSAGE, SystemSetting
from platform_admin.tests.base import PlatformTestCase, platform_url
from system_settings.tests.base import SMTP_PASSWORD, configure_smtp

FORM = {
    'host': 'smtp.ifnmg.edu.br',
    'port': '587',
    'security': 'STARTTLS',
    'username': 'agenda',
    'password': SMTP_PASSWORD,
    'from_email': 'IFAgenda <agenda@ifnmg.edu.br>',
}


class GeneralSettingsViewTests(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.register(
            email='admin@ifnmg.edu.br', name='Ana Souza', role=management_role(),
        )
        cls.user.set_tenant_admin(True)

    def setUp(self):
        self.client.force_login(self.user)

    def test_general_settings_through_the_screen(self):
        with self.case('aprovação manual ligada por padrão'):
            self.assertTrue(SystemSetting.objects.general().manual_approval)
            page = self.client.get(reverse('settings_general'))
            self.assertTrue(page.context['form'].initial['manual_approval'])
            self.assertContains(page, 'role="switch"')
        with self.case('desliga com auditoria'):
            response = self.client.post(reverse('settings_general'), {'cancel_deadline_hours': '1', 'audit_enabled': 'on'})
            self.assertRedirects(response, reverse('settings_general'), fetch_redirect_response=False)
            self.assertFalse(SystemSetting.objects.general().manual_approval)
            entry = AuditLog.objects.get(resource_id=SystemSetting.Kind.GENERAL)
            self.assertEqual(
                (entry.old_values['aprovacao_manual'], entry.new_values['aprovacao_manual']), (True, False),
            )
            self.assertContains(self.client.get(reverse('settings_general')), 'Configurações gerais salvas.')
        with self.case('liga de novo pelo htmx, sem sair da página'):
            SystemSetting.objects.save_general(manual_approval=False)
            response = self.client.post(reverse('settings_general'), {'manual_approval': 'on', 'cancel_deadline_hours': '1', 'audit_enabled': 'on'}, headers={'HX-Request': 'true'})
            self.assertContains(response, 'Configurações gerais salvas.')
            self.assertTrue(SystemSetting.objects.general().manual_approval)
        with self.case('prazo de cancelamento'):
            self.client.post(reverse('settings_general'), {'manual_approval': 'on', 'cancel_deadline_hours': '6', 'audit_enabled': 'on'})
            self.assertEqual(SystemSetting.objects.general().cancel_deadline_hours, 6)
            response = self.client.post(reverse('settings_general'), {'manual_approval': 'on', 'cancel_deadline_hours': '200'})
            self.assertFormError(response.context['form'], 'cancel_deadline_hours', 'Informe um prazo entre 0 e 168 horas.')
            self.assertEqual(SystemSetting.objects.general().cancel_deadline_hours, 6)
        with self.case('auditoria desligada não grava nada'):
            self.client.post(reverse('settings_general'), {'manual_approval': 'on', 'cancel_deadline_hours': '1'})
            self.assertFalse(SystemSetting.objects.general().audit_enabled)
            self.assertFalse(AuditLog.objects.filter(resource=audit_catalog.SETTINGS).exists())
            self.assertIsNone(AuditLog.objects.record(audit_catalog.UPDATE, audit_catalog.USER, resource_id=1))
            self.client.post(reverse('settings_general'), {'manual_approval': 'on', 'cancel_deadline_hours': '1', 'audit_enabled': 'on'})
            self.assertEqual(AuditLog.objects.filter(resource=audit_catalog.SETTINGS).count(), 1)


class PlatformSmtpViewTests(PlatformTestCase):
    """O servidor de e-mail é da plataforma: só o superadmin o configura, pelo painel."""

    def test_registers_updates_and_clears_through_the_screens(self):
        with self.case('cadastro'):
            response = self.client.post(platform_url('settings_email_update'), FORM)
            self.assertRedirects(response, platform_url('settings_email'), fetch_redirect_response=False)
            self.assertEqual(SystemSetting.objects.smtp().password, SMTP_PASSWORD)
            page = self.client.get(platform_url('settings_email'))
            self.assertContains(page, 'Servidor de e-mail salvo.')
            self.assertContains(page, 'Configurado')
        with self.case('senha em branco mantém'):
            configure_smtp(from_email='Antigo <antigo@ifnmg.edu.br>')
            self.client.post(platform_url('settings_email_update'), FORM | {'password': ''})
            smtp = SystemSetting.objects.smtp()
            self.assertEqual((smtp.from_email, smtp.password), (FORM['from_email'], SMTP_PASSWORD))
        with self.case('limpeza'):
            configure_smtp()
            response = self.client.post(platform_url('settings_email_clear'))
            self.assertRedirects(response, platform_url('settings_email'), fetch_redirect_response=False)
            self.assertFalse(SystemSetting.objects.exists())
            self.assertContains(self.client.get(platform_url('settings_email')), 'Configuração do servidor de e-mail excluída.')
    def test_refusals_appear_on_the_field(self):
        with self.case('servidor novo sem senha'):
            configure_smtp(host='antigo.ifnmg.edu.br')
            response = self.client.post(platform_url('settings_email_update'), FORM | {'password': ''})
            self.assertFormError(response.context['form'], 'password', PASSWORD_FOR_NEW_DESTINATION_MESSAGE)
            self.assertEqual(SystemSetting.objects.smtp().host, 'antigo.ifnmg.edu.br')
        with self.case('dado inválido'):
            response = self.client.post(platform_url('settings_email_update'), FORM | {'security': 'NENHUMA'})
            self.assertFormError(
                response.context['form'], 'security', 'Use STARTTLS ou SSL/TLS para enviar usuário e senha.',
            )
            self.assertFalse(SystemSetting.objects.exists())

    def test_password_never_reaches_the_screen(self):
        configure_smtp()
        for name in ('settings_email', 'settings_email_update'):
            with self.subTest(name):
                response = self.client.get(platform_url(name))
                self.assertNotContains(response, SMTP_PASSWORD)
                self.assertNotContains(response, SystemSetting.objects.get().value['password'])
        form = self.client.get(platform_url('settings_email_update')).context['form']
        self.assertNotIn('password', form.initial)

