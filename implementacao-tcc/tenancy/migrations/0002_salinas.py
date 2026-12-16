"""Cria o Campus Salinas, o primeiro campus da plataforma, ao qual os dados existentes passam a pertencer."""

from django.db import migrations

SALINAS = {'slug': 'salinas', 'name': 'IFNMG Campus Salinas', 'short_name': 'Salinas'}


def create_salinas(apps, schema_editor):
    Tenant = apps.get_model('tenancy', 'Tenant')
    Tenant.objects.get_or_create(slug=SALINAS['slug'], defaults=SALINAS)


def delete_salinas(apps, schema_editor):
    apps.get_model('tenancy', 'Tenant').objects.filter(slug=SALINAS['slug']).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('tenancy', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(create_salinas, delete_salinas),
    ]
