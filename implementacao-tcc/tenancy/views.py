"""Troca do campus ativo da conta."""

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import TemplateView

from audit import catalog
from audit.models import AuditLog
from tenancy.hosts import tenant_url
from tenancy.models import Tenant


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
