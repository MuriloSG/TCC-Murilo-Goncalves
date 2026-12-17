from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from tenancy.hosts import site_url
from tenancy.provisioning import provision_tenant


class Command(BaseCommand):
    """Cadastra um campus com o administrador inicial, como o painel da plataforma."""

    help = 'Cadastra um campus com os perfis iniciais e o administrador inicial.'

    def add_arguments(self, parser):
        parser.add_argument('--name', required=True, help='Nome do campus, como "IFNMG Campus Salinas".')
        parser.add_argument('--short-name', required=True, help='Nome curto, como "Salinas".')
        parser.add_argument('--slug', required=True, help='Endereço do campus, o subdomínio, como "salinas".')
        parser.add_argument('--admin-email', required=True, help='E-mail do administrador inicial.')
        parser.add_argument('--admin-name', default='', help='Nome do administrador, se ele ainda não tiver conta.')

    def handle(self, *args, **options):
        try:
            tenant, admin = provision_tenant(
                name=options['name'], short_name=options['short_name'], slug=options['slug'],
                admin_email=options['admin_email'], admin_name=options['admin_name'],
            )
        except ValidationError as error:
            raise CommandError(' '.join(error.messages)) from None
        self.stdout.write(self.style.SUCCESS(
            f'{tenant.name} cadastrado em {site_url(tenant)}, com {admin.email} como administrador.'
        ))
