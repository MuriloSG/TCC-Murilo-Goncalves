"""Managers e queryset dos models de campus.

`TenantManager` é o manager padrão: toda consulta que parte dele, inclusive pelos gerenciadores de
relação reversa e muitos-para-muitos, que o Django cria a partir da classe do manager padrão, recebe
`tenant_id = <campus corrente>`. `UnscopedManager` (`Model.all_tenants`) não filtra e só funciona dentro
de `platform_scope`. O `_base_manager`, usado no acesso direto a chave estrangeira, continua sem filtro,
como a documentação do Django exige; a coerência vem das conferências de gravação.
"""

from django.db import models

from tenancy.context import current_tenant, platform_scope_reason
from tenancy.exceptions import CrossTenantWrite, PlatformScopeRequired, TenantContextMissing
from tenancy.expressions import CurrentTenantId
from tenancy.writes import assign_tenant, check_references, check_update_references

TENANT_FIELDS = frozenset({'tenant', 'tenant_id'})


class TenantQuerySet(models.QuerySet):
    """Escritas em massa com as mesmas conferências do `save()`, que elas não chamam."""

    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        for obj in objs:
            assign_tenant(obj)
        check_references(objs)
        return super().bulk_create(objs, *args, **kwargs)

    def bulk_update(self, objs, fields, *args, **kwargs):
        names = {self.model._meta.get_field(name).name for name in fields}
        if names & TENANT_FIELDS:
            raise CrossTenantWrite()
        objs = list(objs)
        tenant = current_tenant()
        if tenant is None and platform_scope_reason() is None:
            raise TenantContextMissing()
        if tenant is not None and any(obj.tenant_id != tenant.pk for obj in objs):
            raise CrossTenantWrite()
        check_references(objs, names)
        return super().bulk_update(objs, fields, *args, **kwargs)

    def update(self, **kwargs):
        if kwargs.keys() & TENANT_FIELDS:
            raise CrossTenantWrite()
        check_update_references(self, kwargs)
        return super().update(**kwargs)

    bulk_create.alters_data = True
    bulk_update.alters_data = True
    update.alters_data = True


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    """Manager padrão dos models de campus; sem campus corrente, a consulta lança `TenantContextMissing`."""

    def get_queryset(self):
        return super().get_queryset().filter(tenant_id=CurrentTenantId())


class UnscopedManager(models.Manager.from_queryset(TenantQuerySet)):
    """Acesso a todos os campi, para o painel da plataforma e os workers, só dentro de `platform_scope`."""

    def get_queryset(self):
        if platform_scope_reason() is None:
            raise PlatformScopeRequired()
        return super().get_queryset()
