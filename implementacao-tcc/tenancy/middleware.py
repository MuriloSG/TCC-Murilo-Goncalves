"""Campus da requisição, pelo subdomínio, e campus ativo da conta logada."""

from urllib.parse import urlencode

from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import reverse

from tenancy.context import tenant_context, without_tenant
from tenancy.hosts import is_apex, is_platform_host, resolve_tenant

APEX_URLCONF = 'config.urls_apex'
PLATFORM_URLCONF = 'platform_admin.urls'


class TenantMiddleware:
    """Define o campus da requisição pelo host e executa a resposta dentro dele.

    O campus vem sempre do host, nunca da sessão nem de parâmetro. Host sem campus responde 404 antes da
    sessão e da autenticação, com a mesma resposta para campus inexistente e desativado. O domínio base, sem
    campus, responde pelas rotas de `APEX_URLCONF`: a página institucional e o login central. O host do
    painel da plataforma responde pelas rotas de `PLATFORM_URLCONF`, também sem campus. O `get_host()` já
    recusou os hosts fora de `ALLOWED_HOSTS`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host()
        tenant = resolve_tenant(host)
        if tenant is None:
            urlconf = APEX_URLCONF if is_apex(host) else PLATFORM_URLCONF if is_platform_host(host) else None
            if urlconf is None:
                raise Http404('Endereço sem campus.')
            request.tenant = None
            request.urlconf = urlconf
            with without_tenant():
                return self.get_response(request)
        request.tenant = tenant
        with tenant_context(tenant):
            return self.get_response(request)


class ActiveTenantMiddleware:
    """Libera o campus só à conta com vínculo ativo com ele, e a mantém em um campus por vez.

    Sem vínculo ativo com o campus do host, a resposta é a página "sem acesso", com status 403. Com vínculo,
    na primeira requisição sem campus ativo, o campus do host passa a ser o ativo. Em outro campus, a
    requisição não chega à view: vai para a confirmação da troca, e só o POST dela muda o campus ativo. Assim,
    a aba ou o aparelho que ficou no campus anterior pede a troca na próxima ação, em vez de operar os dois.
    As rotas de `OPEN_ROUTES` passam sem as duas conferências: a saída, o calendário público e o logotipo. A confirmação
    da troca exige o vínculo, mas não a troca.
    """

    OPEN_ROUTES = frozenset({
        'account_logout', 'public_calendar', 'public_original_timetable', 'public_calendar_ics', 'tenant_logo',
    })

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = request.user
        route = request.resolver_match.url_name
        if request.tenant is None or not user.is_authenticated or route in self.OPEN_ROUTES:
            return None
        if user.active_membership() is None:
            return self.no_access_response(request)
        if user.active_tenant_id is None:
            user.activate_tenant(request.tenant)
            return None
        if user.active_tenant_id == request.tenant.pk or route == 'tenant_switch':
            return None
        return self.switch_response(request)

    def no_access_response(self, request):
        """Página "sem acesso" com status 403; pelo htmx, recarrega a página para mostrá-la inteira."""
        if request.htmx:
            response = HttpResponse(status=403)
            response['HX-Refresh'] = 'true'
            return response
        return TemplateResponse(request, 'tenancy/no_access.html', status=403)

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
