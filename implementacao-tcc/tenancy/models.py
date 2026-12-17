"""Campus atendido pela plataforma e a base dos models que pertencem a um campus."""

import time

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from tenancy.context import current_tenant
from tenancy.exceptions import CrossTenantWrite
from tenancy.hosts import forget_tenant
from tenancy.managers import TenantManager, UnscopedManager
from tenancy.writes import assign_tenant, check_references

TENANT_SLUG_PATTERN = r'^[a-z][a-z0-9-]{1,38}[a-z0-9]$'
TENANT_SLUG_MESSAGE = (
    'Use de 3 a 40 letras minúsculas sem acento, números e hífens isolados, '
    'começando por letra e sem hífen no fim.'
)
RESERVED_SLUGS = frozenset({
    'admin', 'ajuda', 'api', 'app', 'assets', 'docs', 'ftp', 'mail', 'media', 'smtp', 'static', 'status',
    'suporte', 'www', 'ws',
})


def validate_tenant_slug(value):
    """Recusa o slug que não serve de rótulo de subdomínio ou que a plataforma reserva."""
    if '--' in (value or ''):
        raise ValidationError(TENANT_SLUG_MESSAGE, code='invalid_slug')
    if value in RESERVED_SLUGS:
        raise ValidationError('Este endereço é reservado pela plataforma. Use outro.', code='reserved_slug')


def without_tenant(exclude):
    return None if exclude is None else set(exclude) - {'tenant'}


class Tenant(models.Model):
    """Campus atendido pela plataforma; o slug é o rótulo do subdomínio.

    O endereço completo não é gravado: ele sai do slug e do domínio base da instalação, o que permite usar
    a mesma base em desenvolvimento, homologação e produção. O logotipo fica no banco, em PNG já validado,
    e a versão muda a cada troca para que o endereço dele mude junto e o navegador não use a cópia antiga.
    """

    name = models.CharField('nome', max_length=150)
    short_name = models.CharField('sigla', max_length=30)
    slug = models.CharField(
        'endereço',
        max_length=40,
        unique=True,
        validators=[RegexValidator(TENANT_SLUG_PATTERN, TENANT_SLUG_MESSAGE), validate_tenant_slug],
        error_messages={'unique': 'Já existe um campus com este endereço.'},
    )
    is_active = models.BooleanField('ativo', default=True)
    sender_name = models.CharField(
        'nome do remetente', max_length=100, blank=True,
        help_text='Nome que aparece como remetente dos e-mails do campus. Vazio, vale o remetente da plataforma.',
    )
    logo = models.BinaryField('logotipo', null=True, blank=True, editable=False)
    logo_version = models.PositiveIntegerField('versão do logotipo', default=0, editable=False)
    created_at = models.DateTimeField('criado em', auto_now_add=True)
    deactivated_at = models.DateTimeField('desativado em', null=True, blank=True)

    class Meta:
        verbose_name = 'campus'
        verbose_name_plural = 'campi'
        ordering = ['name']
        constraints = [
            models.CheckConstraint(
                condition=Q(slug__regex=TENANT_SLUG_PATTERN) & ~Q(slug__contains='--'),
                name='tenant_slug_format',
                violation_error_message=TENANT_SLUG_MESSAGE,
            ),
        ]

    def __str__(self):
        return self.name

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._stored_slug = instance.__dict__.get('slug')
        return instance

    def save(self, *args, **kwargs):
        """Grava e tira do cache dos hosts o slug atual e o anterior."""
        super().save(*args, **kwargs)
        forget_tenant(self.slug, getattr(self, '_stored_slug', None))
        self._stored_slug = self.slug

    def delete(self, *args, **kwargs):
        forget_tenant(self.slug, getattr(self, '_stored_slug', None))
        return super().delete(*args, **kwargs)

    def update_identity(self, *, name, short_name, sender_name, logo=None, remove_logo=False):
        """Grava o nome, a sigla, o remetente e o logotipo do campus, com auditoria.

        O endereço e a situação ficam com a plataforma. A versão do logotipo nunca se repete, para que um
        logotipo novo não seja confundido com o antigo guardado pelo navegador; sem logotipo, ela é 0.
        A auditoria é importada aqui porque ela depende dos campi.
        """
        from audit import catalog
        from audit.models import AuditLog

        previous = {'nome': self.name, 'sigla': self.short_name, 'remetente': self.sender_name}
        self.name, self.short_name, self.sender_name = name.strip(), short_name.strip(), sender_name.strip()
        fields = ['name', 'short_name', 'sender_name']
        logo_change = None
        if logo is not None:
            self.logo, self.logo_version, logo_change = logo, max(int(time.time()), self.logo_version + 1), 'enviado'
        elif remove_logo and self.logo_version:
            self.logo, self.logo_version, logo_change = None, 0, 'removido'
        if logo_change:
            fields += ['logo', 'logo_version']
        self.full_clean(exclude=['slug'], validate_unique=False, validate_constraints=False)
        current = {'nome': self.name, 'sigla': self.short_name, 'remetente': self.sender_name}
        with transaction.atomic():
            self.save(update_fields=fields)
            AuditLog.objects.record(
                catalog.UPDATE, catalog.TENANT, resource_id=self.pk,
                old_values=previous, new_values=current,
                metadata={'logotipo': logo_change} if logo_change else None,
            )

    def set_active(self, value):
        """Ativa ou desativa o campus pela plataforma, com auditoria; desativar não apaga nada e é reversível.

        Desativado, o endereço do campus responde 404 e as filas dele esperam a reativação.
        """
        from audit import catalog
        from audit.models import AuditLog

        if self.is_active == value:
            return
        self.is_active = value
        self.deactivated_at = None if value else timezone.now()
        with transaction.atomic():
            self.save(update_fields=['is_active', 'deactivated_at'])
            AuditLog.objects.record(catalog.ACTIVATE if value else catalog.DEACTIVATE, catalog.TENANT, resource_id=self.pk)


class TenantAwareModel(models.Model):
    """Base abstrata dos models que pertencem a um campus.

    O campus é preenchido pelo contexto, não aparece em formulários e não muda depois de gravado. O
    `save()` recusa gravar fora do campus corrente e apontar para registro de outro campus; as escritas em
    massa fazem o mesmo pelo `TenantQuerySet`. `objects` é o primeiro manager e, por isso, o padrão.
    """

    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name='+', editable=False, verbose_name='campus',
    )

    objects = TenantManager()
    all_tenants = UnscopedManager()

    class Meta:
        abstract = True

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._stored_tenant_id = instance.__dict__.get('tenant_id')
        return instance

    def clean_fields(self, exclude=None):
        """Preenche o campus antes da validação, que confere unicidades que incluem o campus.

        O campus fica fora da validação dos campos: vem do contexto e é conferido no `save()`, e validá-lo
        custaria uma consulta por registro.
        """
        if self.tenant_id is None and current_tenant() is not None:
            self.tenant = current_tenant()
        super().clean_fields({*(exclude or ()), 'tenant'})

    def validate_unique(self, exclude=None):
        """Confere as unicidades com o campus, que o formulário exclui por não ser um campo dele."""
        super().validate_unique(without_tenant(exclude))

    def validate_constraints(self, exclude=None):
        """Confere as restrições com o campus e põe a unicidade `(campus, campo)` no erro do campo.

        Sem isso, a unicidade de dois campos iria para os erros gerais do formulário, e não para o campo
        que o usuário preencheu, como acontecia com o `unique=True` antes do campus.
        """
        exclude = without_tenant(exclude)
        errors = {}
        for constraint in self._meta.constraints:
            try:
                constraint.validate(type(self), self, exclude=exclude, using=self._state.db or 'default')
            except ValidationError as error:
                fields = getattr(constraint, 'fields', ())
                if len(fields) == 2 and fields[0] == 'tenant':
                    errors.setdefault(fields[1], []).extend(error.error_list)
                else:
                    errors = error.update_error_dict(errors)
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        stored = getattr(self, '_stored_tenant_id', None)
        if stored is not None and self.tenant_id != stored:
            raise CrossTenantWrite()
        assign_tenant(self)
        check_references([self])
        super().save(*args, **kwargs)
        self._stored_tenant_id = self.tenant_id
