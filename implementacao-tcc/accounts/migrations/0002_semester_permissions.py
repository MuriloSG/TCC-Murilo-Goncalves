from django.db import migrations

PERMISSIONS = [
    ('SEMESTRE.CRIAR', 'Cadastrar semestre com as faixas de horário'),
    ('SEMESTRE.EDITAR', 'Alterar o período e as faixas de horário do semestre'),
    ('SEMESTRE.EXCLUIR', 'Excluir semestre sem aulas nem solicitações'),
]


def create_permissions(apps, schema_editor):
    Permission = apps.get_model('accounts', 'Permission')
    Role = apps.get_model('accounts', 'Role')
    RolePermission = apps.get_model('accounts', 'RolePermission')
    created = [Permission.objects.get_or_create(code=code, defaults={'description': text})[0] for code, text in PERMISSIONS]
    admin = Role.objects.filter(code='ADMINISTRADOR').first()
    if admin is not None:
        for permission in created:
            RolePermission.objects.get_or_create(role=admin, permission=permission)


def remove_permissions(apps, schema_editor):
    apps.get_model('accounts', 'Permission').objects.filter(code__in=[code for code, _ in PERMISSIONS]).delete()


class Migration(migrations.Migration):
    dependencies = [('accounts', '0001_initial')]
    operations = [migrations.RunPython(create_permissions, remove_permissions)]
