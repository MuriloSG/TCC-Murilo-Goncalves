from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.client import RequestFactory

from config.testing import IsolatedCasesMixin
from tenancy.checks import deployment_settings
from tenancy.context import current_tenant, without_tenant
from tenancy.middleware import TenantMiddleware
from tenancy.models import Tenant


def run(host, **extra):
    """Passa uma requisição pelo middleware e devolve o slug do campus corrente dentro da resposta."""
    middleware = TenantMiddleware(lambda request: HttpResponse(current_tenant().slug))
    return middleware(RequestFactory().get('/', HTTP_HOST=host, **extra)).content.decode()


class TenantMiddlewareTests(IsolatedCasesMixin, TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(without_tenant())
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.salinas = Tenant.objects.get(slug='salinas')
        cls.januaria = Tenant.objects.create(name='Campus Januária', short_name='Januária', slug='januaria')

    def setUp(self):
        cache.clear()

    def test_tenant_comes_from_the_subdomain(self):
        for host, slug in (
            ('salinas.testserver', 'salinas'),
            ('januaria.testserver:8000', 'januaria'),
            ('SALINAS.TestServer', 'salinas'),
        ):
            with self.subTest(host):
                self.assertEqual(run(host), slug)
        self.assertIsNone(current_tenant())

    def test_hosts_without_an_active_tenant_get_404(self):
        Tenant.objects.create(name='Campus Pirapora', short_name='Pirapora', slug='pirapora', is_active=False)
        for host in (
            'www.testserver', 'admin.testserver', 'lab.salinas.testserver',
            'arinos.testserver', 'pirapora.testserver',
        ):
            with self.subTest(host), self.assertRaises(Http404):
                run(host)
        with self.subTest('domínio base'):
            middleware = TenantMiddleware(lambda request: HttpResponse(f'{request.urlconf} {current_tenant()}'))
            response = middleware(RequestFactory().get('/', HTTP_HOST='testserver:8000'))
            self.assertEqual(response.content.decode(), 'config.urls_apex None')

    def test_requests_reach_the_tenant_or_get_404(self):
        with self.subTest('campus'):
            response = self.client.get('/')
            self.assertEqual((response.status_code, response.wsgi_request.tenant), (200, self.salinas))
        with self.subTest('sem campus'):
            self.assertEqual(self.client.get('/', headers={'host': 'arinos.testserver'}).status_code, 404)
        with self.subTest('fora de ALLOWED_HOSTS'), self.assertLogs('django.security.DisallowedHost', 'ERROR'):
            self.assertEqual(self.client.get('/', headers={'host': 'salinas.example.com'}).status_code, 400)

    @override_settings(ALLOWED_HOSTS=['.testserver', '192.168.0.10'], DEFAULT_TENANT='salinas')
    def test_default_tenant_only_with_debug(self):
        with override_settings(DEBUG=True):
            self.assertEqual(run('192.168.0.10:8000'), 'salinas')
            with self.assertRaises(Http404):
                run('www.testserver')
        with self.assertRaises(Http404):
            run('192.168.0.10:8000')

    def test_cached_tenant_is_forgotten_when_the_tenant_changes(self):
        run('januaria.testserver')
        with self.case('cache'), self.assertNumQueries(0):
            self.assertEqual(run('januaria.testserver'), 'januaria')
        with self.case('desativação'):
            self.januaria.is_active = False
            self.januaria.save()
            with self.assertRaises(Http404):
                run('januaria.testserver')
        with self.case('troca de endereço'):
            tenant = Tenant.objects.get(slug='januaria')
            tenant.slug = 'januaria-centro'
            tenant.save()
            self.assertEqual(run('januaria-centro.testserver'), 'januaria-centro')
            with self.assertRaises(Http404):
                run('januaria.testserver')


class DeploymentSettingsTests(SimpleTestCase):
    def ids(self, **settings):
        with override_settings(**settings):
            return [problem.id for problem in deployment_settings(None)]

    def test_domain_settings(self):
        production = {'TENANT_BASE_DOMAIN': 'exemplo.com.br', 'DEFAULT_TENANT': ''}
        cases = {
            'produção': ({'SESSION_COOKIE_DOMAIN': '.exemplo.com.br'}, []),
            'cookie restrito ao host': ({'SESSION_COOKIE_DOMAIN': None}, []),
            'domínio de desenvolvimento': ({'TENANT_BASE_DOMAIN': 'localhost'}, ['tenancy.E003']),
            'cookie fora do domínio base': ({'SESSION_COOKIE_DOMAIN': '.com.br'}, ['tenancy.E004']),
            'cookie de domínio parecido': ({'SESSION_COOKIE_DOMAIN': '.outro-exemplo.com.br'}, ['tenancy.E004']),
            'campus padrão': ({'DEFAULT_TENANT': 'salinas'}, ['tenancy.W001']),
        }
        for name, (values, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.ids(**{'SESSION_COOKIE_DOMAIN': None, **production, **values}), expected)
