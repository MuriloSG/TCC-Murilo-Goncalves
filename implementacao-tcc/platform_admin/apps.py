from django.apps import AppConfig


class PlatformAdminConfig(AppConfig):
    """Painel da plataforma, servido só no host `admin.` e só ao superadmin."""

    name = 'platform_admin'
    verbose_name = 'Administração da plataforma'
