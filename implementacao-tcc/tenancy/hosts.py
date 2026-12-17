"""Campus de cada host, com cache curto da busca pelo slug."""

from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import transaction

CACHE_TIMEOUT = 60
CACHED_FIELDS = ('id', 'name', 'short_name', 'slug', 'is_active', 'sender_name', 'logo_version')


def cache_key(slug):
    return f'tenancy:slug:{slug}'


def split_host(host):
    """Host sem porta e em minúsculas; aceita IPv6 entre colchetes."""
    host = host.lower()
    if host.startswith('['):
        return host[:host.index(']') + 1]
    return host.rsplit(':', 1)[0]


def host_slug(host):
    """Slug do campus pedido pelo host, ou `None` quando o host não é de campus.

    Fica fora de campus o domínio base, o `www.`, o subdomínio do painel da plataforma e o subdomínio
    aninhado. Host fora do domínio base, como o IP da rede local, só cai no campus padrão com `DEBUG`.
    """
    base = settings.TENANT_BASE_DOMAIN
    host = split_host(host)
    if host.endswith(f'.{base}'):
        label = host.removesuffix(f'.{base}')
        if '.' in label or label in ('www', settings.PLATFORM_ADMIN_SUBDOMAIN):
            return None
        return label
    if host != base and settings.DEBUG and settings.DEFAULT_TENANT:
        return settings.DEFAULT_TENANT
    return None


def is_apex(host):
    """Diz se o host é o domínio base, o da página institucional e do login central."""
    return split_host(host) == settings.TENANT_BASE_DOMAIN


def is_platform_host(host):
    """Diz se o host é o do painel da plataforma, `<PLATFORM_ADMIN_SUBDOMAIN>.<domínio base>`."""
    return split_host(host) == f'{settings.PLATFORM_ADMIN_SUBDOMAIN}.{settings.TENANT_BASE_DOMAIN}'


def active_tenant(slug):
    """Campus ativo do slug, ou `None`, sem distinguir campus inexistente de desativado.

    Só o campus ativo entra no cache, com os campos de `CACHED_FIELDS`; os demais são carregados se lidos.
    """
    from tenancy.models import Tenant

    data = cache.get(cache_key(slug))
    if data is None:
        data = Tenant.objects.filter(slug=slug, is_active=True).values(*CACHED_FIELDS).first()
        if data is None:
            return None
        cache.set(cache_key(slug), data, CACHE_TIMEOUT)
    return Tenant.from_db(
        'default', CACHED_FIELDS, [data[field.attname] for field in Tenant._meta.concrete_fields
                                   if field.attname in CACHED_FIELDS],
    )


def forget_tenant(*slugs):
    """Tira os slugs do cache agora e de novo no commit, para que outra requisição não guarde o valor antigo."""
    keys = [cache_key(slug) for slug in slugs if slug]

    def forget():
        cache.delete_many(keys)

    forget()
    transaction.on_commit(forget)


def tenant_url(request, tenant, path='/'):
    """Endereço de `path` no subdomínio de `tenant`, com o esquema e a porta da requisição."""
    host = request.get_host()
    port = host[len(split_host(host)):]
    return f'{request.scheme}://{tenant.slug}.{settings.TENANT_BASE_DOMAIN}{port}{path}'


def site_url(tenant, path='/'):
    """Endereço absoluto de `path` no subdomínio de `tenant`, com o esquema e a porta de `SITE_URL`.

    Serve aos e-mails, montados fora de requisição pelo worker. Sem campus, ou com `SITE_URL` fora do domínio
    base, como o IP da rede local no desenvolvimento, o endereço é o próprio `SITE_URL`.
    """
    parts = urlsplit(settings.SITE_URL)
    base = settings.TENANT_BASE_DOMAIN
    hostname = parts.hostname or ''
    if tenant is None or (hostname != base and not hostname.endswith(f'.{base}')):
        return settings.SITE_URL.rstrip('/') + path
    port = f':{parts.port}' if parts.port else ''
    return f'{parts.scheme or "https"}://{tenant.slug}.{settings.TENANT_BASE_DOMAIN}{port}{path}'


def resolve_tenant(host):
    slug = host_slug(host)
    return None if slug is None else active_tenant(slug)
