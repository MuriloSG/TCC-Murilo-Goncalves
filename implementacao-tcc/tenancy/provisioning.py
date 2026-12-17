"""Cadastro de um campus pronto para o primeiro acesso: campus, configurações, perfis e administrador."""

from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.initial_roles import ADMINISTRATOR, create_initial_roles
from accounts.models import Role, User
from audit import catalog
from audit.models import AuditLog
from system_settings.models import SystemSetting
from tenancy.context import tenant_context
from tenancy.models import Tenant

SLUG_TAKEN_MESSAGE = 'Já existe um campus com este endereço e com outro nome. Escolha outro endereço.'
ADMIN_NAME_MESSAGE = 'Informe o nome do administrador: o e-mail ainda não tem conta.'
ADMIN_FIELDS = {'email': 'admin_email', 'name': 'admin_name'}


def provision_tenant(*, name, short_name, slug, admin_email, admin_name=''):
    """Cadastra o campus e o administrador inicial numa transação só, e devolve `(campus, administrador)`.

    Repetir o cadastro com o mesmo endereço e o mesmo nome não cria outro campus: completa o que faltar,
    como depois de uma resposta perdida. Com outro nome, o endereço é recusado. A conta nova recebe pela
    fila o e-mail de definição da senha, com o link do campus; a conta que já existe é só associada. As
    recusas da conta voltam nos campos `admin_email` e `admin_name`, as do campus nos campos dele.
    """
    slug = (slug or '').strip().lower()
    tenant = Tenant.objects.filter(slug=slug).first()
    created = tenant is None
    if created:
        tenant = Tenant(name=(name or '').strip(), short_name=(short_name or '').strip(), slug=slug)
        tenant.full_clean()
    elif tenant.name != (name or '').strip():
        raise ValidationError({'slug': SLUG_TAKEN_MESSAGE})
    if not (admin_name or '').strip() and not User.objects.filter(email__iexact=(admin_email or '').strip()).exists():
        raise ValidationError({'admin_name': ADMIN_NAME_MESSAGE})
    with transaction.atomic():
        if created:
            tenant.save()
        with tenant_context(tenant):
            if not SystemSetting.objects.general_setting().exists():
                SystemSetting.objects.save_general()
            roles = create_initial_roles()
            try:
                admin = appoint_admin(admin_email, admin_name, roles[ADMINISTRATOR])
            except ValidationError as error:
                if hasattr(error, 'error_dict'):
                    raise ValidationError(
                        {ADMIN_FIELDS.get(field, field): errors for field, errors in error.error_dict.items()},
                    ) from None
                raise
            if created:
                AuditLog.objects.record(
                    catalog.CREATE, catalog.TENANT, resource_id=tenant.pk,
                    new_values={'nome': tenant.name, 'sigla': tenant.short_name, 'endereco': tenant.slug, 'administrador': admin.email},
                )
    return tenant, admin


def appoint_admin(email, name, role=None):
    """Torna administradora do campus corrente a conta do e-mail, pela plataforma.

    Sem vínculo, a conta é cadastrada ou associada com `role`, ou com o perfil Administrador do campus; com
    o vínculo desativado, ele é reativado.
    """
    user = User.objects.filter(email__iexact=(email or '').strip()).first()
    membership = user.membership() if user else None
    with transaction.atomic():
        if membership is None:
            role = role or Role.objects.filter(code=ADMINISTRATOR).first()
            user = User.objects.register(email=email, name=name or (user.name if user else ''), role=role)
        elif not membership.is_active:
            user.reactivate()
        user.set_tenant_admin(True)
    return user
