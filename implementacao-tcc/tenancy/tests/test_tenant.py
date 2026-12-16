from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.test import SimpleTestCase, TestCase
from django.test.utils import isolate_apps

from config.testing import IsolatedCasesMixin
from tenancy.checks import model_managers, tenant_managers
from tenancy.managers import TenantManager, TenantQuerySet, UnscopedManager
from tenancy.models import Tenant, TenantAwareModel


class TenantSlugTests(IsolatedCasesMixin, TestCase):
    def test_slug_must_be_a_subdomain_label_not_reserved(self):
        for slug in ('januaria', 'montes-claros', 'c10'):
            with self.case(slug):
                Tenant(name='Campus', short_name='C', slug=slug).full_clean()
        for slug in ('ab', 'Salinas', 'são-joão', '1campus', 'campus-', 'a--b', 'admin', 'www', 'x' * 41):
            with self.case(slug), self.assertRaises(ValidationError) as raised:
                Tenant(name='Campus', short_name='C', slug=slug).full_clean()
            self.assertIn('slug', raised.exception.message_dict)
        for slug in ('a--b', 'Salinas', 'campus-'):
            with self.case(f'banco: {slug}'), self.assertRaises(IntegrityError), transaction.atomic():
                Tenant.objects.create(name='Campus', short_name='C', slug=slug)


class ManagerCheckTests(SimpleTestCase):
    def test_project_models_pass(self):
        self.assertEqual(tenant_managers(None), [])

    @isolate_apps('tenancy')
    def test_managers_that_do_not_filter_are_refused(self):
        class RoomQuerySet(TenantQuerySet):
            pass

        class Good(TenantAwareModel):
            objects = TenantManager.from_queryset(RoomQuerySet)()

        class PlainDefault(TenantAwareModel):
            objects = models.Manager()

        class AsManager(TenantAwareModel):
            objects = RoomQuerySet.as_manager()

        class ExtraPlain(TenantAwareModel):
            objects = TenantManager()
            everything = models.Manager()

        class UnscopedDefault(TenantAwareModel):
            objects = UnscopedManager()

        expected = {Good: [], PlainDefault: ['tenancy.E001'], AsManager: ['tenancy.E001'],
                    ExtraPlain: ['tenancy.E002'], UnscopedDefault: ['tenancy.E001']}
        for model, ids in expected.items():
            with self.subTest(model.__name__):
                self.assertEqual([error.id for error in model_managers(model)], ids)
