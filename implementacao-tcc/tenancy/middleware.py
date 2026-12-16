"""Campus da requisição, pelo subdomínio, e campus ativo da conta logada."""

from urllib.parse import urlencode

from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.urls import reverse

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


class ActiveTenantMiddleware:
    """Mantém a conta logada em um campus por vez, o campus ativo gravado nela.

    Na primeira requisição sem campus ativo, o campus do host passa a ser o ativo. Em outro campus, a
    requisição não chega à view: vai para a confirmação da troca, e só o POST dela muda o campus ativo. Assim,
    a aba ou o aparelho que ficou no campus anterior pede a troca na próxima ação, em vez de operar os dois.
    As rotas de `EXEMPT_ROUTES` passam sem a troca: a própria confirmação, a saída e o calendário público.
    """

    EXEMPT_ROUTES = frozenset({
        'tenant_switch', 'account_logout', 'public_calendar', 'public_original_timetable', 'public_calendar_ics',
    })

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = request.user
        if not user.is_authenticated:
            return None
        if user.active_tenant_id is None:
            user.activate_tenant(request.tenant)
            return None
        if user.active_tenant_id == request.tenant.pk or request.resolver_match.url_name in self.EXEMPT_ROUTES:
            return None
        return self.switch_response(request)

    def switch_response(self, request):
        """Manda à confirmação da troca, voltando depois à página pedida; pelo htmx, troca a página inteira."""
        if request.htmx:
            origin = request.htmx.current_url_abs_path
        else:
            origin = request.get_full_path() if request.method == 'GET' else None
        url = reverse('tenant_switch')
        if origin:
            url = f'{url}?{urlencode({"next": origin})}'
        if request.htmx:
            response = HttpResponse()
            response['HX-Redirect'] = url
            return response
        return HttpResponseRedirect(url)
