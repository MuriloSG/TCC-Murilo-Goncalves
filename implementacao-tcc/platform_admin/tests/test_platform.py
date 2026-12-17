from io import StringIO

from django.core.management import CommandError, call_command
from django.urls import URLPattern, URLResolver, get_resolver

from accounts import permissions
from accounts.emails import PASSWORD_LINK
from accounts.models import Membership, Role, User
from accounts.tests.roles import management_role, requester_role
from audit import catalog
from outbox.models import OutboxEntry
from platform_admin.tests.base import PlatformTestCase, platform_audit, platform_url
from system_settings.tests.base import configure_smtp
from system_settings.models import SystemSetting
from tenancy.context import tenant_context
from tenancy.middleware import PLATFORM_URLCONF
from tenancy.models import Tenant
from tenancy.provisioning import ADMIN_NAME_MESSAGE, SLUG_TAKEN_MESSAGE, provision_tenant

JANUARIA = {
    'name': 'IFNMG Campus Januária', 'short_name': 'Januária', 'slug': 'januaria',
    'admin_email': 'diretor.januaria@ifnmg.edu.br', 'admin_name': 'Rui Alves',
}


def platform_routes(patterns=None, prefix_public=False):
    """Nome e classe de cada rota do painel; as de `include` são as de conta, públicas."""
    for pattern in patterns if patterns is not None else get_resolver(PLATFORM_URLCONF).url_patterns:
        if isinstance(pattern, URLResolver):
            yield from platform_routes(pattern.url_patterns, prefix_public=True)
        elif isinstance(pattern, URLPattern):
            yield pattern.name, getattr(pattern.callback, 'view_class', None), prefix_public


class PlatformAccessTests(PlatformTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.campus_admin = User.objects.register(email='admin@ifnmg.edu.br', name='Ana Souza', role=management_role())
        cls.campus_admin.set_tenant_admin(True)

    def route_args(self, name):
        return {
            'platform_tenant_admin_revoke': ('salinas', self.campus_admin.pk),
            'platform_account_detail': (self.campus_admin.pk,),
            'platform_account_status': (self.campus_admin.pk,),
        }.get(name, ('salinas',) if name.startswith('platform_tenant_') and name not in ('platform_tenant_list', 'platform_tenant_create') else ())

    def test_every_route_is_reserved_to_the_superadmin_outside_the_campi(self):
        configure_smtp()
        routes = [(name, view) for name, view, public in platform_routes() if not public]
        for name, view in routes:
            url = platform_url(name, *self.route_args(name))
            with self.case(name):
                self.assertEqual(getattr(view, 'permission_required', None), permissions.PLATFORM_ADMIN)
                self.client.logout()
                self.assertRedirects(self.client.get(url), f'/contas/login/?next={url}', fetch_redirect_response=False)
                self.login(self.campus_admin)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.login(self.superadmin)
                self.assertEqual(self.client.get(url).status_code, 200)
        with self.case('o painel não existe nos campi, nem para o superadmin com vínculo'):
            self.superadmin.set_tenant_admin(True)
            self.client.defaults['HTTP_HOST'] = 'salinas.testserver'
            self.login(self.superadmin)
            for path in ('/campi/', '/contas/', '/configuracoes/email/', '/confirmar-senha/'):
                self.assertEqual(self.client.get(path).status_code, 404)
            self.assertFalse(self.superadmin.has_perm(permissions.PLATFORM_ADMIN))
            self.assertNotContains(self.client.get('/admin/'), 'E-mail')

    def test_writing_asks_for_the_password_again_after_fifteen_minutes(self):
        self.login(self.superadmin, recent=False)
        create = platform_url('platform_tenant_create')
        reauth = platform_url('platform_reauthenticate')
        with self.case('leitura não pede, escrita pede'):
            self.assertEqual(self.client.get(platform_url('platform_tenant_list')).status_code, 200)
            self.assertRedirects(self.client.get(create), f'{reauth}?next=%2Fcampi%2Fnovo%2F', fetch_redirect_response=False)
            self.assertFalse(Tenant.objects.filter(slug='januaria').exists())
        with self.case('pelo modal, a página inteira vai à confirmação e volta à tela de origem'):
            response = self.client.get(create, headers={'HX-Request': 'true', 'HX-Current-URL': 'http://admin.testserver/campi/'})
            self.assertEqual(response['HX-Redirect'], f'{reauth}?next=%2Fcampi%2F')
        with self.case('senha errada'):
            response = self.client.post(reauth, {'password': 'errada', 'next': create})
            self.assertFormError(response.context['form'], 'password', 'Senha incorreta.')
            self.assertTrue(platform_audit(action=catalog.LOGIN_REFUSED, tenant=None, origin=catalog.PLATFORM))
        with self.case('senha certa volta à tela, mas nunca a outro site'):
            self.assertRedirects(self.client.post(reauth, {'password': 'Senha-forte-123', 'next': create}), create, fetch_redirect_response=False)
            self.assertContains(self.client.get(create, headers={'HX-Request': 'true'}), '<dialog class="modal')
            response = self.client.post(reauth, {'password': 'Senha-forte-123', 'next': 'https://outro.site/'})
            self.assertRedirects(response, platform_url('home'), fetch_redirect_response=False)


class ProvisioningTests(PlatformTestCase):
    def test_registers_a_campus_ready_for_the_first_access(self):
        response = self.client.post(platform_url('platform_tenant_create'), JANUARIA)
        tenant = Tenant.objects.get(slug='januaria')
        self.assertRedirects(response, platform_url('platform_tenant_detail', 'januaria'), fetch_redirect_response=False)
        admin = User.objects.get(email=JANUARIA['admin_email'])
        with self.case('perfis, configurações e administrador no campus novo'):
            salinas_grants = set(Role.objects.get(code='ADMINISTRADOR').permissions.values_list('code', flat=True))
            with tenant_context(tenant):
                roles = {role.code: set(role.permissions.values_list('code', flat=True)) for role in Role.objects.all()}
                self.assertEqual(roles, {'ADMINISTRADOR': salinas_grants, 'DOCENTE': {permissions.BOOKING_VIEW, permissions.BOOKING_REQUEST}})
                self.assertTrue(SystemSetting.objects.general_setting().exists())
                self.assertTrue(admin.is_tenant_admin)
            self.assertIsNone(admin.membership())
        with self.case('e-mail de senha com o link do campus novo, e auditoria da plataforma'):
            self.assertTrue(OutboxEntry.objects.filter(kind=PASSWORD_LINK, reference=str(admin.pk), tenant=tenant).exists())
            [entry] = platform_audit(action=catalog.CREATE, resource=catalog.TENANT)
            self.assertEqual((entry.tenant, entry.origin, entry.user), (tenant, catalog.PLATFORM, self.superadmin))
            self.assertContains(self.client.get(platform_url('platform_tenant_detail', 'januaria')), 'diretor.januaria@ifnmg.edu.br')
        with self.case('o administrador entra no endereço novo'):
            self.client.force_login(admin)
            self.assertEqual(self.client.get('/admin/campus/', headers={'host': 'januaria.testserver'}).status_code, 200)
        with self.case('repetir não cria outro campus'):
            self.login(self.superadmin)
            self.client.post(platform_url('platform_tenant_create'), JANUARIA)
            self.assertEqual(Tenant.objects.filter(slug='januaria').count(), 1)
            with tenant_context(tenant):
                self.assertEqual(Role.objects.count(), 2)

    def test_refusals_appear_on_the_field(self):
        teacher = User.objects.register(email='prof@ifnmg.edu.br', name='Caio Melo', role=requester_role())
        cases = (
            ('endereço reservado', JANUARIA | {'slug': 'admin'}, 'slug', None),
            ('administrador sem conta e sem nome', JANUARIA | {'admin_name': ''}, 'admin_name', ADMIN_NAME_MESSAGE),
            ('e-mail fora do domínio institucional', JANUARIA | {'admin_email': 'rui@gmail.com'}, 'admin_email', None),
        )
        for label, data, field, message in cases:
            with self.case(label):
                form = self.client.post(platform_url('platform_tenant_create'), data).context['form']
                self.assertIn(field, form.errors)
                if message:
                    self.assertEqual(form.errors[field], [message])
                self.assertFalse(Tenant.objects.filter(slug=data['slug']).exists())
        with self.case('endereço de outro campus'):
            form = self.client.post(platform_url('platform_tenant_create'), JANUARIA | {'slug': 'salinas'}).context['form']
            self.assertEqual(form.errors['slug'], [SLUG_TAKEN_MESSAGE])
        with self.case('conta que já existe é associada, sem e-mail de senha'):
            tenant, admin = provision_tenant(**JANUARIA | {'admin_email': teacher.email, 'admin_name': ''})
            self.assertEqual(admin, teacher)
            with tenant_context(tenant):
                self.assertTrue(teacher.is_tenant_admin)
            self.assertFalse(OutboxEntry.objects.filter(kind=PASSWORD_LINK, tenant=tenant).exists())

    def test_command_uses_the_same_service(self):
        out = StringIO()
        call_command(
            'create_tenant', '--name', JANUARIA['name'], '--short-name', 'Januária', '--slug', 'januaria',
            '--admin-email', JANUARIA['admin_email'], '--admin-name', 'Rui Alves', stdout=out,
        )
        self.assertIn('IFNMG Campus Januária cadastrado em', out.getvalue())
        with self.assertRaisesMessage(CommandError, SLUG_TAKEN_MESSAGE):
            call_command(
                'create_tenant', '--name', 'Outro', '--short-name', 'Outro', '--slug', 'januaria',
                '--admin-email', JANUARIA['admin_email'], stdout=StringIO(),
            )


class TenantManagementTests(PlatformTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tenant, cls.admin = provision_tenant(**JANUARIA)
        with tenant_context(cls.tenant):
            cls.teacher = User.objects.register(email='prof.januaria@ifnmg.edu.br', name='Caio Melo', role=Role.objects.get(code='DOCENTE'))

    def test_edits_deactivates_and_appoints_administrators(self):
        with self.case('editar'):
            self.client.post(platform_url('platform_tenant_edit', 'januaria'), {'name': 'IFNMG Campus Januária', 'short_name': 'JAN', 'sender_name': 'IFAgenda Januária'})
            self.tenant.refresh_from_db()
            self.assertEqual((self.tenant.short_name, self.tenant.sender_name), ('JAN', 'IFAgenda Januária'))
        with self.case('desativar e reativar'):
            self.client.post(platform_url('platform_tenant_status', 'januaria'))
            self.assertEqual(self.client.get('/', headers={'host': 'januaria.testserver'}).status_code, 404)
            self.client.post(platform_url('platform_tenant_status', 'januaria'))
            self.tenant.refresh_from_db()
            self.assertTrue(self.tenant.is_active)
            self.assertIsNone(self.tenant.deactivated_at)
        with self.case('nomear e retirar administrador'):
            self.client.post(platform_url('platform_tenant_admin_add', 'januaria'), {'email': self.teacher.email})
            with tenant_context(self.tenant):
                self.assertTrue(self.teacher.is_tenant_admin)
            self.client.post(platform_url('platform_tenant_admin_revoke', 'januaria', self.teacher.pk))
            with tenant_context(self.tenant):
                self.assertFalse(User.objects.get(pk=self.teacher.pk).is_tenant_admin)
            self.assertEqual(self.client.get(platform_url('platform_tenant_admin_revoke', 'januaria', self.teacher.pk)).status_code, 404)

    def test_account_deactivation_reaches_every_campus(self):
        url = platform_url('platform_account_status', self.teacher.pk)
        with self.case('busca e vínculos'):
            self.assertContains(self.client.get(platform_url('platform_account_list'), {'busca': 'caio'}), self.teacher.email)
            self.assertContains(self.client.get(platform_url('platform_account_detail', self.teacher.pk)), 'IFNMG Campus Januária')
        with self.case('desativa em todos os campi e encerra as sessões'):
            epoch = self.teacher.session_epoch
            self.client.post(url)
            self.teacher.refresh_from_db()
            self.assertFalse(self.teacher.is_active)
            self.assertEqual(self.teacher.session_epoch, epoch + 1)
            self.client.post(url)
            self.teacher.refresh_from_db()
            self.assertTrue(self.teacher.is_active)
        with self.case('recusada ao único administrador de um campus e à própria conta'):
            for account in (self.admin, self.superadmin):
                self.client.post(platform_url('platform_account_status', account.pk))
                account.refresh_from_db()
                self.assertTrue(account.is_active)

    def test_audit_filters_by_campus(self):
        url = platform_url('platform_audit')
        expected = len(platform_audit(tenant=None))
        self.assertEqual(self.client.get(url, {'campus': 'plataforma'}).context['page_obj'].paginator.count, expected)
        entries = self.client.get(url, {'campus': 'januaria'}).context['page_obj'].object_list
        self.assertTrue(entries)
        self.assertEqual({entry.tenant_id for entry in entries}, {self.tenant.pk})
        self.assertEqual(Membership.objects.filter(user=self.teacher).count(), 0)
