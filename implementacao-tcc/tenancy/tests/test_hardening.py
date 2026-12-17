"""Endurecimento: restrições compostas no banco, rotas com identificador e varredura do código."""

import re
from datetime import date, time
from unittest import mock

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.urls import URLResolver, get_resolver, reverse

from accounts import permissions
from accounts.models import Role, User
from accounts.tests.roles import management_role
from audit import catalog
from audit.models import AuditLog
from bookings.tests.base import NOW, REQUESTER, academic, submit, user_with
from config.testing import IsolatedCasesMixin
from imports.models import Import
from notices.models import Notification
from schedule.models import ClassGroup, Course, Semester, Space, SpaceName, Stage, Subject, TimeSlot
from tenancy.composite_keys import expected_constraints
from tenancy.context import tenant_context
from tenancy.models import Tenant, TenantAwareModel
from ui.tests.files import python_files, relative

ROUTE_RECORDS = {
    'user_': 'user', 'user_import_': 'importation', 'role_': 'role', 'audit_log_detail': 'audit',
    'notification_open': 'notification', 'spaces_': 'space', 'courses_': 'course', 'semesters_slot_': 'slot',
    'semesters_slot_create': 'semester',
    'semesters_': 'semester', 'subjects_': 'subject', 'class_groups_': 'class_group',
    'space_allocation_import_': 'importation', 'agenda_my_request': 'request', 'agenda_review_': 'request',
    'report_heatmap_cell': 'slot',
}
"""Registro de outro campus usado em cada rota com identificador, pelo prefixo do nome da rota."""

ROUTES_WITHOUT_RECORD = {'tenant_logo': 'versão do logotipo, público'}

GLOBAL_MODELS = {'accounts.User', 'accounts.Permission', 'tenancy.Tenant', 'audit.AuditLog', 'outbox.OutboxEntry', 'system_settings.SystemSetting'}
"""Models sem `TenantAwareModel`: as contas e o catálogo são da plataforma; os outros têm campus opcional."""

RAW_SQL = re.compile(r'\.raw\(|RawSQL|\.extra\(|\.cursor\(\)')
RAW_SQL_ALLOWED = {'imports/worker.py', 'accounts/utils.py', 'accounts/management/commands/clear_data.py', 'tenancy/composite_keys.py'}
ALL_TENANTS_ALLOWED = {
    'tenancy/context.py', 'tenancy/managers.py', 'tenancy/models.py', 'platform_admin/views.py', 'imports/worker.py',
    'imports/models.py', 'accounts/models.py', 'schedule/public_cache.py',
}
CACHE_CALL = re.compile(r'\bcache\.(get|set|add|delete|incr|decr|get_many|set_many|delete_many|get_or_set)\(')
CACHE_ALLOWED = {'schedule/public_cache.py', 'tenancy/hosts.py'}


def campus_routes(patterns=None, prefix=''):
    for pattern in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(pattern, URLResolver):
            yield from campus_routes(pattern.url_patterns, prefix + str(pattern.pattern))
        else:
            yield prefix + str(pattern.pattern), pattern.name


class HardeningTests(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.register(email='admin@ifnmg.edu.br', name='Ana Souza', role=management_role())
        cls.admin.set_tenant_admin(True)
        cls.salinas_space = Space.objects.register('Lab 1')
        cls.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')
        with tenant_context(cls.januaria), mock.patch('django.utils.timezone.now', return_value=NOW):
            requester = user_with('pedro@ifnmg.edu.br', *REQUESTER)
            space = Space.objects.register('Lab 1')
            semester, _ = Semester.objects.resolve('2027/1')
            course, _ = Course.objects.resolve('INFORMÁTICA', stage=Stage.SECONDARY)
            cls.records = {
                'user': requester,
                'role': Role.objects.get(code='PEDRO'),
                'importation': Import.objects.create(kind='ENSALAMENTO', status=Import.Status.VALIDATED, file_name='grade.xlsx', created_by=requester),
                'audit': AuditLog.objects.record(catalog.UPDATE, catalog.SPACE, resource_id=space.pk),
                'notification': Notification.objects.create(recipient=cls.admin, type='AVISO', title='Aviso', message='Aviso do campus.'),
                'space': space,
                'course': course,
                'semester': semester,
                'slot': TimeSlot.objects.resolve(semester, time(7, 0), time(7, 50))[0],
                'subject': Subject.objects.resolve('Redes')[0],
                'class_group': ClassGroup.objects.resolve(course, '1º ANO A')[0],
                'request': submit(requester, space, assignment=academic(teacher='PEDRO')),
            }

    def setUp(self):
        self.client.force_login(self.admin)

    def record_for(self, name):
        prefix = max((prefix for prefix in ROUTE_RECORDS if name.startswith(prefix)), key=len, default=None)
        return prefix and self.records[ROUTE_RECORDS[prefix]]

    def test_every_route_with_an_identifier_hides_the_records_of_another_campus(self):
        routes = [(route, name) for route, name in campus_routes() if '<int:' in route and name not in ROUTES_WITHOUT_RECORD]
        for route, name in routes:
            with self.case(name):
                record = self.record_for(name)
                self.assertIsNotNone(record, f'A rota {name} precisa de um registro em ROUTE_RECORDS.')
                args = [date(2027, 3, 1).isoformat(), record.pk] if name == 'report_heatmap_cell' else [record.pk]
                url = reverse(name, args=args)
                statuses = {self.client.get(url).status_code, self.client.post(url).status_code}
                self.assertIn(404, statuses, url)
                self.assertLessEqual(statuses, {404, 405}, url)
        with self.case('nada mudou em Januária'):
            with tenant_context(self.januaria):
                self.records['request'].refresh_from_db()
                self.assertEqual(self.records['request'].status, 'PENDENTE')
                self.assertTrue(User.objects.get(pk=self.records['user'].pk).active_membership())

    def test_database_refuses_references_to_another_campus(self):
        with self.case('toda FK entre models de campus tem a restrição composta'):
            test_tables = tuple(model._meta.db_table for model in apps.get_models() if '.tests.' in model.__module__)
            names = [name for name, _sql in expected_constraints(apps) if not name.startswith(test_tables)]
            with connection.cursor() as cursor:
                cursor.execute('SELECT conname FROM pg_constraint WHERE conname = ANY(%s)', [names])
                self.assertEqual({row[0] for row in cursor.fetchall()}, set(names))
            self.assertEqual(len(names), 42)
        with self.case('nem SQL cru grava a referência'):
            alias = SpaceName.objects.filter(space=self.salinas_space).first()
            with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute('UPDATE schedule_spacename SET space_id = %s WHERE id = %s', [self.records['space'].pk, alias.pk])
                cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')

    def test_code_scan_keeps_the_known_escape_routes_closed(self):
        with self.case('models sem campus'):
            unscoped = {model._meta.label for model in apps.get_models() if not issubclass(model, TenantAwareModel)}
            project = {label for label in unscoped if not label.startswith(('auth.', 'contenttypes.', 'sessions.', 'account.'))}
            self.assertEqual(project, GLOBAL_MODELS)
        files = {str(relative(path)): path.read_text() for path in python_files()}
        for label, pattern, allowed in (
            ('SQL cru', RAW_SQL, RAW_SQL_ALLOWED),
            ('all_tenants', re.compile(r'\ball_tenants\b'), ALL_TENANTS_ALLOWED),
            ('chave de cache', CACHE_CALL, CACHE_ALLOWED),
        ):
            with self.case(label):
                found = {path for path, text in files.items() if pattern.search(text)}
                self.assertLessEqual(found, allowed, f'{label} fora dos módulos conferidos: {sorted(found - allowed)}')

    def test_remaining_attack_scenarios(self):
        """Cenários S-08, S-17, S-26 e S-28 do documento de segurança; os outros têm teste próprio."""
        with self.case('S-08: o logotipo de outro campus não é servido no endereço deste'):
            self.januaria.logo, self.januaria.logo_version = b'\x89PNG', 7
            self.januaria.save(update_fields=['logo', 'logo_version'])
            self.client.logout()
            self.assertEqual(self.client.get(reverse('tenant_logo', args=[7])).status_code, 404)
            self.assertEqual(self.client.get(reverse('tenant_logo', args=[7]), headers={'host': 'januaria.testserver'}).status_code, 200)
        with self.case('S-17: o campus nunca vem da sessão'):
            self.client.force_login(self.admin)
            session = self.client.session
            session.update({'tenant': self.januaria.pk, 'tenant_id': self.januaria.pk, 'campus': 'januaria'})
            session.save()
            response = self.client.get(reverse('spaces_list'))
            self.assertEqual({space.tenant_id for space in response.context['spaces']}, {self.salinas_space.tenant_id})
        with self.case('S-26: o cookie CSRF é só do endereço'):
            self.assertIsNone(settings.CSRF_COOKIE_DOMAIN)
        with self.case('S-28: nenhum perfil concede a permissão da plataforma'):
            with self.assertRaisesMessage(ValidationError, 'Permissões inexistentes no catálogo: PLATAFORMA.ADMINISTRAR.'):
                Role.objects.create_role(code='ESCALADA', name='Escalada', permissions=[permissions.BOOKING_VIEW, permissions.PLATFORM_ADMIN])
            self.assertFalse(User.objects.get(pk=self.admin.pk).has_perm(permissions.PLATFORM_ADMIN))
