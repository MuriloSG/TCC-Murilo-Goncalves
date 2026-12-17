"""Troca do campus ativo da conta, página do domínio base e administração do campus."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import FormView, TemplateView

from accounts import permissions
from accounts.utils import add_operation_error
from audit import catalog
from audit.models import AuditLog
from tenancy.forms import TenantIdentityForm
from tenancy.hosts import tenant_url
from tenancy.models import Tenant
from ui.navigation import admin_entries_for

CAMPUS_URLCONF = 'config.urls'


class ApexHomeView(TemplateView):
    """Página do domínio base: os campi da plataforma ao visitante e os campi da conta a quem entrou.

    Com um campus só, a conta vai direto para ele. O campus nunca é escolhido aqui: os links levam ao
    endereço de cada campus, em que o vínculo é conferido de novo e a troca, quando houver, é confirmada.
    """

    template_name = 'tenancy/apex_home.html'

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.tenants = request.user.member_tenants()
            if len(self.tenants) == 1:
                return HttpResponseRedirect(self.campus_url(self.tenants[0]))
        else:
            self.tenants = list(Tenant.objects.filter(is_active=True).order_by('name'))
        return super().get(request, *args, **kwargs)

    def campus_url(self, tenant):
        """Início do campus para a conta; o calendário público para o visitante."""
        name = 'home' if self.request.user.is_authenticated else 'public_calendar'
        return tenant_url(self.request, tenant, reverse(name, urlconf=CAMPUS_URLCONF))

    def get_context_data(self, **kwargs):
        active_id = getattr(self.request.user, 'active_tenant_id', None)
        choices = [
            {'tenant': tenant, 'url': self.campus_url(tenant), 'active': tenant.pk == active_id}
            for tenant in self.tenants
        ]
        return super().get_context_data(choices=choices, **kwargs)


class TenantSwitchView(TemplateView):
    """Confirma no GET e troca no POST o campus ativo da conta para o campus do endereço."""

    template_name = 'tenancy/tenant_switch.html'

    def next_url(self):
        """Página pedida antes da confirmação, só se for deste endereço; senão, o início."""
        url = self.request.POST.get('next') or self.request.GET.get('next')
        if url and url_has_allowed_host_and_scheme(url, {self.request.get_host()}, self.request.is_secure()):
            return url
        return reverse('home')

    def get(self, request, *args, **kwargs):
        if request.user.active_tenant_id == request.tenant.pk:
            return HttpResponseRedirect(self.next_url())
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        active = Tenant.objects.get(pk=self.request.user.active_tenant_id)
        return super().get_context_data(
            active=active, back_url=tenant_url(self.request, active), next=self.next_url(), **kwargs,
        )

    def post(self, request, *args, **kwargs):
        user = request.user
        previous = Tenant.objects.filter(pk=user.active_tenant_id).first()
        if user.activate_tenant(request.tenant):
            AuditLog.objects.record(
                catalog.SWITCH_TENANT,
                catalog.AUTHENTICATION,
                resource_id=user.pk,
                old_values={'campus': previous.name if previous else None},
                new_values={'campus': request.tenant.name},
            )
            messages.success(request, f'Campus ativo: {request.tenant.name}.')
        return HttpResponseRedirect(self.next_url())


class CampusAdminView(TemplateView):
    """Índice "Administração do campus": atalhos para as telas de gestão liberadas, sem regra própria."""

    template_name = 'tenancy/campus_admin.html'

    def get_context_data(self, **kwargs):
        entries = admin_entries_for(self.request.user)
        if not entries:
            raise PermissionDenied
        return super().get_context_data(entries=entries, **kwargs)


class TenantIdentityView(FormView):
    """Nome, sigla, remetente e logotipo do campus do endereço; nunca de outro campus."""

    permission_required = permissions.SETTINGS_EDIT
    audit_resource = catalog.TENANT
    form_class = TenantIdentityForm
    template_name = 'tenancy/tenant_identity.html'
    success_url = reverse_lazy('tenant_identity')

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'instance': Tenant.objects.get(pk=self.request.tenant.pk)}

    def form_valid(self, form):
        """Grava sobre o campus lido de novo, porque o formulário já pôs os valores novos na instância dele."""
        data = form.cleaned_data
        tenant = Tenant.objects.get(pk=self.request.tenant.pk)
        try:
            tenant.update_identity(
                name=data['name'], short_name=data['short_name'], sender_name=data['sender_name'],
                logo=data.get('logo'), remove_logo=data.get('remove_logo', False),
            )
        except ValidationError as error:
            add_operation_error(form, error)
            return self.form_invalid(form)
        messages.success(self.request, 'Informações do campus salvas.')
        return super().form_valid(form)


class TenantLogoView(View):
    """Logotipo do campus do endereço, em PNG; a versão no endereço deixa o navegador guardá-lo por um ano."""

    def get(self, request, version):
        logo = Tenant.objects.filter(pk=request.tenant.pk, logo_version=version).values_list('logo', flat=True).first()
        if not logo:
            raise Http404('Logotipo inexistente.')
        response = HttpResponse(bytes(logo), content_type='image/png')
        response['Cache-Control'] = 'public, max-age=31536000, immutable'
        response['Content-Security-Policy'] = "default-src 'none'"
        return response
