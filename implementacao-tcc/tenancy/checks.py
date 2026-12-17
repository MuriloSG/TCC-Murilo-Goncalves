"""Conferências do isolamento por campus: managers dos models e configuração de domínio na implantação."""

from urllib.parse import urlsplit

from django.apps import apps
from django.conf import settings
from django.core.checks import Error, Warning

from tenancy.managers import TenantManager, TenantQuerySet, UnscopedManager
from tenancy.models import TenantAwareModel


def model_managers(model):
    """Erros dos managers de um model de campus.

    `QuerySet.as_manager()` e `models.Manager` não filtram pelo campus; o manager padrão precisa ser um
    `TenantManager` com queryset derivado de `TenantQuerySet`, e os demais, `TenantManager` ou
    `UnscopedManager`.
    """
    label = model._meta.label
    errors = []
    default = model._meta.default_manager
    if not isinstance(default, TenantManager) or not issubclass(default._queryset_class, TenantQuerySet):
        errors.append(Error(
            f'O manager padrão de {label} não filtra pelo campus.',
            hint=(
                'Declare objects = TenantManager() como primeiro manager, ou TenantManager.from_queryset(QuerySet)() '
                'com um QuerySet derivado de TenantQuerySet.'
            ),
            obj=model,
            id='tenancy.E001',
        ))
    for manager in model._meta.managers:
        if manager is not default and not isinstance(manager, (TenantManager, UnscopedManager)):
            errors.append(Error(
                f'O manager {manager.name} de {label} não filtra pelo campus.',
                hint='Use TenantManager, ou UnscopedManager para o acesso a todos os campi em platform_scope.',
                obj=model,
                id='tenancy.E002',
            ))
    return errors


def tenant_managers(app_configs, **kwargs):
    models = apps.get_models() if app_configs is None else [
        model for config in app_configs for model in config.get_models()
    ]
    return [error for model in models if issubclass(model, TenantAwareModel) for error in model_managers(model)]


def deployment_settings(app_configs, **kwargs):
    """Confere, no `check --deploy`, que o domínio base, os hosts, os cookies, a origem do CSRF e os links dos
    e-mails formam uma instalação em que os campi, o domínio base e o painel funcionam juntos sob HTTPS.

    São erros: domínio de desenvolvimento, hosts que não aceitam os subdomínios, cookie de sessão vazio ou fora
    do domínio base (a sessão precisa passar entre os campi e o painel), cookie CSRF com domínio (o token é de
    cada endereço), origens do CSRF sem os campi e links dos e-mails fora do domínio ou sem HTTPS. São avisos:
    o campus padrão, que só vale com `DEBUG`, e o cabeçalho do proxy que informa o HTTPS.
    """
    base = settings.TENANT_BASE_DOMAIN
    problems = []
    if base == 'localhost' or base.endswith('.localhost'):
        problems.append(Error(
            'DJANGO_TENANT_BASE_DOMAIN usa o domínio de desenvolvimento.',
            hint='Defina DJANGO_TENANT_BASE_DOMAIN com o domínio da plataforma, sem o subdomínio do campus.',
            id='tenancy.E003',
        ))
    hosts = settings.ALLOWED_HOSTS
    if f'.{base}' not in hosts and '*' not in hosts:
        problems.append(Error(
            'DJANGO_ALLOWED_HOSTS não aceita os subdomínios dos campi.',
            hint=f'Inclua .{base}, que aceita o domínio base, o painel e todos os campi.',
            id='tenancy.E005',
        ))
    cookie_domain = (settings.SESSION_COOKIE_DOMAIN or '').lstrip('.')
    if not cookie_domain:
        problems.append(Error(
            'DJANGO_SESSION_COOKIE_DOMAIN está vazio: a sessão não passa entre os campi, o domínio base e o painel.',
            hint=f'Use .{base}.',
            id='tenancy.E006',
        ))
    elif cookie_domain != base and not cookie_domain.endswith(f'.{base}'):
        problems.append(Error(
            'DJANGO_SESSION_COOKIE_DOMAIN não pertence ao domínio base dos campi.',
            hint=f'Use .{base} para que a sessão valha em todos os campi.',
            id='tenancy.E004',
        ))
    if settings.CSRF_COOKIE_DOMAIN:
        problems.append(Error(
            'O cookie CSRF tem domínio: o token de um campus valeria nos outros.',
            hint='Deixe CSRF_COOKIE_DOMAIN sem valor.',
            id='tenancy.E007',
        ))
    origins = settings.CSRF_TRUSTED_ORIGINS
    if not any(origin.startswith(f'https://*.{base}') for origin in origins) or not any(
        origin == f'https://{base}' or origin.startswith(f'https://{base}:') for origin in origins
    ):
        problems.append(Error(
            'DJANGO_CSRF_TRUSTED_ORIGINS não traz o domínio base e os subdomínios dos campi em HTTPS.',
            hint=f'Use https://{base},https://*.{base}, com a porta se ela não for a padrão.',
            id='tenancy.E008',
        ))
    site = urlsplit(settings.SITE_URL)
    if site.scheme != 'https' or not (site.hostname == base or (site.hostname or '').endswith(f'.{base}')):
        problems.append(Error(
            'DJANGO_SITE_URL não está em HTTPS dentro do domínio base: os links dos e-mails sairiam errados.',
            hint=f'Use https://{base} ou o endereço de um campus, como https://salinas.{base}.',
            id='tenancy.E009',
        ))
    if not settings.SECURE_PROXY_SSL_HEADER:
        problems.append(Warning(
            'DJANGO_TRUSTED_PROXY_SSL_HEADER está vazio: atrás do proxy, a aplicação não sabe que a requisição é HTTPS.',
            hint='Na Railway, use HTTP_X_FORWARDED_PROTO.',
            id='tenancy.W002',
        ))
    if settings.DEFAULT_TENANT:
        problems.append(Warning(
            'DJANGO_DEFAULT_TENANT está definido; ele só vale com DEBUG ligado.',
            hint='Deixe DJANGO_DEFAULT_TENANT sem valor fora do desenvolvimento.',
            id='tenancy.W001',
        ))
    return problems
