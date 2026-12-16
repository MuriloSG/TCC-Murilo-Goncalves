"""Runner dos testes: hosts de campus nas requisições e registro dos bancos de teste que criou.

Os bancos registrados são os únicos liberados pela trava sem o banco local.
"""

import logging
import os

from django.conf import settings
from django.db import connections
from django.test.client import RequestFactory
from django.test.runner import DiscoverRunner

created_test_databases = set()

TEST_BASE_DOMAIN = 'testserver'
TEST_TENANT_HOST = f'salinas.{TEST_BASE_DOMAIN}'


class TestRunner(DiscoverRunner):
    """Deixa os loggers em WARNING após a descoberta, que reconfigura o log, salvo com `DJANGO_LOG_LEVEL`.

    As requisições de teste, do `Client` e do `RequestFactory`, saem por padrão do host do Campus Salinas,
    criado pela migration `tenancy.0002_salinas`, porque o `TenantMiddleware` responde 404 a host sem
    campus. Um teste escolhe outro host com `HTTP_HOST` ou `headers={'host': ...}`.

    A suíte roda dentro do Campus Salinas, como cada requisição roda dentro do campus do host: os testes
    gravam e leem os models de campus sem abrir o contexto. Teste que confere o comportamento sem campus usa
    `tenancy.context.without_tenant`, e thread criada pelo teste abre o próprio contexto.
    """

    def run_suite(self, suite, **kwargs):
        from tenancy.context import tenant_context
        from tenancy.models import Tenant

        with tenant_context(Tenant.objects.get(slug=TEST_TENANT_HOST.partition('.')[0])):
            return super().run_suite(suite, **kwargs)

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self.saved_tenant_settings = settings.TENANT_BASE_DOMAIN, settings.DEFAULT_TENANT
        settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, f'.{TEST_BASE_DOMAIN}']
        settings.TENANT_BASE_DOMAIN = TEST_BASE_DOMAIN
        settings.DEFAULT_TENANT = ''
        base_environ = RequestFactory._base_environ
        self.saved_base_environ = base_environ
        RequestFactory._base_environ = lambda factory, **request: {
            'HTTP_HOST': TEST_TENANT_HOST, **base_environ(factory, **request),
        }

    def teardown_test_environment(self, **kwargs):
        RequestFactory._base_environ = self.saved_base_environ
        settings.TENANT_BASE_DOMAIN, settings.DEFAULT_TENANT = self.saved_tenant_settings
        super().teardown_test_environment(**kwargs)

    def setup_databases(self, **kwargs):
        level = os.environ.setdefault('DJANGO_LOG_LEVEL', 'WARNING').upper()
        for name in settings.APP_LOGGERS:
            logging.getLogger(name).setLevel(level)
        old_config = super().setup_databases(**kwargs)
        for alias in connections:
            creation = connections[alias].creation
            created_test_databases.add((alias, connections[alias].settings_dict['NAME']))
            created_test_databases.update(
                (alias, creation.get_test_db_clone_settings(str(index))['NAME'])
                for index in range(1, self.parallel + 1)
            )
        return old_config

    def teardown_databases(self, old_config, **kwargs):
        try:
            super().teardown_databases(old_config, **kwargs)
        finally:
            created_test_databases.clear()
