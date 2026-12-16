"""Acrescenta o campus nulo e atribui ao Campus Salinas as configurações gerais; o servidor de e-mail fica sem campus."""

import django.db.models.deletion
from django.db import migrations, models

from tenancy.backfill import fill_tenant


class Migration(migrations.Migration):

    dependencies = [
        ('system_settings', '0002_alter_systemsetting_kind'),
        ('tenancy', '0002_salinas'),
    ]

    operations = [
        migrations.AddField(
            model_name='systemsetting',
            name='tenant',
            field=models.ForeignKey(
                blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        fill_tenant('system_settings', 'SystemSetting', kind='geral'),
    ]
