"""Conferência de que todo model de campus só tem managers que respeitam o isolamento."""

from django.apps import apps
from django.core.checks import Error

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
