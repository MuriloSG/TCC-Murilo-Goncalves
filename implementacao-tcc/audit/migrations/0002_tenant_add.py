"""Acrescenta o campus, que continua opcional, e atribui ao Campus Salinas os registros existentes."""

import django.db.models.deletion
from django.db import migrations, models

from tenancy.backfill import fill_tenant


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0001_initial'),
        ('tenancy', '0002_salinas'),
    ]

    operations = [
        migrations.AddField(
            model_name='auditlog',
            name='tenant',
            field=models.ForeignKey(
                blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        fill_tenant('audit', 'AuditLog'),
    ]
