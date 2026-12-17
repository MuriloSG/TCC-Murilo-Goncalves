"""Telas do painel da plataforma: campi, administradores, contas, auditoria e servidor de e-mail.

Todas exigem `PLATAFORMA.ADMINISTRAR`, que só o superadmin ativo tem e só fora de campus. As leituras de
vários campi abrem `platform_scope` com o motivo; as ações dentro de um campus abrem o `tenant_context` dele.
As ações de escrita exigem login recente, confirmado pela senha.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import FormView, TemplateView
from django_htmx.http import HttpResponseClientRedirect

from accounts import permissions
from accounts.models import Membership, User
from accounts.reauthentication import mark_authenticated, recently_authenticated
from accounts.views import OperationFormView
from audit import catalog
from audit.models import AuditLog
from bookings.models import BookingRequest
from platform_admin.forms import (
    PLATFORM_EVENTS,
    AccountSearchForm,
    PlatformAuditFilterForm,
    ReauthenticateForm,
    TenantAdminForm,
    TenantCreateForm,
    TenantEditForm,
)
from system_settings import views as smtp_views
from tenancy.context import platform_scope, tenant_context
from tenancy.hosts import site_url
from tenancy.models import Tenant
from tenancy.provisioning import appoint_admin, provision_tenant
from ui.pagination import ROWS_PAGE_SIZE, paginate
from ui.views import ModalView


class PlatformView:
    """Base das telas do painel: a permissão da plataforma e a auditoria do acesso."""

    permission_required = permissions.PLATFORM_ADMIN
    audit_resource = catalog.TENANT


class RecentLoginRequired:
    """Manda à confirmação da senha quando o login não é recente, voltando depois à tela de origem.

    Pelo htmx, que abre o modal, a página inteira vai à confirmação e volta à tela em que o modal foi aberto.
    """

    def dispatch(self, request, *args, **kwargs):
        if recently_authenticated(request):
            return super().dispatch(request, *args, **kwargs)
        if request.htmx:
            origin = request.htmx.current_url_abs_path or ''
        else:
            origin = request.get_full_path() if request.method == 'GET' else request.META.get('HTTP_REFERER', '')
        url = reverse('platform_reauthenticate')
        if origin:
            url = f'{url}?{urlencode({"next": origin})}'
        return HttpResponseClientRedirect(url) if request.htmx else HttpResponseRedirect(url)


class PlatformFormView(PlatformView, RecentLoginRequired, OperationFormView):
    """Formulário do painel em modal; a página completa fica para quem abre o endereço direto."""

    template_name = 'platform_admin/form_page.html'
    modal_template_name = 'platform_admin/form_modal.html'
    note = ''

    def get_context_data(self, **kwargs):
        return super().get_context_data(note=self.note, **kwargs)


class PlatformConfirmView(PlatformView, RecentLoginRequired, ModalView, TemplateView):
    """Confirma no GET, em modal, e executa só no POST, com as recusas como mensagens de erro."""

    template_name = 'platform_admin/confirm_page.html'
    modal_template_name = 'platform_admin/confirm_modal.html'
    danger = False

    def confirmation(self):
        """Pergunta, consequência e rótulo do botão."""
        raise NotImplementedError

    def get_context_data(self, **kwargs):
        question, consequence, submit_label = self.confirmation()
        return super().get_context_data(
            question=question, consequence=consequence, submit_label=submit_label, danger=self.danger, **kwargs,
        )

    def post(self, request, *args, **kwargs):
        try:
            self.perform()
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
        return self.redirect_to(self.get_success_url())


class TenantMixin:
    """Campus da rota, pelo endereço, entre todos os campi, ativos ou não."""

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.tenant = get_object_or_404(Tenant, slug=kwargs['slug'])

    def get_context_data(self, **kwargs):
        return super().get_context_data(tenant=self.tenant, **kwargs)


def active_memberships_by_tenant():
    with platform_scope('Painel da plataforma: vínculos ativos por campus'):
        rows = Membership.all_tenants.filter(is_active=True, user__is_active=True).values('tenant_id').annotate(total=Count('pk'))
        return {row['tenant_id']: row['total'] for row in rows}


class HomeView(PlatformView, TemplateView):
    """Indicadores da plataforma: só contagens, sem dados dos campi."""

    template_name = 'platform_admin/home.html'

    def get_context_data(self, **kwargs):
        month = timezone.localdate().replace(day=1)
        memberships = active_memberships_by_tenant()
        with platform_scope('Painel da plataforma: solicitações do mês por campus'):
            requests = dict(
                BookingRequest.all_tenants.filter(created_at__date__gte=month)
                .values('tenant_id').annotate(total=Count('pk')).values_list('tenant_id', 'total')
            )
        tenants = list(Tenant.objects.order_by('name'))
        for tenant in tenants:
            tenant.membership_count = memberships.get(tenant.pk, 0)
            tenant.request_count = requests.get(tenant.pk, 0)
        return super().get_context_data(
            tenants=tenants,
            active_tenant_count=sum(tenant.is_active for tenant in tenants),
            account_count=User.objects.filter(is_active=True).count(),
            membership_count=sum(memberships.values()),
            request_count=sum(requests.values()),
            **kwargs,
        )


class TenantListView(PlatformView, TemplateView):
    template_name = 'platform_admin/tenant_list.html'

    def get_context_data(self, **kwargs):
        memberships = active_memberships_by_tenant()
        tenants = list(Tenant.objects.order_by('name'))
        for tenant in tenants:
            tenant.membership_count = memberships.get(tenant.pk, 0)
            tenant.url = site_url(tenant)
        return super().get_context_data(tenants=tenants, **kwargs)


class TenantCreateView(PlatformFormView):
    """Cadastra o campus com os perfis iniciais e o administrador inicial, numa transação só."""

    form_class = TenantCreateForm
    title = 'Cadastrar campus'
    submit_label = 'Cadastrar campus'
    note = 'O campus nasce com os perfis Administrador e Docente. Sem conta, o administrador recebe o e-mail para definir a senha.'
    close_url = reverse_lazy('platform_tenant_list')

    def perform(self, data):
        self.tenant, admin = provision_tenant(**data)
        messages.success(self.request, f'{self.tenant.name} cadastrado em {site_url(self.tenant)}, com {admin.email} como administrador.')

    def get_success_url(self):
        return reverse('platform_tenant_detail', args=[self.tenant.slug])


class TenantDetailView(PlatformView, TenantMixin, TemplateView):
    template_name = 'platform_admin/tenant_detail.html'

    def get_context_data(self, **kwargs):
        with platform_scope('Painel da plataforma: administradores do campus'):
            admins = list(
                Membership.all_tenants.filter(tenant=self.tenant, is_tenant_admin=True)
                .select_related('user').order_by('user__name')
            )
        return super().get_context_data(
            admins=admins, url=site_url(self.tenant),
            membership_count=active_memberships_by_tenant().get(self.tenant.pk, 0), **kwargs,
        )


class TenantFormView(TenantMixin, PlatformFormView):
    def get_success_url(self):
        return reverse('platform_tenant_detail', args=[self.tenant.slug])

    def get_close_url(self):
        return self.get_success_url()


class TenantEditView(TenantFormView):
    form_class = TenantEditForm
    title = 'Editar campus'
    submit_label = 'Salvar informações'

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'instance': Tenant.objects.get(pk=self.tenant.pk)}

    def perform(self, data):
        self.tenant.update_identity(**data)
        messages.success(self.request, 'Informações do campus salvas.')


class TenantAdminAddView(TenantFormView):
    """Torna a conta do e-mail administradora do campus, cadastrando-a ou associando-a se faltar o vínculo."""

    form_class = TenantAdminForm
    title = 'Nomear administrador do campus'
    submit_label = 'Nomear administrador'

    @property
    def note(self):
        return (
            f'A conta passa a ter todas as permissões no {self.tenant.name}. Sem vínculo com o campus, ela é '
            'associada com o perfil Administrador; sem conta, é cadastrada e recebe o e-mail para definir a senha.'
        )

    def perform(self, data):
        with tenant_context(self.tenant):
            admin = appoint_admin(data['email'], data['name'])
        messages.success(self.request, f'{admin.email} é administrador do {self.tenant.name}.')


class TenantConfirmView(TenantMixin, PlatformConfirmView):
    def get_success_url(self):
        return reverse('platform_tenant_detail', args=[self.tenant.slug])

    def get_close_url(self):
        return self.get_success_url()


class TenantStatusView(TenantConfirmView):
    """Desativa ou reativa o campus, conforme a situação atual."""

    @property
    def danger(self):
        return self.tenant.is_active

    def confirmation(self):
        if self.tenant.is_active:
            return (
                f'Desativar o {self.tenant.name}?',
                'O endereço do campus deixa de responder e os e-mails dele esperam a reativação. Nenhum dado é '
                'excluído, e o campus pode ser reativado depois.',
                'Desativar campus',
            )
        return (f'Reativar o {self.tenant.name}?', 'O endereço do campus volta a responder, e os e-mails que esperavam são enviados.', 'Reativar campus')

    def perform(self):
        self.tenant.set_active(not self.tenant.is_active)
        messages.success(self.request, f'{self.tenant.name} {"reativado" if self.tenant.is_active else "desativado"}.')


class TenantAdminRevokeView(TenantConfirmView):
    """Retira a administração do campus de uma conta, com a continuidade administrativa do campus."""

    danger = True

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        with platform_scope('Painel da plataforma: administrador do campus'):
            membership = get_object_or_404(
                Membership.all_tenants.select_related('user'), tenant=self.tenant, user_id=kwargs['pk'], is_tenant_admin=True,
            )
        self.target = membership.user

    def confirmation(self):
        return (
            f'Retirar a administração do {self.tenant.name} de {self.target.name}?',
            f'A conta {self.target.email} continua no campus, só com as permissões do perfil dela. O campus precisa '
            'continuar com alguém que gerencie os usuários.',
            'Retirar administração',
        )

    def perform(self):
        with tenant_context(self.tenant):
            self.target.set_tenant_admin(False)
        messages.success(self.request, f'{self.target.email} deixou de administrar o {self.tenant.name}.')


class AccountListView(PlatformView, TemplateView):
    """Contas de todos os campi; é a única tela que as lista sem recorte por campus."""

    template_name = 'platform_admin/account_list.html'
    audit_resource = catalog.USER

    def get_context_data(self, **kwargs):
        filters = AccountSearchForm(self.request.GET)
        term = filters.term()
        accounts = User.objects.order_by('name', 'pk')
        if term:
            accounts = accounts.filter(Q(name__icontains=term) | Q(email__icontains=term))
        return super().get_context_data(
            filters=filters, filtered=bool(term), page_obj=paginate(self.request, accounts, ROWS_PAGE_SIZE), **kwargs,
        )


class AccountMixin:
    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.account = get_object_or_404(User, pk=kwargs['pk'])

    def get_context_data(self, **kwargs):
        return super().get_context_data(account=self.account, **kwargs)


class AccountDetailView(PlatformView, AccountMixin, TemplateView):
    template_name = 'platform_admin/account_detail.html'
    audit_resource = catalog.USER

    def get_context_data(self, **kwargs):
        with platform_scope('Painel da plataforma: vínculos da conta'):
            memberships = list(
                Membership.all_tenants.filter(user=self.account).select_related('tenant', 'role').order_by('tenant__name')
            )
        return super().get_context_data(memberships=memberships, **kwargs)


class AccountStatusView(AccountMixin, PlatformConfirmView):
    """Desativa ou reativa a conta em todos os campi, conforme a situação atual."""

    audit_resource = catalog.USER

    @property
    def danger(self):
        return self.account.is_active

    def get_success_url(self):
        return reverse('platform_account_detail', args=[self.account.pk])

    def get_close_url(self):
        return self.get_success_url()

    def confirmation(self):
        if self.account.is_active:
            return (
                f'Desativar a conta {self.account.email} em todos os campi?',
                'A conta deixa de entrar em todos os campi, e as sessões abertas são encerradas. Os vínculos e os '
                'registros continuam, e a conta pode ser reativada depois.',
                'Desativar conta',
            )
        return (f'Reativar a conta {self.account.email}?', 'A conta volta a entrar nos campi em que tem vínculo ativo.', 'Reativar conta')

    def perform(self):
        active = not self.account.is_active
        self.account.set_account_active(active, executor=self.request.user)
        messages.success(self.request, f'Conta {self.account.email} {"reativada" if active else "desativada"} em todos os campi.')


class AuditView(PlatformView, TemplateView):
    """Registros de auditoria de todos os campi e da plataforma, com filtro pelo campus."""

    template_name = 'platform_admin/audit.html'
    audit_resource = catalog.AUDIT

    def get_context_data(self, **kwargs):
        filters = PlatformAuditFilterForm(self.request.GET)
        campus = filters.selected_campus()
        with platform_scope('Painel da plataforma: auditoria'):
            entries = AuditLog.objects.select_related('user', 'tenant')
            if campus == PLATFORM_EVENTS:
                entries = entries.filter(tenant__isnull=True)
            elif campus:
                entries = entries.filter(tenant__slug=campus)
            page_obj = paginate(self.request, entries, ROWS_PAGE_SIZE)
            page_obj.object_list = list(page_obj.object_list)
        return super().get_context_data(filters=filters, filtered=bool(campus), page_obj=page_obj, **kwargs)


class ReauthenticateView(FormView):
    """Confirma a senha da conta logada antes de uma ação de escrita do painel."""

    permission_required = permissions.PLATFORM_ADMIN
    template_name = 'platform_admin/reauthenticate.html'
    form_class = ReauthenticateForm

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'user': self.request.user}

    def next_url(self):
        target = self.request.POST.get('next') or self.request.GET.get('next') or ''
        if url_has_allowed_host_and_scheme(target, allowed_hosts={self.request.get_host()}, require_https=self.request.is_secure()):
            return target
        return reverse('home')

    def get_context_data(self, **kwargs):
        return super().get_context_data(next=self.next_url(), **kwargs)

    def form_valid(self, form):
        mark_authenticated(self.request)
        return HttpResponseRedirect(self.next_url())

    def form_invalid(self, form):
        AuditLog.objects.record(catalog.LOGIN_REFUSED, catalog.AUTHENTICATION, metadata={'email': self.request.user.email, 'reautenticacao': True})
        return super().form_invalid(form)


class SmtpDetailView(PlatformView, smtp_views.SmtpDetailView):
    audit_resource = catalog.SETTINGS


class SmtpUpdateView(PlatformView, RecentLoginRequired, smtp_views.SmtpUpdateView):
    audit_resource = catalog.SETTINGS


class SmtpClearView(PlatformView, RecentLoginRequired, smtp_views.SmtpClearView):
    audit_resource = catalog.SETTINGS
