from django.apps import AppConfig


class TenancyConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'tenancy'
    verbose_name = 'Campi'

    def ready(self):
        from django.core.checks import Tags, register

        from tenancy.checks import deployment_settings, tenant_managers

        register(tenant_managers, Tags.models)
        register(deployment_settings, Tags.security, deploy=True)
