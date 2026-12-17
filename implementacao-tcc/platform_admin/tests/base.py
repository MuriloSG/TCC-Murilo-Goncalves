"""Base dos testes do painel: cliente no host `admin.` e rotas do URLConf da plataforma."""

import time

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from accounts.reauthentication import AUTHENTICATED_AT
from config.testing import IsolatedCasesMixin
from audit.models import AuditLog
from tenancy.context import platform_scope, without_tenant
from tenancy.middleware import PLATFORM_URLCONF

PLATFORM_HOST = 'admin.testserver'


def platform_audit(**filters):
    """Registros de auditoria de todos os campi e da plataforma, fora do campus que o runner abre."""
    with without_tenant(), platform_scope('Teste da auditoria da plataforma'):
        return list(AuditLog.objects.filter(**filters))


def platform_url(name, *args):
    return reverse(name, urlconf=PLATFORM_URLCONF, args=args)


class PlatformTestCase(IsolatedCasesMixin, TestCase):
    """Superadmin sem vínculo com campus, logado no painel com login recente."""

    @classmethod
    def setUpTestData(cls):
        with without_tenant():
            cls.superadmin = User.objects.create_superadmin(email='plataforma@ifnmg.edu.br', name='Paula Lima', password='Senha-forte-123')

    def setUp(self):
        self.client = self.client_class(HTTP_HOST=PLATFORM_HOST)
        self.login(self.superadmin)

    def login(self, user, recent=True):
        self.client.force_login(user)
        session = self.client.session
        session[AUTHENTICATED_AT] = int(time.time()) if recent else 0
        session.save()
