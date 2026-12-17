"""Chaves estrangeiras compostas `(tenant_id, <fk>)`, a defesa no próprio banco contra referência a outro campus.

O Django 5.2 não declara FK composta, então a operação `TenantCompositeForeignKeys` as cria a partir dos
models do estado da migration: para cada FK entre models de campus, a tabela de destino ganha
`UNIQUE (tenant_id, id)` e a de origem uma FK `(tenant_id, <coluna>)` para ela. Assim nem SQL cru grava um
agendamento com o espaço de outro campus. As restrições são adiadas até o fim da transação, como as FKs
que o Django cria, para não depender da ordem das gravações. A operação é idempotente: uma migration futura
que crie FK entre models de campus a repete, e só as restrições que faltam são criadas.
"""

from django.db.migrations.operations.base import Operation

UNIQUE_SUFFIX = 'tenant_pk'
FOREIGN_KEY_SUFFIX = 'same_tenant'
MAX_NAME = 63


def constraint_name(table, suffix):
    name = f'{table}_{suffix}'
    return name if len(name) <= MAX_NAME else f'{name[:MAX_NAME - len(suffix) - 1]}_{suffix}'


def is_tenant_aware(model):
    """Model de campus: tem `tenant` obrigatório apontando para o campus."""
    try:
        field = model._meta.get_field('tenant')
    except Exception:
        return False
    return field.is_relation and not field.null and field.related_model._meta.label_lower == 'tenancy.tenant'


def tenant_relations(apps):
    """Pares (campo de origem, model de destino) das FKs obrigatórias ou opcionais entre models de campus."""
    for model in apps.get_models():
        if not is_tenant_aware(model):
            continue
        for field in model._meta.concrete_fields:
            if field.is_relation and field.name != 'tenant' and is_tenant_aware(field.related_model):
                yield model, field, field.related_model


def expected_constraints(apps):
    """Nomes e SQL das restrições compostas, primeiro os `UNIQUE` dos destinos, depois as FKs."""
    targets, statements = {}, []
    relations = list(tenant_relations(apps))
    for _model, _field, target in relations:
        table = target._meta.db_table
        targets[constraint_name(table, UNIQUE_SUFFIX)] = (
            f'ALTER TABLE "{table}" ADD CONSTRAINT "{constraint_name(table, UNIQUE_SUFFIX)}" UNIQUE ("tenant_id", "id")'
        )
    for model, field, target in relations:
        table = model._meta.db_table
        name = constraint_name(f'{table}_{field.column}', FOREIGN_KEY_SUFFIX)
        statements.append((name, (
            f'ALTER TABLE "{table}" ADD CONSTRAINT "{name}" FOREIGN KEY ("tenant_id", "{field.column}") '
            f'REFERENCES "{target._meta.db_table}" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED'
        )))
    return [*targets.items(), *statements]


def existing_constraints(schema_editor, names):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('SELECT conname FROM pg_constraint WHERE conname = ANY(%s)', [list(names)])
        return {row[0] for row in cursor.fetchall()}


class TenantCompositeForeignKeys(Operation):
    """Cria as restrições compostas que faltam; o reverso as remove, as FKs antes dos `UNIQUE`."""

    reversible = True
    reduces_to_sql = False

    def state_forwards(self, app_label, state):
        pass

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        constraints = expected_constraints(to_state.apps)
        present = existing_constraints(schema_editor, [name for name, _sql in constraints])
        for name, sql in constraints:
            if name not in present:
                schema_editor.execute(sql)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        constraints = expected_constraints(from_state.apps)
        present = existing_constraints(schema_editor, [name for name, _sql in constraints])
        for name, sql in reversed(constraints):
            if name in present:
                table = sql.split('"')[1]
                schema_editor.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT "{name}"')

    def describe(self):
        return 'Cria as chaves estrangeiras compostas entre models de campus'
