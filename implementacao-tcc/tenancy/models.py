"""Campus atendido pela plataforma e a base dos models que pertencem a um campus."""

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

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
    a mesma base em desenvolvimento, homologação e produção.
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
