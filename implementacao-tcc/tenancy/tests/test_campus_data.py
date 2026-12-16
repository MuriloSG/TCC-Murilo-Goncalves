"""Dados de dois campi com os mesmos nomes: unicidade por campus, leitura isolada e processos sem requisição."""

from unittest import mock

from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.test import TestCase

from accounts.models import Role, User
from audit import catalog
from audit.models import AuditLog
from config.testing import IsolatedCasesMixin
from imports import worker as import_worker
from imports.models import Import
from outbox import handlers
from outbox.models import OutboxEntry
from outbox.worker import process_next
from schedule.models import AllocationTeacher, Semester, Space, Teacher
from system_settings.models import SystemSetting
from system_settings.tests.base import configure_smtp
from tenancy.context import current_tenant, platform_scope, tenant_context, without_tenant
from tenancy.exceptions import CrossTenantReference, TenantContextMissing
from tenancy.models import Tenant


class CampusDataTests(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.salinas = Tenant.objects.get(slug='salinas')
        cls.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')
        for tenant in (cls.salinas, cls.januaria):
            with tenant_context(tenant):
                Space.objects.register('Lab 1')
                Teacher.objects.resolve('Ana')
                Semester.objects.resolve('2027/1')
        with tenant_context(cls.januaria):
            Role.objects.create(code='DOCENTE', name='Docente')
        cls.user = User.objects.create(email='ana@ifnmg.edu.br', name='Ana Souza')

    def test_names_repeat_across_campi_but_not_inside_one(self):
        with tenant_context(self.januaria):
            self.assertEqual(list(Space.objects.values_list('name', flat=True)), ['Lab 1'])
            cases = {
                'espaço': lambda: Space(name='LAB 1').full_clean(),
                'semestre': lambda: Semester(code='2027/1').full_clean(),
                'perfil': lambda: Role(code='DOCENTE', name='Outro nome').full_clean(),
            }
            for name, validate in cases.items():
                with self.subTest(name), self.assertRaises(ValidationError) as raised:
                    validate()
                self.assertTrue({'name', 'code'} & set(raised.exception.message_dict))
        with platform_scope('Conferência dos testes'):
            self.assertEqual(Space.all_tenants.filter(name='Lab 1').count(), 2)

    def test_teachers_of_a_lesson_come_from_its_campus(self):
        with tenant_context(self.januaria):
            other_teacher = Teacher.objects.get()
        with self.assertRaises(CrossTenantReference):
            AllocationTeacher.objects.bulk_create([AllocationTeacher(teacher=other_teacher)])

    def test_settings_are_per_campus_and_smtp_is_of_the_platform(self):
        configure_smtp()
        SystemSetting.objects.save_general(audit_enabled=False)
        with tenant_context(self.januaria):
            self.assertTrue(SystemSetting.objects.general().audit_enabled)
            self.assertIsNotNone(SystemSetting.objects.smtp())
        self.assertFalse(SystemSetting.objects.general().audit_enabled)
        with without_tenant(), self.assertRaises(TenantContextMissing):
            SystemSetting.objects.general()

    def test_audit_log_is_read_per_campus(self):
        with tenant_context(self.januaria):
            AuditLog.objects.record(catalog.UPDATE, catalog.SETTINGS, resource_id='januaria')
        with without_tenant():
            platform = AuditLog.objects.record(catalog.UPDATE, catalog.SETTINGS, resource_id='plataforma')
            with self.assertRaises(TenantContextMissing):
                list(AuditLog.objects.all())
            with platform_scope('Conferência dos testes'):
                self.assertEqual(AuditLog.objects.filter(resource=catalog.SETTINGS).count(), 2)
        self.assertIsNone(platform.tenant_id)
        self.assertFalse(AuditLog.objects.filter(resource=catalog.SETTINGS).exists())

    def test_workers_run_each_item_in_its_campus(self):
        with self.case('envio de e-mail'):
            configure_smtp()
            seen = []
            with tenant_context(self.januaria):
                OutboxEntry.objects.enqueue('TESTE', 1)

            def handler(reference):
                seen.append(current_tenant())
                return EmailMessage('Assunto', 'Corpo', to=['pessoa@ifnmg.edu.br'])

            with mock.patch.dict(handlers._handlers, {'TESTE': handler}), without_tenant():
                self.assertTrue(process_next())
            self.assertEqual(seen, [self.januaria])
        with self.case('importação'):
            with tenant_context(self.januaria):
                importation = Import.objects.request_preview(mock.Mock(kind='ESPACO'), [], 'espacos.xlsx', self.user)
            seen = []
            with (
                mock.patch.object(import_worker, 'get_definition', return_value=object()),
                mock.patch.object(Import, 'reserve', lambda self: None),
                mock.patch.object(import_worker, 'execute', lambda importation, definition: seen.append(current_tenant())),
                without_tenant(),
            ):
                self.assertTrue(import_worker.process_next())
            self.assertEqual((seen, importation.tenant), ([self.januaria], self.januaria))
