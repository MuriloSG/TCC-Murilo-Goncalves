"""Expressão do ORM que lê o campus corrente só quando o SQL é gerado."""

from django.db import models

from tenancy.context import require_tenant


class CurrentTenantId(models.Expression):
    """Identificador do campus corrente, resolvido a cada compilação da consulta.

    Ler o campus ao criar o queryset quebraria os querysets montados na carga do módulo, como os
    `queryset=Course.objects.all()` dos formulários, que são criados uma vez e avaliados em todas as
    requisições. Sem campus corrente, a compilação lança `TenantContextMissing`.
    """

    output_field = models.BigIntegerField()

    def as_sql(self, compiler, connection):
        return '%s', [require_tenant().pk]

    def get_group_by_cols(self):
        return []
