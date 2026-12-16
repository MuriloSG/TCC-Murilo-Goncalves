"""Registro centralizado das ações, gravado na transação de quem chama."""

from django.conf import settings
from django.db import models

from audit import catalog
from audit.context import current_actor
from tenancy.context import current_tenant, platform_scope_reason
from tenancy.expressions import CurrentTenantId

SENSITIVE_PARTS = ('senha', 'password', 'token', 'secret', 'chave', 'hash', 'key')

USER_AGENT_MAX_LENGTH = 255
RESOURCE_ID_MAX_LENGTH = 64


class AuditLogProtected(Exception):
    """Recusa de alteração ou de exclusão de um registro de auditoria."""

    def __init__(self):
        super().__init__('Registros de auditoria não podem ser alterados nem excluídos.')


class UnknownAuditCode(Exception):
    """Recusa de um código de ação ou de módulo fora do catálogo."""

    def __init__(self, kind, code):
        super().__init__(f'Código de {kind} fora do catálogo de auditoria: {code}.')


def sanitize(values):
    """Remove campos de senha, token ou segredo, como rede de proteção do ponto único de gravação."""
    return {
        name: value
        for name, value in (values or {}).items()
        if not any(part in str(name).lower() for part in SENSITIVE_PARTS)
    }


def describe(value):
    """Valor de um campo do registro como texto, para a tela de detalhe."""
    if value is None or value == '':
        return 'Sem valor'
    if isinstance(value, bool):
        return 'Sim' if value else 'Não'
    if isinstance(value, (list, tuple)):
        return ', '.join(str(item) for item in value) if value else 'Sem valor'
    return str(value)


class AuditLogQuerySet(models.QuerySet):
    def update(self, **values):
        raise AuditLogProtected()

    def delete(self):
        raise AuditLogProtected()

    def search(self, user=None, action='', resource='', origin='', resource_id='', start=None, end=None):
        """Aplica os filtros da consulta, descartando os critérios vazios ou desconhecidos."""
        queryset = self
        if user is not None:
            queryset = queryset.filter(user=user)
        if action in catalog.ACTION_LABELS:
            queryset = queryset.filter(action=action)
        if resource in catalog.RESOURCE_LABELS:
            queryset = queryset.filter(resource=resource)
        if origin in catalog.ORIGIN_LABELS:
            queryset = queryset.filter(origin=origin)
        if resource_id:
            queryset = queryset.filter(resource_id=resource_id)
        if start is not None:
            queryset = queryset.filter(created_at__date__gte=start)
        if end is not None:
            queryset = queryset.filter(created_at__date__lte=end)
        return queryset


def audit_enabled():
    """Lê a configuração geral do campus na hora; fora de campus, a auditoria da plataforma está sempre ligada.

    Importa aqui porque as configurações também gravam auditoria.
    """
    from system_settings.models import SystemSetting

    if current_tenant() is None:
        return True
    return SystemSetting.objects.general().audit_enabled


class AuditLogManager(models.Manager.from_queryset(AuditLogQuerySet)):
    """Registros do campus corrente; todos os registros, inclusive os da plataforma, só em `platform_scope`.

    Sem campus e fora de `platform_scope`, a consulta lança `TenantContextMissing`, como nos models de campus.
    """

    def get_queryset(self):
        queryset = super().get_queryset()
        if current_tenant() is None and platform_scope_reason() is not None:
            return queryset
        return queryset.filter(tenant_id=CurrentTenantId())

    def record(self, action, resource, resource_id=None, old_values=None, new_values=None, metadata=None):
        """Grava a ação com o ator do contexto e devolve o registro, ou None com a auditoria desligada."""
        if action not in catalog.ACTION_LABELS:
            raise UnknownAuditCode('ação', action)
        if resource not in catalog.RESOURCE_LABELS:
            raise UnknownAuditCode('módulo', resource)
        if not audit_enabled():
            return None
        actor = current_actor()
        user = actor.user if getattr(actor.user, 'pk', None) else None
        return self.create(
            tenant=current_tenant(),
            user=user,
            action=action,
            resource=resource,
            resource_id='' if resource_id is None else str(resource_id)[:RESOURCE_ID_MAX_LENGTH],
            old_values=sanitize(old_values),
            new_values=sanitize(new_values),
            metadata=sanitize(metadata),
            origin=actor.origin,
            ip_address=actor.ip_address,
            user_agent=(actor.user_agent or '')[:USER_AGENT_MAX_LENGTH],
        )

    def record_changes(self, resource, resource_id, previous, current, metadata=None):
        """Registra a alteração só com os campos que mudaram, e nada quando nada mudou."""
        changed = {field: value for field, value in current.items() if previous.get(field) != value}
        if not changed:
            return None
        return self.record(
            catalog.UPDATE,
            resource,
            resource_id=resource_id,
            old_values={field: previous.get(field) for field in changed},
            new_values=changed,
            metadata=metadata,
        )


class AuditLog(models.Model):
    """Ação registrada: quem fez, o que fez, sobre o quê, quando e de onde.

    Sem campus, o registro é da plataforma, como o cadastro do superadmin pela linha de comando.
    """

    tenant = models.ForeignKey(
        'tenancy.Tenant', on_delete=models.PROTECT, related_name='+', null=True, blank=True, editable=False,
        verbose_name='campus',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='+',
        null=True,
        blank=True,
        verbose_name='usuário',
    )
    action = models.CharField('ação', max_length=30)
    resource = models.CharField('módulo', max_length=30)
    resource_id = models.CharField('identificador do registro', max_length=RESOURCE_ID_MAX_LENGTH, blank=True)
    old_values = models.JSONField('valores anteriores', default=dict, blank=True)
    new_values = models.JSONField('valores posteriores', default=dict, blank=True)
    metadata = models.JSONField('informações adicionais', default=dict, blank=True)
    origin = models.CharField('origem', max_length=15, default=catalog.SYSTEM)
    ip_address = models.GenericIPAddressField('endereço IP', null=True, blank=True)
    user_agent = models.CharField('cliente', max_length=USER_AGENT_MAX_LENGTH, blank=True)
    created_at = models.DateTimeField('registrado em', auto_now_add=True)

    objects = AuditLogManager()

    class Meta:
        verbose_name = 'registro de auditoria'
        verbose_name_plural = 'registros de auditoria'
        ordering = ['-created_at', '-pk']
        indexes = [
            models.Index(fields=['-created_at'], name='audit_log_created_idx'),
            models.Index(fields=['user', '-created_at'], name='audit_log_user_idx'),
            models.Index(fields=['action', '-created_at'], name='audit_log_action_idx'),
            models.Index(fields=['resource', 'resource_id'], name='audit_log_resource_idx'),
        ]

    def __str__(self):
        return f'{self.action} {self.resource} {self.resource_id}'.strip()

    def save(self, *args, **values):
        """Só aceita a inserção: um registro gravado nunca muda."""
        if self.pk is not None:
            raise AuditLogProtected()
        super().save(*args, **values)

    def delete(self, *args, **values):
        raise AuditLogProtected()

    @property
    def action_label(self):
        return catalog.label(catalog.ACTION_LABELS, self.action)

    @property
    def resource_label(self):
        return catalog.label(catalog.RESOURCE_LABELS, self.resource)

    @property
    def origin_label(self):
        return catalog.label(catalog.ORIGIN_LABELS, self.origin)

    def changes(self):
        """Campos alterados, com o rótulo, o valor anterior e o posterior."""
        fields = list(self.new_values) + [field for field in self.old_values if field not in self.new_values]
        return [
            {
                'label': catalog.label(catalog.FIELD_LABELS, field),
                'before': describe(self.old_values.get(field)),
                'after': describe(self.new_values.get(field)),
            }
            for field in fields
        ]

    def details(self):
        """Informações adicionais da operação, com o rótulo e o valor."""
        return [
            {'label': catalog.label(catalog.FIELD_LABELS, field), 'value': describe(value)}
            for field, value in self.metadata.items()
        ]
