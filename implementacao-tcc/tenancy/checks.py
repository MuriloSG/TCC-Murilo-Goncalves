"""Conferências do isolamento por campus: managers dos models e configuração de domínio na implantação."""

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
    """Recusa domínio base de desenvolvimento e cookie de sessão fora do domínio base; avisa do campus padrão."""
    base = settings.TENANT_BASE_DOMAIN
    problems = []
    if base == 'localhost' or base.endswith('.localhost'):
        problems.append(Error(
            'DJANGO_TENANT_BASE_DOMAIN usa o domínio de desenvolvimento.',
            hint='Defina DJANGO_TENANT_BASE_DOMAIN com o domínio da plataforma, sem o subdomínio do campus.',
            id='tenancy.E003',
        ))
    cookie_domain = (settings.SESSION_COOKIE_DOMAIN or '').lstrip('.')
    if cookie_domain and cookie_domain != base and not cookie_domain.endswith(f'.{base}'):
        problems.append(Error(
            'DJANGO_SESSION_COOKIE_DOMAIN não pertence ao domínio base dos campi.',
            hint=f'Use .{base} para que a sessão valha em todos os campi.',
            id='tenancy.E004',
        ))
    if settings.DEFAULT_TENANT:
        problems.append(Warning(
            'DJANGO_DEFAULT_TENANT está definido; ele só vale com DEBUG ligado.',
            hint='Deixe DJANGO_DEFAULT_TENANT sem valor fora do desenvolvimento.',
            id='tenancy.W001',
        ))
    return problems
