"""Preenchimento do campus nos registros gravados antes do multi-tenant, usado pelas migrations dos apps."""

from django.db import migrations

INITIAL_TENANT_SLUG = 'salinas'


def fill_tenant(app_label, *model_names, **filters):
    """Operação que atribui ao Campus Salinas os registros sem campus dos models, com reversão vazia.

    `filters` restringe as linhas preenchidas, como as configurações gerais, que são do campus, ao
    contrário do servidor de e-mail, que é da plataforma. Os models históricos usam o manager comum,
    sem o filtro de campus.
    """

    def fill(apps, schema_editor):
        tenant = apps.get_model('tenancy', 'Tenant').objects.get(slug=INITIAL_TENANT_SLUG)
        for name in model_names:
            model = apps.get_model(app_label, name)
            model.objects.filter(tenant__isnull=True, **filters).update(tenant=tenant)

    return migrations.RunPython(fill, migrations.RunPython.noop)
