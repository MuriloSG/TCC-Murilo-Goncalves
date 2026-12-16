"""Models de campus usados só pelos testes do núcleo.

São `managed = False` para ficar fora das migrations e da serialização do banco de teste; as tabelas
são criadas por `create_tables` dentro da transação da classe de teste e somem no rollback dela.
"""

from django.db import connection, models

from tenancy.models import TenantAwareModel


class Building(TenantAwareModel):
    name = models.CharField(max_length=50)

    class Meta:
        app_label = 'tenancy'
        managed = False


class Room(TenantAwareModel):
    building = models.ForeignKey(Building, on_delete=models.PROTECT, related_name='rooms')
    name = models.CharField(max_length=50)
    seats = models.PositiveIntegerField(default=0)

    class Meta:
        app_label = 'tenancy'
        managed = False


MODULE_LEVEL_ROOMS = Room.objects.all()


def create_tables():
    with connection.schema_editor() as editor:
        editor.create_model(Building)
        editor.create_model(Room)
