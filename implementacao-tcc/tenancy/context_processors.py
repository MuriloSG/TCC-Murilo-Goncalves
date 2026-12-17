"""Campus da requisição e campi da conta nos templates."""

from django.urls import reverse
from django.utils.functional import SimpleLazyObject

from tenancy.hosts import tenant_url


def campus(request):
    """`campus` é o campus do host, ou `None` fora de campus; `campus_logo_url`, o logotipo próprio dele, se
    houver; `campus_choices`, os outros campi da conta.

    Cada escolha leva à confirmação da troca no endereço do outro campus, calculada só quando o template a lê.
    """
    tenant = getattr(request, 'tenant', None)

    def choices():
        user = getattr(request, 'user', None)
        if tenant is None or user is None or not user.is_authenticated:
            return []
        switch = reverse('tenant_switch')
        return [
            {'tenant': other, 'url': tenant_url(request, other, switch)}
            for other in user.member_tenants() if other.pk != tenant.pk
        ]

    logo_url = None
    if tenant is not None and tenant.logo_version:
        logo_url = reverse('tenant_logo', args=[tenant.logo_version])
    return {'campus': tenant, 'campus_logo_url': logo_url, 'campus_choices': SimpleLazyObject(choices)}
