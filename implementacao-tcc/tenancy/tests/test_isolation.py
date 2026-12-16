import asyncio

from asgiref.sync import sync_to_async
from django.db import models, transaction
from django.db.models import F
from django.test import TestCase

from config.testing import IsolatedCasesMixin
from tenancy.context import current_tenant, platform_scope, platform_scope_reason, tenant_context, without_tenant
from tenancy.exceptions import CrossTenantReference, CrossTenantWrite, PlatformScopeRequired, TenantContextMissing
from tenancy.models import Tenant
from tenancy.tests.models import MODULE_LEVEL_ROOMS, Building, Room, create_tables


class TenantDataTestCase(IsolatedCasesMixin, TestCase):
    """Dois campi com um prédio e uma sala cada; a classe roda fora do campus que o runner abre."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(without_tenant())
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        create_tables()
        cls.salinas = Tenant.objects.get(slug='salinas')
        cls.januaria = Tenant.objects.create(name='Campus Januária', short_name='Januária', slug='januaria')
        with tenant_context(cls.salinas):
            cls.building = Building.objects.create(name='Prédio A')
            cls.room = Room.objects.create(building=cls.building, name='Sala 1')
        with tenant_context(cls.januaria):
            cls.other_building = Building.objects.create(name='Prédio B')
            cls.other_room = Room.objects.create(building=cls.other_building, name='Sala 9')

    def names(self, queryset):
        return sorted(queryset.values_list('name', flat=True))


class ReadIsolationTests(TenantDataTestCase):
    def test_reads_only_the_current_tenant(self):
        with tenant_context(self.salinas):
            with self.subTest('manager padrão'):
                self.assertEqual(self.names(Room.objects.all()), ['Sala 1'])
                self.assertEqual(Room.objects.count(), 1)
                self.assertFalse(Room.objects.filter(pk=self.other_room.pk).exists())
            with self.subTest('relação reversa'):
                self.assertEqual(self.names(Building.objects.get().rooms.all()), ['Sala 1'])
            with self.subTest('agregação'):
                self.assertEqual(Room.objects.aggregate(total=models.Count('pk'))['total'], 1)
            with self.subTest('get de outro campus'):
                with self.assertRaises(Room.DoesNotExist):
                    Room.objects.get(pk=self.other_room.pk)

    def test_module_level_queryset_follows_the_context_at_evaluation(self):
        for tenant, expected in ((self.salinas, ['Sala 1']), (self.januaria, ['Sala 9'])):
            with self.subTest(tenant=tenant.slug), tenant_context(tenant):
                self.assertEqual(self.names(MODULE_LEVEL_ROOMS.all()), expected)

    def test_missing_context_refuses_instead_of_listing_everything(self):
        queryset = Room.objects.all()
        operations = {
            'listar': lambda: list(queryset),
            'contar': queryset.count,
            'existe': queryset.exists,
            'relação reversa': lambda: list(self.building.rooms.all()),
            'atualizar': lambda: Room.objects.update(seats=1),
            'excluir': lambda: Room.objects.all().delete(),
        }
        for name, operation in operations.items():
            with self.case(name), self.assertRaises(TenantContextMissing), transaction.atomic():
                operation()

    def test_all_tenants_requires_platform_scope(self):
        with self.subTest('fora do platform_scope'):
            with self.assertRaises(PlatformScopeRequired):
                Room.all_tenants.all()
            with tenant_context(self.salinas), self.assertRaises(PlatformScopeRequired):
                Room.all_tenants.count()
        with self.subTest('dentro do platform_scope'):
            with platform_scope('Conferência dos testes'):
                self.assertEqual(self.names(Room.all_tenants.all()), ['Sala 1', 'Sala 9'])
        with self.subTest('motivo obrigatório'):
            for reason in ('', '   ', None):
                with self.assertRaises(ValueError), platform_scope(reason):
                    pass


class ContextTests(TenantDataTestCase):
    def test_blocks_nest_and_restore_the_previous_value(self):
        with self.subTest('aninhamento'):
            with tenant_context(self.salinas):
                with tenant_context(self.januaria):
                    self.assertEqual(current_tenant(), self.januaria)
                self.assertEqual(current_tenant(), self.salinas)
            self.assertIsNone(current_tenant())
        with self.subTest('exceção dentro do bloco'):
            with self.assertRaises(KeyError), tenant_context(self.salinas), platform_scope('Teste'):
                raise KeyError
            self.assertIsNone(current_tenant())
            self.assertIsNone(platform_scope_reason())
        with self.subTest('campus não gravado'):
            for tenant in (None, Tenant(name='Novo', short_name='Novo', slug='novo')):
                with self.assertRaises(TenantContextMissing), tenant_context(tenant):
                    pass

    async def test_async_tasks_keep_their_own_tenant(self):
        async def rooms_of(tenant):
            with tenant_context(tenant):
                await asyncio.sleep(0)
                return await sync_to_async(self.names)(Room.objects.all())

        results = await asyncio.gather(rooms_of(self.salinas), rooms_of(self.januaria))
        self.assertEqual(results, [['Sala 1'], ['Sala 9']])
        self.assertIsNone(current_tenant())


class SaveTests(TenantDataTestCase):
    def test_save_takes_the_tenant_from_the_context(self):
        with self.case('preenche pelo contexto'), tenant_context(self.januaria):
            building = Building.objects.create(name='Prédio C')
            self.assertEqual(building.tenant, self.januaria)
        with self.case('validação do formulário'), tenant_context(self.januaria):
            building = Building(name='Prédio D')
            building.full_clean()
            self.assertEqual(building.tenant_id, self.januaria.pk)
        with self.case('platform_scope com campus definido'), platform_scope('Carga inicial'):
            Building(name='Prédio E', tenant=self.salinas).save()
            self.assertEqual(Building.all_tenants.get(name='Prédio E').tenant, self.salinas)

    def test_save_refuses_writes_outside_the_current_tenant(self):
        cases = {
            'campus diferente do contexto': (CrossTenantWrite, self.salinas, lambda: Building(
                name='X', tenant=self.januaria).save()),
            'troca do campus gravado': (CrossTenantWrite, self.salinas, lambda: self.move_building()),
            'sem contexto, mesmo com campus': (TenantContextMissing, None, lambda: Building(
                name='X', tenant=self.salinas).save()),
            'platform_scope sem campus': (TenantContextMissing, None, lambda: self.save_in_platform_scope()),
            'referência a outro campus': (CrossTenantReference, self.salinas, lambda: Room(
                building=self.other_building, name='X').save()),
            'identificador de outro campus': (CrossTenantReference, self.salinas, lambda: Room(
                building_id=self.other_building.pk, name='X').save()),
        }
        for name, (error, tenant, operation) in cases.items():
            with self.case(name), self.assertRaises(error):
                if tenant is None:
                    operation()
                else:
                    with tenant_context(tenant):
                        operation()

    def move_building(self):
        building = Building.objects.get(pk=self.building.pk)
        building.tenant = self.januaria
        building.save()

    def save_in_platform_scope(self):
        with platform_scope('Teste'):
            Building(name='X').save()


class BulkWriteTests(TenantDataTestCase):
    def test_bulk_create_applies_the_save_rules(self):
        with self.case('preenche o campus'), tenant_context(self.salinas):
            Room.objects.bulk_create([Room(building=self.building, name='Sala 2')])
            self.assertEqual(self.names(Room.objects.all()), ['Sala 1', 'Sala 2'])
        cases = {
            'campus diferente': (CrossTenantWrite, [Building(name='X', tenant=self.januaria)], Building),
            'referência a outro campus': (CrossTenantReference, [
                Room(building=self.building, name='X'), Room(building_id=self.other_building.pk, name='Y'),
            ], Room),
        }
        for name, (error, objs, model) in cases.items():
            with self.case(name), tenant_context(self.salinas), self.assertRaises(error):
                model.objects.bulk_create(objs)
        with self.case('sem contexto'), self.assertRaises(TenantContextMissing):
            Building.objects.bulk_create([Building(name='X', tenant=self.salinas)])

    def test_update_refuses_tenant_change_and_foreign_references(self):
        with self.case('mesmo campus e expressões'), tenant_context(self.salinas):
            Room.objects.update(seats=F('seats') + 10, building=self.building)
            self.assertEqual(Room.objects.get().seats, 10)
            self.assertEqual(Room._base_manager.get(pk=self.other_room.pk).seats, 0)
        cases = {
            'troca de campus': (CrossTenantWrite, {'tenant': self.januaria}),
            'troca do identificador do campus': (CrossTenantWrite, {'tenant_id': self.januaria.pk}),
            'instância de outro campus': (CrossTenantReference, {'building': self.other_building}),
            'identificador de outro campus': (CrossTenantReference, {'building_id': self.other_building.pk}),
        }
        for name, (error, values) in cases.items():
            with self.case(name), tenant_context(self.salinas), self.assertRaises(error):
                Room.objects.update(**values)

    def test_bulk_update_refuses_tenant_change_and_foreign_rows(self):
        with tenant_context(self.salinas):
            room = Room.objects.get()
        with self.case('mesmo campus'), tenant_context(self.salinas):
            room.seats = 30
            Room.objects.bulk_update([room], ['seats'])
            self.assertEqual(Room.objects.get().seats, 30)
        cases = {
            'campo do campus': (CrossTenantWrite, room, ['tenant']),
            'registro de outro campus': (CrossTenantWrite, self.other_room, ['seats']),
            'referência a outro campus': (CrossTenantReference, Room(
                pk=room.pk, tenant=self.salinas, building=self.other_building, name='Sala 1'), ['building']),
        }
        for name, (error, obj, fields) in cases.items():
            with self.case(name), tenant_context(self.salinas), self.assertRaises(error):
                Room.objects.bulk_update([obj], fields)
