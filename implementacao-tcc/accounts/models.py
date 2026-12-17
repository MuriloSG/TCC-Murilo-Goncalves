from contextlib import contextmanager
from contextvars import ContextVar

from allauth.account.models import EmailAddress
from django.apps import apps
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils.crypto import salted_hmac

from accounts.emails import PASSWORD_LINK

from accounts.permissions import (
    ADMINISTRATIVE_CAPABILITY,
    PLATFORM_PERMISSIONS,
    RESOURCE_LABELS,
    SUPERADMIN_RESERVED_PERMISSIONS,
)
from accounts import notifications
from audit import catalog
from audit.models import AuditLog
from notices.events import announce
from notices.realtime import close_connections
from outbox.models import OutboxEntry
from tenancy.context import current_tenant, platform_scope, require_tenant, tenant_context
from tenancy.managers import TenantManager, TenantQuerySet
from tenancy.models import Tenant, TenantAwareModel

ROLE_CODE_PATTERN = r'^[A-Z]+(_[A-Z]+)*$'
PERMISSION_CODE_PATTERN = r'^[A-Z]+(_[A-Z]+)*\.[A-Z]+(_[A-Z]+)*$'
INSTITUTIONAL_EMAIL_DOMAIN = 'ifnmg.edu.br'
USERNAME_TAKEN_MESSAGE = 'Este nome de usuário já pertence a outro usuário. Use outro nome de usuário.'
UNCHANGED = object()
"""Ausência de valor em uma operação, distinta de um valor vazio que exclui o dado."""


def normalize_username(value):
    """Apara e reduz espaços sem mudar caixa nem acentos, que precisam casar com dados externos."""
    return ' '.join((value or '').split()) or None


class AdministrativeContinuityViolation(ValidationError):
    def __init__(self, message=None):
        super().__init__(
            message
            or 'Operação recusada: o sistema ficaria sem nenhum usuário ativo '
            'com capacidade administrativa. Antes, garanta que outro usuário ativo '
            'tenha as permissões de gestão de usuários.',
            code='administrative_continuity',
        )


class SuperadminOnlyOperation(ValidationError):
    def __init__(self, message=None):
        super().__init__(
            message or 'Somente um superadmin ativo pode alterar o e-mail de um superadmin.',
            code='superadmin_only',
        )


def validate_institutional_email(value):
    """Recusa o e-mail fora do domínio institucional, sem diferenciar maiúsculas e minúsculas."""
    if not (value or '').strip().lower().endswith(f'@{INSTITUTIONAL_EMAIL_DOMAIN}'):
        raise ValidationError(
            f'Este e-mail não é institucional. Use um e-mail terminado em @{INSTITUTIONAL_EMAIL_DOMAIN}.',
            code='institutional_email',
        )


def role_required_error():
    return ValidationError({'role': 'Informe o perfil.'}, code='required')


ROLE_NOT_COVERED_MESSAGE = 'Somente quem já tem todas as permissões deste perfil pode atribuí-lo.'
OWN_USERNAME_MESSAGE = 'O próprio nome de usuário só pode ser alterado por outro usuário com permissão para isso.'
ACCOUNT_NOT_COVERED_MESSAGE = (
    'Somente quem já tem todas as permissões deste usuário pode alterar o e-mail, '
    'o nome de usuário, o perfil ou a situação dele.'
)
TENANT_ADMIN_ACCOUNT_MESSAGE = (
    'Somente um administrador do campus pode alterar o nome de usuário, o perfil ou a situação de outro '
    'administrador do campus.'
)
SHARED_ACCOUNT_MESSAGE = (
    'Esta conta também é usada em outro campus. Peça a alteração do nome, do e-mail ou do nome de usuário '
    'ao administrador da plataforma.'
)
EMAIL_TAKEN_MESSAGE = 'Já existe um usuário com este e-mail.'


class InsufficientAuthority(ValidationError):
    def __init__(self, message, field=None):
        error = ValidationError(message, code='insufficient_authority')
        super().__init__({field: error} if field else error)


def is_active_superadmin(user):
    """Administrador da plataforma: altera os dados de qualquer conta, mas não tem poder implícito nos campi."""
    return user.is_active and user.is_superadmin


def check_role_assignable(executor, role):
    """Recusa perfil com permissão que o executor não tem; `None` é operação fora da web."""
    if executor is None or executor.is_tenant_admin:
        return
    codes = set(role.permissions.values_list('code', flat=True)) - SUPERADMIN_RESERVED_PERMISSIONS
    if not executor.covers(codes):
        raise InsufficientAuthority(ROLE_NOT_COVERED_MESSAGE, 'role')


def teacher_link_change(previous, current):
    """Docentes que a troca de nome de usuário desliga e liga, em destaque na auditoria por mudar o escopo."""
    if (previous or '').casefold() == (current or '').casefold():
        return None
    Teacher = apps.get_model('schedule', 'Teacher')
    names = {
        key: Teacher.objects.filter(name__iexact=value).values_list('name', flat=True).first() if value else None
        for key, value in (('docente_desligado', previous), ('docente_ligado', current))
    }
    return {key: value for key, value in names.items() if value} or None


def register_teacher(username):
    """Cria o docente do nome de usuário, se ainda não existir; devolve o vínculo para a auditoria."""
    if not username:
        return None
    Teacher = apps.get_model('schedule', 'Teacher')
    teacher, created = Teacher.objects.resolve(username)
    return {'docente_ligado': teacher.name, 'docente_criado': created}


def check_account_manageable(executor, target, field=None):
    """Recusa alterar conta com permissão que o executor não tem no campus; administrador do campus só por outro."""
    if executor is None or executor.is_tenant_admin:
        return
    membership = target.membership()
    if membership is not None and membership.is_tenant_admin:
        raise InsufficientAuthority(TENANT_ADMIN_ACCOUNT_MESSAGE, field)
    if not executor.covers(target.granted_permissions()):
        raise InsufficientAuthority(ACCOUNT_NOT_COVERED_MESSAGE, field)


class ReservedPermissionNotGrantable(ValidationError):
    def __init__(self, codes):
        super().__init__(
            'Permissões reservadas ao administrador do campus não podem ser concedidas a perfis: '
            + ', '.join(sorted(codes))
            + '.',
            code='reserved_permission',
        )


class RoleInUse(ValidationError):
    def __init__(self, count):
        linked = '1 usuário vinculado' if count == 1 else f'{count} usuários vinculados'
        super().__init__(
            f'O perfil não pode ser excluído porque tem {linked}. '
            'Troque o perfil desses usuários antes de excluí-lo.',
            code='role_in_use',
            params={'count': count},
        )


def lock_tenant_memberships():
    """Trava os vínculos do campus corrente, que a continuidade administrativa confere."""
    list(Membership.objects.order_by('pk').select_for_update().values_list('pk', flat=True))


def ensure_administrative_continuity():
    """Recusa deixar o campus corrente sem vínculo ativo com capacidade administrativa."""
    if not Membership.objects.with_administrative_capability().exists():
        raise AdministrativeContinuityViolation()


_continuity_deferred = ContextVar('continuity_deferred', default=False)


@contextmanager
def deferred_administrative_continuity():
    """Adia a verificação da continuidade administrativa para quem abriu o bloco, como na importação."""
    token = _continuity_deferred.set(True)
    try:
        yield
    finally:
        _continuity_deferred.reset(token)


@contextmanager
def administrative_continuity():
    with transaction.atomic():
        lock_tenant_memberships()
        yield
        if not _continuity_deferred.get():
            ensure_administrative_continuity()


def grantable_permissions(permissions):
    codes = {
        permission.code if isinstance(permission, Permission) else permission
        for permission in permissions
    }
    reserved = codes & SUPERADMIN_RESERVED_PERMISSIONS
    if reserved:
        raise ReservedPermissionNotGrantable(reserved)
    found = list(Permission.objects.filter(code__in=codes))
    missing = codes - {permission.code for permission in found}
    if missing:
        raise ValidationError(
            {'permissions': 'Permissões inexistentes no catálogo: ' + ', '.join(sorted(missing)) + '.'},
            code='unknown_permission',
        )
    return found


USER_STATUS_FILTERS = {'ativos': True, 'inativos': False}


class UserQuerySet(models.QuerySet):
    """Contas da plataforma; as consultas de tela passam por `in_tenant`, que recorta pelo vínculo com o campus."""

    def in_tenant(self, active=None):
        """Contas com vínculo no campus corrente; `active` recorta pela situação do vínculo."""
        memberships = Membership.objects.all() if active is None else Membership.objects.filter(is_active=active)
        return self.filter(pk__in=memberships.values('user_id'))

    def with_membership_details(self):
        """Anota a situação, o perfil e a administração do vínculo com o campus corrente, para as listas."""
        membership = Membership.objects.filter(user=models.OuterRef('pk'))
        return self.annotate(
            membership_active=models.Subquery(membership.values('is_active')[:1]),
            membership_admin=models.Subquery(membership.values('is_tenant_admin')[:1]),
            role_name=models.Subquery(membership.values('role__name')[:1]),
        )

    def search(self, term='', status=''):
        """Filtra pelo termo, sem diferenciar caixa, e pela situação do vínculo, ativos ou inativos."""
        queryset = self
        if term:
            queryset = queryset.filter(
                models.Q(name__icontains=term)
                | models.Q(email__icontains=term)
                | models.Q(username__icontains=term),
            )
        if status in USER_STATUS_FILTERS:
            queryset = queryset.in_tenant(active=USER_STATUS_FILTERS[status])
        return queryset

    def with_permission(self, code):
        """Contas ativas com vínculo ativo no campus que concede a permissão, pela regra de `User.has_perm`."""
        memberships = Membership.objects.filter(is_active=True)
        if code in SUPERADMIN_RESERVED_PERMISSIONS:
            memberships = memberships.filter(is_tenant_admin=True)
        else:
            memberships = memberships.filter(models.Q(is_tenant_admin=True) | models.Q(role__permissions__code=code))
        return self.filter(is_active=True, pk__in=memberships.values('user_id'))

    def with_administrative_capability(self):
        return self.filter(pk__in=Membership.objects.with_administrative_capability().values('user_id'))


class UserManager(BaseUserManager.from_queryset(UserQuerySet)):
    @classmethod
    def normalize_email(cls, email):
        return (email or '').strip().lower()

    def register(self, email, name, role, username=None, executor=None, password=None):
        """Cadastra no campus corrente e, sem senha provisória, enfileira o link para definir a senha no outbox.

        Com nome de usuário, garante o docente de mesmo nome, para que ele já possa ser escolhido nas aulas. O
        e-mail de uma conta que já existe na plataforma só associa a conta ao campus, com o perfil, sem mudar
        nome, nome de usuário nem senha; `user.associated` diz qual dos dois aconteceu.
        """
        require_tenant()
        if role is None:
            raise role_required_error()
        check_role_assignable(executor, role)
        try:
            validate_institutional_email(email)
        except ValidationError as error:
            raise ValidationError({'email': error.error_list}) from None
        existing = self.filter(email__iexact=self.normalize_email(email)).first()
        if existing is not None:
            return self.associate(existing, role)
        user = self.model(
            email=self.normalize_email(email),
            name=(name or '').strip(),
            username=username,
            is_active=True,
            is_superadmin=False,
        )
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.full_clean()
        new_values = {
            'email': user.email,
            'name': user.name,
            'username': user.username,
            'role': role.code,
        }
        if password:
            new_values['initial_access'] = 'Senha provisória definida no cadastro'
        with transaction.atomic(using=self.db):
            user.save(using=self.db)
            Membership.objects.create(user=user, role=role)
            if not password:
                OutboxEntry.objects.using(self.db).enqueue(PASSWORD_LINK, user.pk)
            teacher = register_teacher(user.username)
            AuditLog.objects.record(
                catalog.CREATE,
                catalog.USER,
                resource_id=user.pk,
                new_values=new_values,
                metadata=teacher,
            )
        user.associated = False
        return user

    def associate(self, user, role):
        """Associa ao campus corrente, com o perfil, uma conta que já existe na plataforma."""
        if Membership.objects.filter(user=user).exists():
            raise ValidationError({'email': ValidationError(EMAIL_TAKEN_MESSAGE, code='unique')})
        with transaction.atomic(using=self.db):
            Membership.objects.create(user=user, role=role)
            teacher = register_teacher(user.username)
            AuditLog.objects.record(
                catalog.CREATE,
                catalog.USER,
                resource_id=user.pk,
                new_values={'email': user.email, 'name': user.name, 'username': user.username, 'role': role.code},
                metadata=(teacher or {}) | {'conta_existente': True},
            )
        user.forget_authorization()
        user.associated = True
        return user

    def create_superadmin(self, email, name, password):
        """Cria o administrador da plataforma e, havendo campus corrente, o torna administrador dele.

        O atributo não dá acesso aos campi: o acesso vem do vínculo de administrador do campus.
        """
        user = self.model(
            email=self.normalize_email(email),
            name=(name or '').strip(),
            is_active=True,
            is_superadmin=True,
        )
        user.set_password(password)
        user.full_clean()
        with transaction.atomic(using=self.db):
            user.save(using=self.db)
            values = {'email': user.email, 'name': user.name, 'superadmin': True}
            if current_tenant() is not None:
                Membership.objects.create(user=user, is_tenant_admin=True)
                values['campus_admin'] = True
            AuditLog.objects.record(catalog.CREATE, catalog.USER, resource_id=user.pk, new_values=values)
        return user


class User(AbstractBaseUser):
    """Conta da plataforma, autenticada pelo e-mail; `username` é identificador de domínio, e não credencial.

    A conta é uma só para todos os campi. O perfil, as permissões e a situação em cada campus são do vínculo
    (`Membership`) com o campus corrente; `is_active` bloqueia a conta inteira, e `is_superadmin` marca o
    administrador da plataforma, sem poder implícito nos campi.
    """

    email = models.EmailField('e-mail', max_length=254, unique=True)
    name = models.CharField('nome', max_length=150)
    username = models.CharField('nome de usuário', max_length=150, null=True, blank=True)
    is_active = models.BooleanField('ativo', default=True)
    is_superadmin = models.BooleanField('superadmin', default=False)
    session_epoch = models.PositiveIntegerField('geração das sessões', default=0)
    active_tenant = models.ForeignKey(
        'tenancy.Tenant',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name='+',
        verbose_name='campus ativo',
    )
    created_at = models.DateTimeField('criado em', auto_now_add=True)

    objects = UserManager()

    USERNAME_FIELD = 'email'
    EMAIL_FIELD = 'email'
    REQUIRED_FIELDS = ['name']

    class Meta:
        verbose_name = 'usuário'
        verbose_name_plural = 'usuários'
        constraints = [
            models.UniqueConstraint(
                Lower('email'),
                name='user_email_unique_ci',
                violation_error_message='Já existe um usuário com este e-mail.',
            ),
            models.UniqueConstraint(
                Lower('username'),
                name='user_username_unique_ci',
                violation_error_message=USERNAME_TAKEN_MESSAGE,
            ),
        ]

    def __str__(self):
        return self.email

    def clean(self):
        """Confere a unicidade do nome de usuário sem caixa, que o `unique=True` não alcança."""
        super().clean()
        self.email = self.__class__.objects.normalize_email(self.email)
        self.username = normalize_username(self.username)
        if self.username is None:
            return
        taken = self.__class__.objects.filter(username__iexact=self.username)
        if self.pk is not None:
            taken = taken.exclude(pk=self.pk)
        if taken.exists():
            raise ValidationError({'username': ValidationError(USERNAME_TAKEN_MESSAGE, code='username_taken')})

    def membership(self):
        """Vínculo da conta com o campus corrente, ativo ou não; `None` fora de campus ou sem vínculo.

        Guardado por campus na instância, para que a troca de contexto nunca reaproveite o vínculo de outro.
        """
        tenant = current_tenant()
        if tenant is None or self.pk is None:
            return None
        cache = self.__dict__.setdefault('_membership_cache', {})
        if tenant.pk not in cache:
            cache[tenant.pk] = Membership.objects.select_related('role').filter(user=self).first()
        return cache[tenant.pk]

    def active_membership(self):
        """Vínculo que dá acesso ao campus corrente: o da conta ativa, quando ele também está ativo."""
        membership = self.membership()
        if not self.is_active or membership is None or not membership.is_active:
            return None
        return membership

    @property
    def is_tenant_admin(self):
        membership = self.active_membership()
        return membership is not None and membership.is_tenant_admin

    def forget_authorization(self):
        """Descarta o vínculo e as permissões guardados, depois de uma mudança neles."""
        self.__dict__.pop('_membership_cache', None)
        self.__dict__.pop('_effective_permissions_cache', None)

    def effective_permissions(self):
        """Permissões no campus corrente: todas para o administrador do campus; senão, as do perfil do vínculo."""
        membership = self.active_membership()
        if membership is None:
            return frozenset()
        cache = self.__dict__.setdefault('_effective_permissions_cache', {})
        if membership.tenant_id not in cache:
            if membership.is_tenant_admin:
                codes = Permission.objects.values_list('code', flat=True)
            else:
                codes = (
                    Permission.objects.filter(roles=membership.role_id)
                    .exclude(code__in=SUPERADMIN_RESERVED_PERMISSIONS)
                    .values_list('code', flat=True)
                )
            cache[membership.tenant_id] = frozenset(codes)
        return cache[membership.tenant_id]

    def activate_tenant(self, tenant):
        """Torna `tenant` o campus ativo da conta, em todos os aparelhos, e diz se o campus mudou.

        A conta opera um campus por vez: as requisições de outro campus pedem a troca até ela ser confirmada, e
        as notificações em tempo real abertas no campus anterior são encerradas.
        """
        if self.active_tenant_id == tenant.pk:
            return False
        if self.active_tenant_id is not None:
            close_connections(self.pk, self.active_tenant_id)
        type(self).objects.filter(pk=self.pk).update(active_tenant=tenant)
        self.active_tenant = tenant
        return True

    def _get_session_auth_hash(self, secret=None):
        """Na geração 0, o hash padrão do Django; depois, a geração entra no hash e derruba as sessões anteriores."""
        if not self.session_epoch:
            return super()._get_session_auth_hash(secret)
        key_salt = 'accounts.models.User.get_session_auth_hash'
        return salted_hmac(key_salt, f'{self.password}:{self.session_epoch}', secret=secret, algorithm='sha256').hexdigest()

    def end_sessions_if_changed_by_another(self, executor):
        """Encerra as sessões da conta alterada por outra pessoa, em qualquer backend de sessão."""
        if executor is not None and executor.pk == self.pk:
            return
        type(self).objects.filter(pk=self.pk).update(session_epoch=models.F('session_epoch') + 1)
        self.session_epoch = type(self).objects.values_list('session_epoch', flat=True).get(pk=self.pk)

    def granted_permissions(self):
        """Permissões que o vínculo com o campus concede quando ativo; o administrador concede também as reservadas."""
        membership = self.membership()
        if membership is None:
            return frozenset()
        if membership.is_tenant_admin:
            return frozenset(Permission.objects.values_list('code', flat=True)) | SUPERADMIN_RESERVED_PERMISSIONS
        return frozenset(
            Permission.objects.filter(roles=membership.role_id)
            .exclude(code__in=SUPERADMIN_RESERVED_PERMISSIONS)
            .values_list('code', flat=True)
        )

    def covers(self, codes):
        """Diz se a conta tem no campus corrente todas as permissões de `codes`."""
        return self.is_tenant_admin or (self.active_membership() is not None and set(codes) <= self.effective_permissions())

    def has_perm(self, perm, obj=None):
        """Permissão no campus corrente; as da plataforma valem só ao superadmin ativo e fora de campus."""
        if perm in PLATFORM_PERMISSIONS:
            return self.is_active and self.is_superadmin and current_tenant() is None
        return self.is_tenant_admin or perm in self.effective_permissions()

    def has_perms(self, perm_list, obj=None):
        return all(self.has_perm(perm, obj) for perm in perm_list)

    def has_module_perms(self, app_label):
        if self.is_tenant_admin:
            return True
        prefix = f'{app_label}.'
        return any(code.startswith(prefix) for code in self.effective_permissions())

    @property
    def role(self):
        """Perfil do vínculo com o campus corrente."""
        membership = self.membership()
        return membership.role if membership else None

    @property
    def role_label(self):
        """Como a conta aparece no cabeçalho do campus corrente: administradora, o perfil, ou sem perfil."""
        membership = self.membership()
        if membership is not None and membership.is_tenant_admin:
            return 'Administrador do campus'
        return membership.role.name if membership and membership.role else 'Sem perfil'

    def member_tenants(self):
        """Campi ativos com que a conta tem vínculo ativo, pelo nome: os campi em que ela pode trabalhar."""
        with platform_scope('Troca de campus: campi da conta'):
            ids = list(Membership.all_tenants.filter(user=self, is_active=True).values_list('tenant_id', flat=True))
        return list(Tenant.objects.filter(pk__in=ids, is_active=True).order_by('name'))

    def is_shared_account(self):
        """Diz se a conta também tem vínculo com outro campus, além do corrente."""
        with platform_scope('Conferência de conta usada em outro campus'):
            return Membership.all_tenants.filter(user=self).exclude(tenant_id=require_tenant().pk).exists()

    def has_administrative_capability(self):
        return self.has_perms(ADMINISTRATIVE_CAPABILITY)

    def change_role(self, role, executor=None):
        if role is None:
            raise role_required_error()
        check_role_assignable(executor, role)
        check_account_manageable(executor, self, 'role')
        with administrative_continuity():
            membership = Membership.objects.select_for_update().get(user=self)
            previous = membership.role
            membership.role = role
            membership.save(update_fields=['role'])
            if previous is None or previous.pk != role.pk:
                self.end_sessions_if_changed_by_another(executor)
            AuditLog.objects.record_changes(
                catalog.USER,
                self.pk,
                {'role': previous.code if previous else None},
                {'role': role.code},
            )
            if previous is None or previous.pk != role.pk:
                announce(notifications.ROLE_CHANGED, user=self, role=role)
        self.forget_authorization()

    def update_details(self, executor, name, email, username=UNCHANGED):
        """Nome de usuário omitido fica como está; vazio, é excluído.

        A conta é da plataforma: os dados de uma conta que também tem vínculo com outro campus só são
        alterados por ela mesma ou pelo administrador da plataforma.
        """
        name = (name or '').strip()
        email = type(self).objects.normalize_email(email)
        with transaction.atomic():
            current = type(self).objects.select_for_update().get(pk=self.pk)
            if (
                email != current.email
                and current.is_superadmin
                and not (executor.is_active and executor.is_superadmin)
            ):
                raise SuperadminOnlyOperation()
            changes_username = username is not UNCHANGED and normalize_username(username) != current.username
            changes = name != current.name or email != current.email or changes_username
            if (
                changes and executor.pk != current.pk and not is_active_superadmin(executor)
                and current.is_shared_account()
            ):
                raise ValidationError(SHARED_ACCOUNT_MESSAGE, code='shared_account')
            if changes_username and executor.pk == current.pk and not executor.is_tenant_admin:
                raise InsufficientAuthority(OWN_USERNAME_MESSAGE, 'username')
            if email != current.email or changes_username:
                check_account_manageable(executor, current, 'email' if email != current.email else 'username')
            previous = (self.name, self.email, self.username)
            self.name, self.email = name, email
            if username is not UNCHANGED:
                self.username = username
            try:
                self.full_clean()
                self.save(update_fields=['name', 'email', 'username'])
                EmailAddress.objects.filter(user=self).exclude(email__iexact=self.email).delete()
                AuditLog.objects.record_changes(
                    catalog.USER,
                    self.pk,
                    {'name': previous[0], 'email': previous[1], 'username': previous[2]},
                    {'name': self.name, 'email': self.email, 'username': self.username},
                    metadata=teacher_link_change(previous[2], self.username),
                )
                if self.email != previous[1]:
                    self.end_sessions_if_changed_by_another(executor)
            except BaseException:
                self.name, self.email, self.username = previous
                raise

    def deactivate(self, executor=None):
        """Desativa o vínculo com o campus corrente: a conta continua entrando, mas sem acesso a este campus."""
        check_account_manageable(executor, self)
        self._set_membership_active(False)

    def reactivate(self, executor=None):
        check_account_manageable(executor, self)
        self._set_membership_active(True)

    def _set_membership_active(self, value):
        """Muda a situação do vínculo; só a desativação passa pela continuidade administrativa."""
        guard = transaction.atomic() if value else administrative_continuity()
        try:
            with guard:
                membership = Membership.objects.select_for_update().get(user=self)
                if membership.is_active == value:
                    return
                membership.is_active = value
                membership.save(update_fields=['is_active'])
                AuditLog.objects.record(catalog.ACTIVATE if value else catalog.DEACTIVATE, catalog.USER, resource_id=self.pk)
                if not value:
                    close_connections(self.pk)
        finally:
            self.forget_authorization()

    def set_tenant_admin(self, value, executor=None):
        """Torna a conta administradora do campus corrente, ou deixa de ser, criando o vínculo se faltar.

        Só o administrador do campus promove e rebaixa; sem perfil, o vínculo não pode deixar de ser de
        administrador, porque ficaria sem acesso definido.
        """
        if executor is not None and not executor.is_tenant_admin:
            raise InsufficientAuthority(TENANT_ADMIN_ACCOUNT_MESSAGE)
        try:
            with administrative_continuity():
                membership = Membership.objects.select_for_update().filter(user=self).first()
                previous = bool(membership and membership.is_tenant_admin)
                if previous == value:
                    return
                if membership is None:
                    Membership.objects.create(user=self, is_tenant_admin=True)
                elif not value and membership.role_id is None:
                    raise ValidationError(
                        {'role': 'Defina um perfil antes de retirar a administração do campus.'}, code='required',
                    )
                else:
                    membership.is_tenant_admin = value
                    membership.save(update_fields=['is_tenant_admin'])
                AuditLog.objects.record_changes(catalog.USER, self.pk, {'campus_admin': previous}, {'campus_admin': value})
        finally:
            self.forget_authorization()

    def set_superadmin(self, value):
        """Marca ou desmarca o administrador da plataforma; o acesso aos campi não muda."""
        with transaction.atomic():
            previous = self.is_superadmin
            self._apply(is_superadmin=value)
            AuditLog.objects.record_changes(
                catalog.USER, self.pk, {'superadmin': previous}, {'superadmin': value},
            )

    def set_account_active(self, value, executor):
        """Desativa ou reativa a conta em todos os campi, pelo painel da plataforma.

        A desativação encerra as sessões e as notificações em tempo real abertas em cada campus e é recusada
        se deixar algum campus sem capacidade administrativa. A própria conta não pode ser desativada.
        """
        if executor.pk == self.pk:
            raise ValidationError('A própria conta não pode ser desativada.', code='self_deactivation')
        if self.is_active == value:
            return
        with platform_scope('Desativação da conta: campi dos vínculos'):
            tenant_ids = list(Membership.all_tenants.filter(user=self).values_list('tenant_id', flat=True))
        with transaction.atomic():
            self._apply(is_active=value)
            if not value:
                for tenant in Tenant.objects.filter(pk__in=tenant_ids):
                    with tenant_context(tenant):
                        lock_tenant_memberships()
                        ensure_administrative_continuity()
                type(self).objects.filter(pk=self.pk).update(session_epoch=models.F('session_epoch') + 1)
                for tenant_id in tenant_ids:
                    close_connections(self.pk, tenant_id)
            AuditLog.objects.record(
                catalog.ACTIVATE if value else catalog.DEACTIVATE, catalog.USER, resource_id=self.pk,
                metadata={'alcance': 'todos os campi'},
            )

    def _apply(self, **values):
        previous = {field: getattr(self, field) for field in values}
        for field, value in values.items():
            setattr(self, field, value)
        try:
            self.save(update_fields=list(values))
        except BaseException:
            for field, value in previous.items():
                setattr(self, field, value)
            raise
        finally:
            self.forget_authorization()


class RoleManager(TenantManager):
    def create_role(self, code, name, description='', permissions=()):
        role = self.model(
            code=code or '',
            name=(name or '').strip(),
            description=description or '',
        )
        role.full_clean()
        granted = grantable_permissions(permissions)
        with transaction.atomic(using=self.db):
            role.save(using=self.db)
            RolePermission.objects.using(self.db).bulk_create(
                RolePermission(role=role, permission=permission) for permission in granted
            )
            AuditLog.objects.record(
                catalog.CREATE,
                catalog.ROLE,
                resource_id=role.pk,
                new_values={
                    'code': role.code,
                    'name': role.name,
                    'description': role.description,
                    'permissions': sorted(permission.code for permission in granted),
                },
            )
        return role


class Role(TenantAwareModel):
    code = models.CharField(
        'código',
        max_length=50,
        validators=[
            RegexValidator(
                ROLE_CODE_PATTERN,
                'Use letras maiúsculas sem acento, com palavras separadas por "_".',
            ),
        ],
    )
    name = models.CharField('nome', max_length=100)
    description = models.TextField('descrição', blank=True)
    permissions = models.ManyToManyField(
        'Permission',
        through='RolePermission',
        related_name='roles',
        verbose_name='permissões',
    )

    class Meta:
        verbose_name = 'perfil'
        verbose_name_plural = 'perfis'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(code__regex=ROLE_CODE_PATTERN),
                name='role_code_format',
                violation_error_message='Código de perfil fora do formato.',
            ),
            models.UniqueConstraint(
                fields=['tenant', 'code'], name='role_code_unique_per_tenant',
                violation_error_message='Já existe um perfil com este código.',
            ),
            models.UniqueConstraint(
                'tenant',
                Lower('name'),
                name='role_name_unique_ci',
                violation_error_message='Já existe um perfil com este nome.',
            ),
        ]

    def __str__(self):
        return self.name

    objects = RoleManager()

    def clean(self):
        super().clean()
        self.name = (self.name or '').strip()

    def update_details(self, name, description):
        previous = (self.name, self.description)
        self.name, self.description = (name or '').strip(), description or ''
        try:
            self.full_clean()
            self.save(update_fields=['name', 'description'])
            AuditLog.objects.record_changes(
                catalog.ROLE,
                self.pk,
                {'name': previous[0], 'description': previous[1]},
                {'name': self.name, 'description': self.description},
            )
        except BaseException:
            self.name, self.description = previous
            raise

    def set_permissions(self, permissions):
        granted = {permission.code: permission for permission in grantable_permissions(permissions)}
        with transaction.atomic():
            lock_tenant_memberships()
            Role.objects.select_for_update(no_key=True).filter(pk=self.pk).get()
            current = set(self.permissions.values_list('code', flat=True))
            removed = current - granted.keys()
            added = granted.keys() - current
            RolePermission.objects.filter(role=self, permission__code__in=removed).delete()
            RolePermission.objects.bulk_create(
                RolePermission(role=self, permission=granted[code]) for code in added
            )
            AuditLog.objects.record_changes(
                catalog.ROLE,
                self.pk,
                {'permissions': sorted(current)},
                {'permissions': sorted(granted)},
            )
            if removed & ADMINISTRATIVE_CAPABILITY:
                ensure_administrative_continuity()

    def delete_role(self):
        with transaction.atomic():
            role = Role.objects.select_for_update().get(pk=self.pk)
            count = role.memberships.count()
            if count:
                raise RoleInUse(count)
            AuditLog.objects.record(
                catalog.DELETE,
                catalog.ROLE,
                resource_id=role.pk,
                old_values={'code': role.code, 'name': role.name, 'description': role.description},
            )
            role.delete()


class Permission(models.Model):
    code = models.CharField(
        'código',
        max_length=100,
        unique=True,
        validators=[
            RegexValidator(PERMISSION_CODE_PATTERN, 'Use o formato RECURSO.ACAO.'),
        ],
    )
    description = models.CharField('descrição', max_length=255)

    class Meta:
        verbose_name = 'permissão'
        verbose_name_plural = 'permissões'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(code__regex=PERMISSION_CODE_PATTERN),
                name='permission_code_format',
                violation_error_message='Código de permissão fora do formato RECURSO.ACAO.',
            ),
        ]

    def __str__(self):
        return self.code

    @property
    def resource(self):
        return self.code.partition('.')[0]

    @property
    def resource_label(self):
        """Nome do recurso para a interface, com o próprio código quando não há nome."""
        return RESOURCE_LABELS.get(self.resource, self.resource)

    @property
    def action(self):
        return self.code.partition('.')[2]


class MembershipQuerySet(TenantQuerySet):
    def with_administrative_capability(self):
        """Vínculos ativos, de contas ativas, de administrador do campus ou com toda a gestão de usuários."""
        return (
            self.filter(is_active=True, user__is_active=True)
            .annotate(
                administrative_permission_count=models.Count(
                    'role__permissions',
                    filter=models.Q(role__permissions__code__in=ADMINISTRATIVE_CAPABILITY),
                    distinct=True,
                ),
            )
            .filter(
                models.Q(is_tenant_admin=True)
                | models.Q(administrative_permission_count=len(ADMINISTRATIVE_CAPABILITY)),
            )
        )


class Membership(TenantAwareModel):
    """Vínculo da conta com um campus: o perfil, a administração e a situação da conta naquele campus.

    Um por conta e campus; desativar e reativar mudam a mesma linha. Sem perfil, só o vínculo de administrador
    do campus, que tem todas as permissões nele, como o superadmin tinha antes dos campi.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='memberships', verbose_name='usuário')
    role = models.ForeignKey(
        Role, on_delete=models.PROTECT, null=True, blank=True, related_name='memberships', verbose_name='perfil',
    )
    is_tenant_admin = models.BooleanField('administrador do campus', default=False)
    is_active = models.BooleanField('ativo', default=True)
    created_at = models.DateTimeField('criado em', auto_now_add=True)

    objects = TenantManager.from_queryset(MembershipQuerySet)()

    class Meta:
        verbose_name = 'vínculo com o campus'
        verbose_name_plural = 'vínculos com os campi'
        constraints = [
            models.UniqueConstraint(
                fields=['tenant', 'user'],
                name='membership_user_tenant_unique',
                violation_error_message='O usuário já tem vínculo com este campus.',
            ),
            models.CheckConstraint(
                condition=models.Q(role__isnull=False) | models.Q(is_tenant_admin=True),
                name='membership_role_or_admin',
                violation_error_message='Informe o perfil.',
            ),
        ]

    def __str__(self):
        return f'{self.user} → {self.tenant_id}'


class RolePermission(TenantAwareModel):
    role = models.ForeignKey(
        Role,
        on_delete=models.CASCADE,
        related_name='role_permissions',
        verbose_name='perfil',
    )
    permission = models.ForeignKey(
        Permission,
        on_delete=models.CASCADE,
        related_name='role_permissions',
        verbose_name='permissão',
    )

    class Meta:
        verbose_name = 'permissão do perfil'
        verbose_name_plural = 'permissões dos perfis'
        constraints = [
            models.UniqueConstraint(
                fields=['role', 'permission'],
                name='role_permission_unique',
            ),
        ]

    def __str__(self):
        return f'{self.role} → {self.permission}'
