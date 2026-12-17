"""Configurações do sistema: as gerais, uma por campus, e o servidor de e-mail, único da plataforma."""

import base64
import hashlib
from datetime import timedelta
from dataclasses import dataclass, fields
from email.utils import formataddr, parseaddr

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import get_connection
from django.core.validators import validate_email
from django.db import models, transaction

from audit import catalog
from audit.models import AuditLog
from tenancy.context import current_tenant, require_tenant

UNREADABLE_PASSWORD_MESSAGE = 'A senha gravada não pode ser lida com a chave atual. Informe a senha de novo.'


def cipher():
    """Fernet com a chave de DJANGO_CREDENTIALS_KEY, levada a 32 bytes pelo SHA-256."""
    digest = hashlib.sha256(settings.CREDENTIALS_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(secret):
    return cipher().encrypt(secret.encode()).decode()


def decrypt(token):
    """Decifra a senha; um token que a chave atual não abre torna a configuração inválida."""
    try:
        return cipher().decrypt(token.encode()).decode()
    except InvalidToken:
        raise ValidationError({'password': UNREADABLE_PASSWORD_MESSAGE}) from None


class Security(models.TextChoices):
    STARTTLS = 'STARTTLS', 'STARTTLS'
    SSL = 'SSL', 'SSL/TLS'
    NONE = 'NENHUMA', 'Nenhuma'


@dataclass(frozen=True)
class SmtpSettings:
    """Senha decifrada só em memória, fora do `repr` para não chegar a um log."""

    host: str
    port: int
    security: str
    username: str
    password: str
    from_email: str

    def __repr__(self):
        return f'SmtpSettings(host={self.host!r}, port={self.port!r}, username={self.username!r})'

    @classmethod
    def from_value(cls, value):
        """Converte o valor gravado, decifrando a senha, e valida o resultado."""
        names = {field.name for field in fields(cls)}
        if not isinstance(value, dict) or set(value) != names:
            raise ValidationError('A configuração do servidor de e-mail não segue o esquema esperado.')
        token = value['password']
        smtp = cls(**(value | {'password': decrypt(token) if token else ''}))
        smtp.validate()
        return smtp

    def to_value(self):
        """Valor a gravar, com a senha cifrada."""
        return {
            'host': self.host,
            'port': self.port,
            'security': self.security,
            'username': self.username,
            'password': encrypt(self.password) if self.password else '',
            'from_email': self.from_email,
        }

    def validate(self):
        errors = {}
        if not isinstance(self.host, str) or not self.host.strip():
            errors['host'] = 'Informe o servidor de e-mail.'
        if not isinstance(self.port, int) or isinstance(self.port, bool) or not 1 <= self.port <= 65535:
            errors['port'] = 'Informe uma porta entre 1 e 65535.'
        if self.security not in Security.values:
            errors['security'] = 'Escolha a segurança da conexão.'
        try:
            validate_email(parseaddr(self.from_email)[1])
        except (ValidationError, TypeError):
            errors['from_email'] = 'Informe o remetente com um e-mail válido, como IFAgenda <agenda@ifnmg.edu.br>.'
        if self.username and not self.password:
            errors['password'] = 'Informe a senha do usuário.'
        elif self.password and not self.username:
            errors['username'] = 'Informe o usuário da senha.'
        elif self.username and self.security == Security.NONE:
            errors['security'] = 'Use STARTTLS ou SSL/TLS para enviar usuário e senha.'
        if errors:
            raise ValidationError(errors)

    def connection(self):
        """Conexão do backend configurado no ambiente com as credenciais daqui."""
        return get_connection(
            host=self.host,
            port=self.port,
            username=self.username,
            password=self.password,
            use_tls=self.security == Security.STARTTLS,
            use_ssl=self.security == Security.SSL,
            timeout=settings.EMAIL_TIMEOUT,
        )

    def prepare(self, message, connection):
        """Põe na mensagem o remetente e a conexão do lote; o campus do envio pode trocar o nome do remetente."""
        message.from_email = self.from_email
        tenant = current_tenant()
        if tenant is not None and tenant.sender_name:
            message.from_email = formataddr((tenant.sender_name, parseaddr(self.from_email)[1]))
        message.connection = connection
        return message

    def audit_values(self, password_changed):
        """Campos para a auditoria; a chave evita "senha", que o `sanitize` descartaria."""
        return {
            'servidor': self.host,
            'porta': self.port,
            'seguranca': self.security,
            'usuario': self.username,
            'remetente': self.from_email,
            'credencial': 'alterada' if password_changed else 'mantida',
        }


PASSWORD_FOR_NEW_DESTINATION_MESSAGE = (
    'Informe a senha de novo: o servidor, a porta, a segurança ou o usuário mudou, '
    'e a senha gravada só é mantida para o mesmo destino.'
)


def same_destination(value, host, port, security, username):
    """Diz se a senha gravada continuaria indo ao mesmo servidor, porta, segurança e usuário."""
    return (
        value.get('host') == (host or '').strip()
        and value.get('port') == port
        and value.get('security') == security
        and value.get('username') == username
    )


CANCEL_DEADLINE_MAX_HOURS = 168


def hours_text(hours):
    return '1 hora' if hours == 1 else f'{hours} horas'


@dataclass(frozen=True)
class GeneralSettings:
    """Regras gerais de funcionamento; cada campo novo entra com um padrão, para valer sem gravação."""

    manual_approval: bool = True
    cancel_deadline_hours: int = 1
    audit_enabled: bool = True

    LABELS = {
        'manual_approval': 'aprovacao_manual',
        'cancel_deadline_hours': 'prazo_cancelamento_horas',
        'audit_enabled': 'auditoria_ativa',
    }

    @classmethod
    def from_value(cls, value):
        defaults = cls()
        data = {field.name: (value or {}).get(field.name, getattr(defaults, field.name)) for field in fields(cls)}
        for name in ('manual_approval', 'audit_enabled'):
            if not isinstance(data[name], bool):
                raise ValidationError(f'O valor de {name} precisa ser verdadeiro ou falso.')
        hours = data['cancel_deadline_hours']
        if isinstance(hours, bool) or not isinstance(hours, int) or not 0 <= hours <= CANCEL_DEADLINE_MAX_HOURS:
            raise ValidationError(
                {'cancel_deadline_hours': f'Informe um prazo entre 0 e {CANCEL_DEADLINE_MAX_HOURS} horas.'},
            )
        return cls(**data)

    def to_value(self):
        return {field.name: getattr(self, field.name) for field in fields(self)}

    def audit_values(self):
        return {self.LABELS[name]: item for name, item in self.to_value().items()}

    @property
    def cancel_deadline(self):
        return timedelta(hours=self.cancel_deadline_hours)

    def cancel_deadline_message(self):
        if not self.cancel_deadline_hours:
            return 'O agendamento só pode ser cancelado antes do início.'
        return f'O agendamento só pode ser cancelado até {hours_text(self.cancel_deadline_hours)} antes do início.'


class SystemSettingQuerySet(models.QuerySet):
    def smtp_setting(self):
        return self.filter(kind=SystemSetting.Kind.SMTP, tenant__isnull=True)

    def general_setting(self):
        """Configurações gerais do campus corrente; sem campus, `TenantContextMissing`."""
        return self.filter(kind=SystemSetting.Kind.GENERAL, tenant=require_tenant())

    def smtp(self):
        """Configuração SMTP pronta, ou None; lança ValidationError se a gravada for inválida."""
        setting = self.smtp_setting().first()
        return None if setting is None else SmtpSettings.from_value(setting.value)

    def general(self):
        """Configurações gerais gravadas, ou os padrões quando ainda não foram salvas."""
        setting = self.general_setting().first()
        return GeneralSettings.from_value(setting.value if setting else {})

    def save_general(self, **data):
        """Grava as configurações gerais, com auditoria do valor anterior e do novo."""
        with transaction.atomic(using=self.db):
            setting = self.general_setting().select_for_update().first()
            previous = GeneralSettings.from_value(setting.value if setting else {})
            general = GeneralSettings.from_value(previous.to_value() | data)
            created = setting is None
            if created:
                setting = self.model(kind=SystemSetting.Kind.GENERAL, tenant=require_tenant())
            setting.value = general.to_value()
            setting.save(using=self.db)
            AuditLog.objects.record(
                catalog.CREATE if created else catalog.UPDATE,
                catalog.SETTINGS,
                resource_id=setting.kind,
                old_values=previous.audit_values(),
                new_values=general.audit_values(),
            )
        return general

    def save_smtp(self, *, host, port, security, username, password, from_email):
        """Senha em branco mantém a gravada; sem usuário, a senha é apagada."""
        with transaction.atomic(using=self.db):
            setting = self.smtp_setting().select_for_update().first()
            username = (username or '').strip()
            current = ''
            if setting is not None and username and not password and setting.value.get('password'):
                if not same_destination(setting.value, host, port, security, username):
                    raise ValidationError({'password': PASSWORD_FOR_NEW_DESTINATION_MESSAGE})
                current = decrypt(setting.value['password'])
            smtp = SmtpSettings(
                host=(host or '').strip(),
                port=port,
                security=security,
                username=username,
                password=(password or current) if username else '',
                from_email=(from_email or '').strip(),
            )
            smtp.validate()
            created = setting is None
            if created:
                setting = self.model(kind=SystemSetting.Kind.SMTP)
            setting.value = smtp.to_value()
            setting.save(using=self.db)
            AuditLog.objects.record(
                catalog.CREATE if created else catalog.UPDATE,
                catalog.SETTINGS,
                resource_id=setting.kind,
                new_values=smtp.audit_values(password_changed=bool(password)),
            )
        return setting

    def clear_smtp(self):
        """Exclui a configuração SMTP, com auditoria; os envios pendentes ficam retidos."""
        with transaction.atomic(using=self.db):
            setting = self.smtp_setting().select_for_update().get()
            AuditLog.objects.record(
                catalog.DELETE,
                catalog.SETTINGS,
                resource_id=setting.kind,
                old_values={
                    'servidor': setting.value.get('host'),
                    'porta': setting.value.get('port'),
                    'seguranca': setting.value.get('security'),
                    'usuario': setting.value.get('username'),
                    'remetente': setting.value.get('from_email'),
                },
            )
            setting.delete()


class SystemSetting(models.Model):
    """Uma configuração por tipo e campus, com o valor no esquema do tipo.

    As gerais são do campus; o servidor de e-mail é da plataforma e não tem campus. As consultas escolhem
    o campus explicitamente, por isso o model não é filtrado pelo manager.
    """

    class Kind(models.TextChoices):
        SMTP = 'smtp', 'servidor de e-mail'
        GENERAL = 'geral', 'configurações gerais'

    tenant = models.ForeignKey(
        'tenancy.Tenant', on_delete=models.PROTECT, related_name='+', null=True, blank=True, editable=False,
        verbose_name='campus',
    )
    kind = models.CharField('tipo', max_length=30, choices=Kind.choices)
    value = models.JSONField('valor', default=dict)
    created_at = models.DateTimeField('criado em', auto_now_add=True)
    updated_at = models.DateTimeField('alterado em', auto_now=True)

    objects = SystemSettingQuerySet.as_manager()

    class Meta:
        verbose_name = 'configuração do sistema'
        verbose_name_plural = 'configurações do sistema'
        constraints = [
            models.UniqueConstraint(fields=['tenant', 'kind'], nulls_distinct=False, name='system_setting_unique'),
            models.CheckConstraint(
                condition=(
                    models.Q(kind='geral', tenant__isnull=False) | models.Q(kind='smtp', tenant__isnull=True)
                ),
                name='system_setting_tenant_by_kind',
            ),
        ]

    def __str__(self):
        return self.get_kind_display()

    def clean(self):
        SCHEMAS[self.kind].from_value(self.value)


SCHEMAS = {SystemSetting.Kind.SMTP: SmtpSettings, SystemSetting.Kind.GENERAL: GeneralSettings}
