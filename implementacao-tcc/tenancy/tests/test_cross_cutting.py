"""Componentes fora do ORM com dois campi: cache público, filas, e-mails, telas e notificações em tempo real."""

from datetime import timedelta
from unittest import mock

from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from channels.db import database_sync_to_async
from django.core import mail
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from accounts.emails import password_link
from accounts.models import User
from accounts.tests.roles import management_role, requester_role
from config.testing import IsolatedCasesMixin
from imports.models import Import
from notices import catalog
from notices.consumers import CHANGED, NotificationsConsumer, group_name
from notices.models import Notification
from outbox.models import OutboxEntry
from schedule import public_cache
from schedule.models import Space
from schedule.tests.test_public_cache import LOCMEM, CleanPublicCache
from tenancy.context import platform_scope, require_tenant, tenant_context
from tenancy.models import Tenant

JANUARIA = {'host': 'januaria.testserver'}


def generation(tenant):
    return public_cache.current_generation(tenant.pk)


@override_settings(CACHES=LOCMEM)
class PublicCacheTests(CleanPublicCache, IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.salinas = require_tenant()
        cls.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')

    def test_entries_and_invalidation_belong_to_each_campus(self):
        with self.case('entradas separadas'):
            public_cache.Lookup().fetch(public_cache.OPTIONS, {'semester': '*'}, lambda: 'salinas')
            with tenant_context(self.januaria):
                lookup = public_cache.Lookup()
                self.assertEqual(lookup.fetch(public_cache.OPTIONS, {'semester': '*'}, lambda: 'januaria'), 'januaria')
                self.assertEqual(lookup.status, public_cache.MISS)
        with self.case('escrita invalida só o campus dela'):
            before = generation(self.salinas), generation(self.januaria)
            with self.captureOnCommitCallbacks(execute=True):
                with tenant_context(self.januaria):
                    Space.objects.register('Lab 1')
            self.assertEqual((generation(self.salinas), generation(self.januaria)), (before[0], before[1] + 1))
        with self.case('conta invalida os campi dos vínculos'):
            user = User.objects.register(email='ana@ifnmg.edu.br', name='Ana', role=requester_role())
            with tenant_context(self.januaria):
                User.objects.register(email='ana@ifnmg.edu.br', name='Ana', role=requester_role())
            Tenant.objects.create(name='IFNMG Campus Arinos', short_name='Arinos', slug='arinos')
            with mock.patch.object(public_cache, 'invalidate_on_commit') as invalidate:
                user.name = 'Ana Lima'
                user.save(update_fields=['name'])
            self.assertEqual(sorted(call.args[0] for call in invalidate.call_args_list), [self.salinas.pk, self.januaria.pk])


class QueueAndEmailTests(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')
        with tenant_context(cls.januaria):
            cls.maria = User.objects.register(email='maria@ifnmg.edu.br', name='Maria', role=requester_role())

    def test_deactivated_campus_queues_wait_for_the_reactivation(self):
        past = timezone.now() - timedelta(minutes=1)
        OutboxEntry.objects.all().delete()
        OutboxEntry.objects.create(kind='PLATAFORMA', reference='1', next_attempt_at=past)
        with tenant_context(self.januaria):
            OutboxEntry.objects.enqueue('TESTE', 1)
            Import.objects.create(
                kind='USUARIO', status=Import.Status.RECEIVED, file_name='a.csv', created_by=self.maria,
                operation=Import.Operation.PREVIEW, next_attempt_at=past,
            )
        OutboxEntry.objects.filter(kind='TESTE').update(next_attempt_at=past)

        def due():
            with platform_scope('Teste: filas de todos os campi'):
                return (
                    sorted(OutboxEntry.objects.due().values_list('kind', flat=True)),
                    Import.all_tenants.due().count(),
                )

        self.assertEqual(due(), (['PLATAFORMA', 'TESTE'], 1))
        Tenant.objects.filter(pk=self.januaria.pk).update(is_active=False)
        self.assertEqual(due(), (['PLATAFORMA'], 0))

    @override_settings(SITE_URL='https://testserver')
    def test_email_link_and_text_name_the_campus_of_the_entry(self):
        with tenant_context(self.januaria):
            message = password_link(self.maria.pk)
        self.assertIn('https://januaria.testserver/contas/senha/redefinir/', message.body)
        self.assertIn('espaços do IFNMG Campus Januária.', message.body)
        self.assertEqual(mail.outbox, [])

    def test_screens_name_the_campus_of_the_host(self):
        with self.case('login'):
            response = self.client.get('/contas/login/', headers=JANUARIA)
            self.assertContains(response, '<p class="auth-foot">IFNMG Campus Januária</p>', html=True)
            self.assertNotContains(response, 'Salinas')
        with self.case('cabeçalho'):
            with tenant_context(self.januaria):
                admin = User.objects.register(email='chefe@ifnmg.edu.br', name='Chefe', role=management_role())
                admin.set_tenant_admin(True)
            self.client.force_login(admin)
            self.assertContains(self.client.get('/perfil/', headers=JANUARIA), 'Administrador do campus · Januária')


class RealtimeTests(TransactionTestCase):
    serialized_rollback = True

    def setUp(self):
        self.salinas = require_tenant()
        self.januaria = Tenant.objects.create(name='IFNMG Campus Januária', short_name='Januária', slug='januaria')
        self.ana = User.objects.register('ana@ifnmg.edu.br', 'Ana', requester_role())
        with tenant_context(self.januaria):
            User.objects.register('ana@ifnmg.edu.br', 'Ana', requester_role())
        self.ana.activate_tenant(self.salinas)

    async def connect(self, tenant):
        communicator = WebsocketCommunicator(NotificationsConsumer.as_asgi(), '/ws/notificacoes/')
        communicator.scope['user'] = await database_sync_to_async(User.objects.get)(pk=self.ana.pk)
        communicator.scope['tenant'] = tenant
        connected, _ = await communicator.connect()
        return communicator, connected

    async def test_connection_follows_the_active_campus(self):
        with self.subTest('campus que não é o ativo'):
            _, connected = await self.connect(self.januaria)
            self.assertFalse(connected)
        communicator, connected = await self.connect(self.salinas)
        self.assertTrue(connected)
        with self.subTest('aviso de outro campus'):
            await get_channel_layer().group_send(group_name(self.januaria.pk, self.ana.pk), {'type': CHANGED})
            self.assertTrue(await communicator.receive_nothing(timeout=0.3))
        with self.subTest('aviso do campus'):
            def notify():
                Notification.objects.notify(self.ana, catalog.INFORMATION, 'Nova versão do sistema', 'Mensagem.')

            await database_sync_to_async(notify)()
            self.assertEqual(await communicator.receive_json_from(), {'evento': 'notificacoes'})
        with self.subTest('troca de campus encerra a conexão'):
            await database_sync_to_async(self.ana.activate_tenant)(self.januaria)
            self.assertEqual((await communicator.receive_output(timeout=2))['type'], 'websocket.close')
