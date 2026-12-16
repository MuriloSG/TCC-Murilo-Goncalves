"""Acrescenta o campus, ainda nulo, e atribui ao Campus Salinas os registros existentes."""

import django.db.models.deletion
from django.db import migrations, models

from tenancy.backfill import fill_tenant


class Migration(migrations.Migration):

    dependencies = [
        ('notices', '0001_initial'),
        ('tenancy', '0002_salinas'),
    ]

    operations = [
        migrations.AddField(
            model_name='notice',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='notification',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        fill_tenant('notices', 'Notice', 'Notification'),
    ]
