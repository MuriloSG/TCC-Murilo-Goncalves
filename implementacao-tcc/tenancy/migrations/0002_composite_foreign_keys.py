from django.db import migrations

from tenancy.composite_keys import TenantCompositeForeignKeys


class Migration(migrations.Migration):
    """Defesa no banco: nenhuma FK entre models de campus aponta para registro de outro campus."""

    dependencies = [
        ('tenancy', '0001_initial'),
        ('accounts', '0001_initial'),
        ('audit', '0001_initial'),
        ('bookings', '0001_initial'),
        ('imports', '0001_initial'),
        ('notices', '0001_initial'),
        ('outbox', '0001_initial'),
        ('schedule', '0001_initial'),
        ('system_settings', '0001_initial'),
    ]

    operations = [TenantCompositeForeignKeys()]
