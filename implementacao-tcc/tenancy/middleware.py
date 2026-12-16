"""Identificação do campus pelo subdomínio da requisição."""

from django.http import Http404

from tenancy.context import tenant_context
from tenancy.hosts import resolve_tenant


class TenantMiddleware:
    """Define o campus da requisição pelo host e executa a resposta dentro dele.

    O campus vem sempre do host, nunca da sessão nem de parâmetro. Host sem campus responde 404 antes da
    sessão e da autenticação, com a mesma resposta para campus inexistente e desativado. O domínio base e o
    painel da plataforma ganham as próprias rotas nas fases da página institucional e da administração
    global. O `get_host()` já recusou os hosts fora de `ALLOWED_HOSTS`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tenant = resolve_tenant(request.get_host())
        if tenant is None:
            raise Http404('Endereço sem campus.')
        request.tenant = tenant
        with tenant_context(tenant):
            return self.get_response(request)
