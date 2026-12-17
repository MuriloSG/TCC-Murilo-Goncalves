from django.db import migrations

from tenancy.composite_keys import TenantCompositeForeignKeys


class Migration(migrations.Migration):
    """Defesa no banco: nenhuma FK entre models de campus aponta para registro de outro campus."""

    dependencies = [
        ('tenancy', '0003_tenant_identity'),
        ('accounts', '0006_membership'),
        ('imports', '0003_tenant_required'),
        ('notices', '0003_tenant_required'),
        ('schedule', '0003_tenant_required'),
        ('bookings', '0005_tenant_required'),
    ]

    operations = [TenantCompositeForeignKeys()]
