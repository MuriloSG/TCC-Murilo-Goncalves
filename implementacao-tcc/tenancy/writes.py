"""Conferências de gravação dos models de campus, usadas pelo `save()` e pelas escritas em massa."""

from django.db import models

from tenancy.context import current_tenant, platform_scope_reason
from tenancy.exceptions import CrossTenantReference, CrossTenantWrite, TenantContextMissing


def is_tenant_aware(model):
    from tenancy.models import TenantAwareModel

    return isinstance(model, type) and issubclass(model, TenantAwareModel)


def tenant_references(model, names=None):
    """Chaves estrangeiras do model para outros models de campus, opcionalmente só as dos campos `names`."""
    return [
        field
        for field in model._meta.concrete_fields
        if field.is_relation
        and (field.many_to_one or field.one_to_one)
        and field.name != 'tenant'
        and is_tenant_aware(field.related_model)
        and (names is None or field.name in names)
    ]


def assign_tenant(obj):
    """Preenche o campus pelo contexto e recusa gravação fora dele.

    Sem campus corrente, só grava dentro de `platform_scope` e com o campus já definido no registro.
    """
    tenant = current_tenant()
    if tenant is None and platform_scope_reason() is None:
        raise TenantContextMissing()
    if obj.tenant_id is None:
        if tenant is None:
            raise TenantContextMissing('Gravação em platform_scope exige o campus do registro.')
        obj.tenant = tenant
    elif tenant is not None and obj.tenant_id != tenant.pk:
        raise CrossTenantWrite()


def check_references(objs, names=None):
    """Recusa registro que aponte para registro de outro campus, com uma consulta por chave estrangeira.

    O objeto relacionado já carregado é conferido sem consulta. Identificador inexistente fica para a
    integridade do banco, que o recusa ao gravar.
    """
    objs = list(objs)
    if not objs:
        return
    for field in tenant_references(type(objs[0]), names):
        pending = {}
        for obj in objs:
            if field.is_cached(obj):
                related = field.get_cached_value(obj)
                if related is not None and related.tenant_id != obj.tenant_id:
                    raise CrossTenantReference(field.name)
                continue
            value = getattr(obj, field.attname)
            if value is not None:
                pending.setdefault(value, set()).add(obj.tenant_id)
        if not pending:
            continue
        target = field.target_field.attname
        found = dict(
            field.related_model._base_manager.filter(**{f'{target}__in': pending}).values_list(target, 'tenant_id'),
        )
        for value, tenants in pending.items():
            if value in found and tenants != {found[value]}:
                raise CrossTenantReference(field.name)


def check_update_references(queryset, values):
    """Recusa `update()` que aponte linhas para registro de outro campus.

    Expressões, como as do `bulk_update` e `F()`, não são conferidas: só leem a própria linha.
    """
    for name, value in values.items():
        field = queryset.model._meta.get_field(name)
        if field not in tenant_references(queryset.model) or value is None or hasattr(value, 'resolve_expression'):
            continue
        if isinstance(value, models.Model):
            related_tenant = value.tenant_id
        else:
            related_tenant = (
                field.related_model._base_manager.filter(**{field.target_field.attname: value})
                .values_list('tenant_id', flat=True)
                .first()
            )
        if related_tenant is not None and queryset.exclude(tenant_id=related_tenant).exists():
            raise CrossTenantReference(field.name)
