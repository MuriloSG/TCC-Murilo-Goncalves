from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from tenancy.context import tenant_context
from tenancy.models import Tenant


class Command(BaseCommand):
    help = 'Torna um usuário administrador de um campus, ou deixa de ser, criando o vínculo se faltar.'

    def add_arguments(self, parser):
        parser.add_argument('email', help='E-mail do usuário.')
        parser.add_argument('--campus', required=True, help='Slug do campus.')
        action = parser.add_mutually_exclusive_group(required=True)
        action.add_argument('--grant', action='store_true', help='Torna administrador do campus.')
        action.add_argument('--revoke', action='store_true', help='Retira a administração do campus.')

    def handle(self, *args, **options):
        email = User.objects.normalize_email(options['email'])
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            raise CommandError(f'Não existe usuário com o e-mail {email}.')
        tenant = Tenant.objects.filter(slug=options['campus']).first()
        if tenant is None:
            raise CommandError(f'Não existe campus com o slug {options["campus"]}.')
        value = options['grant']
        try:
            with tenant_context(tenant):
                user.set_tenant_admin(value)
        except ValidationError as error:
            raise CommandError(' '.join(error.messages)) from error
        situation = 'agora administra' if value else 'deixou de administrar'
        self.stdout.write(self.style.SUCCESS(f'O usuário {user.email} {situation} o {tenant.name}.'))
