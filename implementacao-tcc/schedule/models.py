"""Entidades do ensalamento; não há restrição de espaço e horário porque existem aulas compartilhadas."""

from copy import copy
from dataclasses import dataclass, field
from datetime import timedelta

from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.core.validators import RegexValidator
from django.conf import settings
from django.db import IntegrityError, models, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.formats import date_format

from accounts import permissions

from audit import catalog
from audit.models import AuditLog
from schedule import public_cache
from schedule.utils import normalize_name
from tenancy.managers import TenantManager, TenantQuerySet
from tenancy.models import TenantAwareModel

SEMESTER_CODE_PATTERN = r'^\d{4}/[12]$'
SEMESTER_CODE_MESSAGE = 'Informe o semestre no formato 2026/1.'
NAME_REQUIRED_MESSAGE = 'Informe o nome.'
PERIOD_MAX_DAYS = 366


class Weekday(models.TextChoices):
    MONDAY = 'SEGUNDA', 'Segunda-feira'
    TUESDAY = 'TERCA', 'Terça-feira'
    WEDNESDAY = 'QUARTA', 'Quarta-feira'
    THURSDAY = 'QUINTA', 'Quinta-feira'
    FRIDAY = 'SEXTA', 'Sexta-feira'


class Stage(models.TextChoices):
    UNDERGRADUATE = 'GRADUACAO', 'Graduação'
    SECONDARY = 'ENSINO_MEDIO', 'Ensino médio'


class Origin(models.TextChoices):
    IMPORTED = 'IMPORTADA', 'Importada'
    MANUAL = 'MANUAL', 'Manual'


def iso(day):
    return day.isoformat() if day else None


def taken_message(verbose_name):
    return f'Já existe {verbose_name} com este nome.'


class NamedManager(TenantManager):
    """Manager dos registros identificados pelo nome, sem diferenciar a caixa."""

    def resolve(self, name, **defaults):
        """Devolve o registro deste nome, criando-o quando não existir."""
        normalized = normalize_name(name)
        if normalized is None:
            raise ValidationError({'name': ValidationError(NAME_REQUIRED_MESSAGE, code='required')})
        with transaction.atomic():
            existing = self.filter(name__iexact=normalized).first()
            if existing is not None:
                return existing, False
            record = self.model(name=normalized, **defaults)
            record.full_clean()
            record.save()
            return record, True


class NamedRecord(TenantAwareModel):
    """A unicidade sem caixa é conferida no `clean()`, porque o nome é gravado como foi lido."""

    name = models.CharField('nome', max_length=200)

    objects = NamedManager()

    class Meta:
        abstract = True
        ordering = ['name']

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        self.name = normalize_name(self.name)
        if self.name is None:
            raise ValidationError({'name': ValidationError(NAME_REQUIRED_MESSAGE, code='required')})
        taken = type(self).objects.filter(name__iexact=self.name)
        if self.pk is not None:
            taken = taken.exclude(pk=self.pk)
        if taken.exists():
            message = taken_message(type(self)._meta.verbose_name)
            raise ValidationError({'name': ValidationError(message, code='name_taken')})


class SemesterManager(TenantManager):
    def resolve(self, code):
        """Devolve o semestre deste código, criando-o quando não existir."""
        normalized = (code or '').strip()
        with transaction.atomic():
            existing = self.filter(code=normalized).first()
            if existing is not None:
                return existing, False
            semester = self.model(code=normalized)
            semester.full_clean()
            semester.save()
            return semester, True

    def check_period(self, code, start_date, end_date):
        """Confere as datas do período do envio; em branco, só servem a semestre que já tem período."""
        existing = self.filter(code=(code or '').strip()).first()
        if start_date is None and end_date is None:
            if existing is None or not existing.has_period:
                raise ValidationError({
                    'start_date': ValidationError(PERIOD_REQUIRED_MESSAGE, code='required'),
                    'end_date': ValidationError(PERIOD_REQUIRED_MESSAGE, code='required'),
                })
            return
        candidate = copy(existing) if existing is not None else self.model(code=(code or '').strip())
        candidate.start_date, candidate.end_date = start_date, end_date
        candidate.clean()


    def register(self, code, start_date, end_date, copy_from=None, copy_lessons=False, executor=None):
        """Cadastra pela tela de Semestres o semestre com período, copiando as faixas e, se pedido, as aulas de outro."""
        with transaction.atomic():
            semester = self.model(code=(code or '').strip(), start_date=start_date, end_date=end_date)
            require_period(semester)
            semester.full_clean()
            semester.save()
            if copy_from is not None:
                semester.replace_slots(copy_from.slot_list())
            AuditLog.objects.record(catalog.CREATE, catalog.SEMESTER, resource_id=semester.pk, new_values=semester.snapshot())
            semester.copy_result = semester.copy_lessons_from(copy_from, executor) if copy_from and copy_lessons else None
            return semester

    def default_source(self):
        """Origem sugerida da cópia: o próximo semestre a criar repete a metade do ano de dois semestres atrás.

        Depois de 2027/1 vem 2027/2, que se parece mais com 2026/2; sem ele, vale o mais recente com faixas.
        """
        sources = list(self.with_slots())
        latest = self.order_by('-code').first()
        if not sources or latest is None:
            return None
        next_half = '2' if latest.code.endswith('/1') else '1'
        same_half = [semester for semester in sources if semester.code.endswith(f'/{next_half}')]
        return same_half[0] if same_half else sources[0]

    def with_slots(self):
        """Semestres que têm faixas, do mais recente ao mais antigo, para servir de origem da cópia."""
        return self.filter(time_slots__isnull=False).distinct().order_by('-code')


PERIOD_REQUIRED_MESSAGE = 'Informe o início e o fim do semestre, que ainda não tem período.'


def require_period(semester):
    missing = {
        field: ValidationError('Informe a data.', code='required')
        for field in ('start_date', 'end_date') if getattr(semester, field) is None
    }
    if missing:
        raise ValidationError(missing)


def slot_range(start, end):
    return f'{start:%H:%M}-{end:%H:%M}'


def check_slots(slots, field='end_time'):
    """Recusa faixa invertida ou que se sobrepõe a outra; devolve as faixas sem repetição, em ordem."""
    ordered = sorted(set(slots))
    for start, end in ordered:
        if start >= end:
            raise ValidationError({field: ValidationError(
                f'Na faixa {slot_range(start, end)}, o início deve ser anterior ao fim.', code='invalid_range',
            )})
    for (start, end), (next_start, next_end) in zip(ordered, ordered[1:]):
        if next_start < end:
            raise ValidationError({field: ValidationError(
                f'As faixas {slot_range(start, end)} e {slot_range(next_start, next_end)} se sobrepõem.', code='overlap',
            )})
    return ordered


class SemesterInUse(ValidationError):
    """Recusa de mudança que deixaria aulas ou solicitações do semestre sem sentido."""


class Semester(TenantAwareModel):
    """Período opcional: sem ele, a Grade mostra a semana típica."""

    code = models.CharField(
        'código',
        max_length=6,
        validators=[RegexValidator(SEMESTER_CODE_PATTERN, message=SEMESTER_CODE_MESSAGE)],
    )
    start_date = models.DateField('início', null=True, blank=True)
    end_date = models.DateField('fim', null=True, blank=True)

    objects = SemesterManager()

    class Meta:
        verbose_name = 'semestre'
        verbose_name_plural = 'semestres'
        ordering = ['-code']
        constraints = [
            models.UniqueConstraint(
                fields=['tenant', 'code'], name='semester_code_unique_per_tenant',
                violation_error_message='Já existe um semestre com este código.',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(start_date__isnull=True, end_date__isnull=True)
                    | models.Q(start_date__isnull=False, end_date__isnull=False, start_date__lte=models.F('end_date'))
                ),
                name='semester_period_valid',
                violation_error_message='Informe o início e o fim, com o início até o fim.',
            ),
        ]

    def __str__(self):
        return self.code

    @property
    def has_period(self):
        return self.start_date is not None and self.end_date is not None

    def contains(self, day):
        """Diz se a data está no período do semestre; sem período, nenhuma data está."""
        return self.has_period and self.start_date <= day <= self.end_date

    def clean(self):
        super().clean()
        if (self.start_date is None) != (self.end_date is None):
            missing = 'start_date' if self.start_date is None else 'end_date'
            raise ValidationError({missing: ValidationError('Informe o início e o fim do período.', code='required')})
        if self.has_period and self.start_date > self.end_date:
            raise ValidationError(
                {'end_date': ValidationError('O fim deve ser igual ou posterior ao início.', code='invalid_range')},
            )
        if self.has_period and (self.end_date - self.start_date).days >= PERIOD_MAX_DAYS:
            raise ValidationError(
                {'end_date': ValidationError('O período deve ter no máximo 366 dias.', code='too_long')},
            )

    @property
    def is_in_use(self):
        """Diz se o semestre tem aulas ou ofertas; as solicitações dependem das ofertas."""
        return self.allocations.exists() or self.offerings.exists()

    def slot_list(self):
        return [(slot.start_time, slot.end_time) for slot in self.time_slots.order_by('start_time')]

    def snapshot(self):
        return {
            'codigo': self.code,
            'inicio': self.start_date.isoformat() if self.start_date else None,
            'fim': self.end_date.isoformat() if self.end_date else None,
            'faixas': [slot_range(*slot) for slot in self.slot_list()],
        }

    def lock(self):
        return type(self).objects.select_for_update().get(pk=self.pk)

    def replace_slots(self, slots, field='end_time'):
        """Deixa o semestre só com estas faixas; recusa excluir ou alterar faixa que tem aula."""
        wanted = check_slots(slots, field)
        existing = {(slot.start_time, slot.end_time): slot for slot in self.time_slots.all()}
        for key, slot in existing.items():
            if key in wanted:
                continue
            if slot.allocations.exists():
                raise SemesterInUse(
                    {field: f'A faixa {slot_range(*key)} tem aulas no ensalamento e não pode ser excluída nem alterada.'},
                    code='slot_in_use',
                )
            slot.delete()
        for start, end in wanted:
            if (start, end) not in existing:
                TimeSlot.objects.create(semester=self, start_time=start, end_time=end)

    def check_period_keeps(self, start_date, end_date):
        """Recusa período que deixa de fora aula, ocorrência cancelada ou solicitação do semestre."""
        outside = models.Q(valid_from__lt=start_date) | models.Q(valid_until__gt=end_date)
        dated_outside = models.Q(date__lt=start_date) | models.Q(date__gt=end_date)
        from bookings.models import BookingRequest

        found = (
            self.allocations.filter(outside).exists()
            or AllocationException.objects.filter(dated_outside, allocation__semester=self).exists()
            or BookingRequest.objects.filter(dated_outside, teaching_assignment__offering__semester=self).exists()
        )
        if found:
            raise SemesterInUse(
                {'end_date': 'O novo período deixaria de fora aulas ou solicitações já cadastradas no semestre.'},
                code='period_in_use',
            )

    def change_slots(self, slots, field='end_time'):
        """Troca as faixas do semestre pelas informadas, com o registro de auditoria da diferença."""
        with transaction.atomic():
            semester = self.lock()
            previous = semester.snapshot()
            semester.replace_slots(slots, field)
            AuditLog.objects.record_changes(catalog.SEMESTER, semester.pk, previous, semester.snapshot())

    def add_slot(self, start_time, end_time):
        self.change_slots([*self.slot_list(), (start_time, end_time)])

    def copy_lessons_from(self, source, executor):
        """Copia as aulas vigentes no fim de `source` para o semestre inteiro, na faixa de mesmo horário.

        Aula sem faixa correspondente fica de fora; espaço desativado vira aula sem espaço. Devolve as contagens.
        """
        if not executor.has_perm(permissions.SPACE_ALLOCATION_CREATE_RECURRENCE):
            raise ValidationError('Só quem tem permissão cadastra aula no ensalamento.', code='not_allowed')
        slots = {(slot.start_time, slot.end_time): slot for slot in self.time_slots.all()}
        alive = Q(valid_until__isnull=True)
        if source.end_date is not None:
            alive |= Q(valid_until__gte=source.end_date)
        lessons = (
            source.allocations.filter(alive)
            .select_related('time_slot', 'space', 'subject', 'class_group')
            .prefetch_related('teachers')
            .order_by('pk')
        )
        copied, skipped, without_space = [], 0, 0
        for lesson in lessons:
            slot = slots.get((lesson.time_slot.start_time, lesson.time_slot.end_time))
            if slot is None:
                skipped += 1
                continue
            space = lesson.space if lesson.space is None or lesson.space.is_active else None
            if lesson.space is not None and space is None:
                without_space += 1
            change = RecurrenceCreation(
                version=Allocation(
                    semester=self, class_group=lesson.class_group, subject=lesson.subject, space=space,
                    weekday=lesson.weekday, time_slot=slot, origin=Origin.MANUAL,
                ),
                teachers=list(lesson.teachers.all()),
            )
            change.execute(self.start_date)
            copied.append(change)
        created = [change.version.pk for change in copied]
        for change in copied:
            change.record(created)
        return {'copiadas': len(copied), 'sem_faixa': skipped, 'sem_espaco': without_space}

    def copy_slots_from(self, origin):
        """Acrescenta as faixas de outro semestre às deste."""
        self.change_slots([*self.slot_list(), *origin.slot_list()], field='origem')

    def update_details(self, code, start_date, end_date):
        """Altera código e período; o código só muda sem aulas, porque a importação acha o semestre por ele."""
        with transaction.atomic():
            semester = self.lock()
            previous = semester.snapshot()
            semester.code = (code or '').strip()
            semester.start_date, semester.end_date = start_date, end_date
            require_period(semester)
            semester.full_clean()
            if semester.code != previous['codigo'] and semester.is_in_use:
                raise SemesterInUse(
                    {'code': f'O semestre {previous["codigo"]} tem aulas no ensalamento e o código não pode ser alterado.'},
                    code='code_in_use',
                )
            semester.check_period_keeps(start_date, end_date)
            semester.save(update_fields=['code', 'start_date', 'end_date'])
            AuditLog.objects.record_changes(catalog.SEMESTER, semester.pk, previous, semester.snapshot())
        self.refresh_from_db()

    def delete_semester(self):
        """Exclui o semestre sem aulas nem ofertas, com as faixas, e registra a auditoria."""
        message = f'O semestre {self.code} tem aulas ou solicitações e não pode ser excluído.'
        with transaction.atomic():
            semester = self.lock()
            if semester.is_in_use:
                raise SemesterInUse(message, code='in_use')
            AuditLog.objects.record(catalog.DELETE, catalog.SEMESTER, resource_id=semester.pk, old_values=semester.snapshot())
            try:
                semester.time_slots.all().delete()
                semester.delete()
            except models.ProtectedError as error:
                raise SemesterInUse(message, code='in_use') from error

    def define_period(self, start_date, end_date):
        """Grava o período e devolve se mudou; a auditoria fica no resumo da importação."""
        with transaction.atomic():
            candidate = copy(self)
            candidate.start_date, candidate.end_date = start_date, end_date
            candidate.full_clean()
            if (self.start_date, self.end_date) == (start_date, end_date):
                return False
            self.start_date, self.end_date = start_date, end_date
            self.save(update_fields=['start_date', 'end_date'])
            return True


class SpaceOrigin(models.TextChoices):
    MANUAL = 'MANUAL', 'Manual'
    SPREADSHEET = 'PLANILHA', 'Planilha'


SPACE_NAME_TAKEN_MESSAGE = 'Já existe um espaço com este nome.'
SPACE_PERMISSION_MESSAGE = (
    'A importação encontrou espaços que precisam ser cadastrados ou associados. '
    'O seu perfil não tem permissão para essa configuração.'
)


def name_taken_message(name):
    return f'Já existe um espaço com o nome {name}.'


class SpaceNameTaken(ValidationError):
    """Recusa de uma grafia que já identifica outro espaço, no campo em que ela foi informada."""

    def __init__(self, field, name=None):
        message = name_taken_message(name) if name else SPACE_NAME_TAKEN_MESSAGE
        super().__init__({field: ValidationError(message, code='name_taken')})


class SpaceWithBookings(ValidationError):
    """Recusa a exclusão de espaço com solicitações, que de outro modo falharia no banco."""

    def __init__(self, name):
        super().__init__(
            f'O espaço {name} tem solicitações de agendamento na Agenda e não pode ser excluído. Desative o espaço.',
            code='space_with_bookings',
        )


class SpaceInUse(ValidationError):
    def __init__(self, name):
        super().__init__(
            f'O espaço {name} tem aulas no ensalamento e não pode ser excluído. Desative o espaço.',
            code='space_in_use',
        )


def distinct_names(values, excluded=()):
    """Nomes normalizados, sem vazios e sem repetição que só difere na caixa, na ordem dada."""
    seen = {name.casefold() for name in excluded}
    names = []
    for value in values:
        name = normalize_name(value)
        if name is None or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        names.append(name)
    return names


SPACE_STATUS_FILTERS = {'ativos': True, 'inativos': False}


class SpaceQuerySet(TenantQuerySet):
    def search(self, term='', status='', origin=''):
        """Aplica a busca pelo nome atual ou por outro nome e os filtros de situação e origem."""
        queryset = self
        if term:
            queryset = queryset.filter(pk__in=SpaceName.objects.filter(name__icontains=term).values('space'))
        if status in SPACE_STATUS_FILTERS:
            queryset = queryset.filter(is_active=SPACE_STATUS_FILTERS[status])
        if origin in SpaceOrigin.values:
            queryset = queryset.filter(origin=origin)
        return queryset


class SpaceManager(TenantManager.from_queryset(SpaceQuerySet)):
    """Operações do cadastro de espaços, cada uma com o próprio registro de auditoria no módulo `ESPACO`."""

    def named(self, name):
        """Espaço identificado pelo nome atual ou por um outro nome, sem diferenciar a caixa."""
        normalized = normalize_name(name)
        if normalized is None:
            return None
        found = SpaceName.objects.filter(name__iexact=normalized).select_related('space').first()
        return found.space if found else None

    def register(self, name, other_names=(), origin=SpaceOrigin.MANUAL, source_import=None, metadata=None):
        """Cadastra o espaço com o nome atual e os outros nomes, ativo, e devolve o espaço."""
        current = normalize_name(name)
        if current is None:
            raise ValidationError({'name': ValidationError(NAME_REQUIRED_MESSAGE, code='required')})
        others = distinct_names(other_names, excluded=[current])
        with transaction.atomic():
            refuse_taken(current, others)
            space = self.model(name=current, origin=origin, source_import=source_import, is_active=True)
            space.full_clean()
            space.save()
            save_names(space, [current, *others])
            AuditLog.objects.record(
                catalog.CREATE,
                catalog.SPACE,
                resource_id=space.pk,
                new_values={
                    'name': space.name,
                    'outros_nomes': sorted(others),
                    'origem': space.origin,
                    'importacao': space.source_import_id,
                },
                metadata=metadata,
            )
            return space


def refuse_taken(current, others, space=None):
    """Recusa as grafias que já identificam outro espaço, apontando o campo de cada uma."""
    taken = SpaceName.objects.filter(name__iexact=current)
    if space is not None:
        taken = taken.exclude(space=space)
    if taken.exists():
        raise SpaceNameTaken('name')
    for other in others:
        taken = SpaceName.objects.filter(name__iexact=other)
        if space is not None:
            taken = taken.exclude(space=space)
        if taken.exists():
            raise SpaceNameTaken('other_names', other)


def save_names(space, names):
    """Grava os nomes do espaço; a restrição do banco vira a recusa de grafia já usada."""
    try:
        with transaction.atomic():
            SpaceName.objects.bulk_create(SpaceName(space=space, name=name) for name in names)
    except IntegrityError as error:
        raise SpaceNameTaken('name') from error


class Space(NamedRecord):
    """Origem fixa na criação; todos os nomes ficam em `SpaceName`, que garante uma grafia por espaço."""

    origin = models.CharField('origem', max_length=8, choices=SpaceOrigin.choices)
    source_import = models.ForeignKey(
        'imports.Import',
        on_delete=models.PROTECT,
        related_name='+',
        null=True,
        blank=True,
        verbose_name='importação de origem',
    )
    is_active = models.BooleanField('ativo', default=True)

    objects = SpaceManager()

    class Meta(NamedRecord.Meta):
        verbose_name = 'espaço'
        verbose_name_plural = 'espaços'
        constraints = [models.UniqueConstraint('tenant', Lower('name'), name='space_name_unique_ci')]

    @property
    def other_names(self):
        """Outros nomes do espaço, em ordem alfabética, sem o nome atual."""
        current = self.name.casefold()
        return sorted((item.name for item in self.names.all() if item.name.casefold() != current), key=str.casefold)

    def snapshot(self):
        return {'name': self.name, 'outros_nomes': self.other_names}

    def lock(self):
        return type(self).objects.select_for_update().get(pk=self.pk)

    def update_details(self, name, other_names):
        """Altera os nomes; o nome anterior passa a ser outro nome."""
        current = normalize_name(name)
        if current is None:
            raise ValidationError({'name': ValidationError(NAME_REQUIRED_MESSAGE, code='required')})
        with transaction.atomic():
            space = self.lock()
            previous = space.snapshot()
            kept = [*other_names, space.name] if space.name.casefold() != current.casefold() else list(other_names)
            others = distinct_names(kept, excluded=[current])
            refuse_taken(current, others, space=space)
            space.set_names(current, others)
            AuditLog.objects.record_changes(catalog.SPACE, space.pk, previous, space.snapshot())
        self.refresh_from_db()

    def set_names(self, current, others):
        """Troca os nomes do espaço pelos informados, mantendo os que continuam."""
        wanted = {name.casefold(): name for name in [current, *others]}
        existing = {item.name.casefold(): item for item in self.names.all()}
        self.names.filter(pk__in=[item.pk for key, item in existing.items() if key not in wanted]).delete()
        save_names(self, [name for key, name in wanted.items() if key not in existing])
        if self.name != current:
            self.name = current
            self.full_clean(exclude=['origin', 'source_import'])
            self.save(update_fields=['name'])

    def add_name(self, name, metadata=None):
        """Acrescenta um outro nome ao espaço, pela confirmação de uma importação."""
        with transaction.atomic():
            space = self.lock()
            previous = space.snapshot()
            refuse_taken(space.name, distinct_names([name]), space=space)
            space.set_names(space.name, [*space.other_names, name])
            AuditLog.objects.record_changes(catalog.SPACE, space.pk, previous, space.snapshot(), metadata=metadata)

    def remove_name(self, name, metadata=None):
        """Retira um outro nome do espaço, que volta a ser desconhecido para as importações."""
        with transaction.atomic():
            space = self.lock()
            previous = space.snapshot()
            space.set_names(space.name, [other for other in space.other_names if other.casefold() != name.casefold()])
            AuditLog.objects.record_changes(catalog.SPACE, space.pk, previous, space.snapshot(), metadata=metadata)

    def deactivate(self):
        """Desativa o espaço sem mexer nas alocações; sem efeito quando já está inativo."""
        self.change_status(False, catalog.DEACTIVATE)

    def reactivate(self, metadata=None):
        """Reativa o espaço; sem efeito quando já está ativo."""
        self.change_status(True, catalog.ACTIVATE, metadata)

    def change_status(self, active, action, metadata=None):
        with transaction.atomic():
            space = self.lock()
            if space.is_active == active:
                return
            space.is_active = active
            space.save(update_fields=['is_active'])
            AuditLog.objects.record(action, catalog.SPACE, resource_id=space.pk, metadata=metadata)
        self.refresh_from_db()

    @property
    def is_deletable(self):
        return not self.allocations.exists()

    def delete_space(self):
        """Exclui o espaço sem aula, com os outros nomes e as decisões que o citam."""
        with transaction.atomic():
            space = self.lock()
            if space.allocations.exists():
                raise SpaceInUse(space.name)
            AuditLog.objects.record(
                catalog.DELETE,
                catalog.SPACE,
                resource_id=space.pk,
                old_values={'name': space.name, 'outros_nomes': space.other_names, 'origem': space.origin},
            )
            try:
                space.delete()
            except models.ProtectedError as error:
                raise SpaceWithBookings(space.name) from error


class SpaceName(TenantAwareModel):
    """Grafia que identifica um espaço: o nome atual ou um outro nome."""

    space = models.ForeignKey(Space, on_delete=models.CASCADE, related_name='names', verbose_name='espaço')
    name = models.CharField('nome', max_length=200)

    class Meta:
        verbose_name = 'nome do espaço'
        verbose_name_plural = 'nomes dos espaços'
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                'tenant', Lower('name'), name='space_alias_unique_ci', violation_error_message=SPACE_NAME_TAKEN_MESSAGE,
            ),
        ]

    def __str__(self):
        return self.name


class Teacher(NamedRecord):
    """O nome tem o mesmo valor e normalização de `User.username`, sem vínculo gravado com o usuário."""

    class Meta(NamedRecord.Meta):
        verbose_name = 'docente'
        verbose_name_plural = 'docentes'
        constraints = [models.UniqueConstraint('tenant', Lower('name'), name='teacher_name_unique_ci')]


class CourseInUse(ValidationError):
    """Renomear curso em uso faria a próxima importação criar outro curso com o nome da planilha."""

    def __init__(self, name, operation):
        if operation == 'alterar':
            message = (
                f'O curso {name} tem turmas com ofertas ou aulas no ensalamento e não pode ser alterado, '
                'porque a próxima importação criaria outro cadastro com o nome da planilha.'
            )
        else:
            message = f'O curso {name} tem turmas cadastradas e não pode ser excluído. Exclua as turmas antes.'
        super().__init__(message, code='course_in_use')


class CourseQuerySet(TenantQuerySet):
    def search(self, term='', stage=''):
        """Busca pelo nome e filtra pela etapa informada."""
        queryset = self
        if term:
            queryset = queryset.filter(name__icontains=term)
        if stage:
            queryset = queryset.filter(stage=stage)
        return queryset


class CourseManager(NamedManager.from_queryset(CourseQuerySet)):
    def register(self, name, stage):
        """Cadastra o curso pela tela de Cursos, com o registro de auditoria."""
        with transaction.atomic():
            course = self.model(name=name, stage=stage)
            course.full_clean()
            course.save()
            AuditLog.objects.record(catalog.CREATE, catalog.COURSE, resource_id=course.pk, new_values=course.snapshot())
            return course


class Course(NamedRecord):
    """A importação reaproveita o curso pelo nome e mantém a etapa cadastrada."""

    stage = models.CharField('etapa de ensino', max_length=12, choices=Stage.choices)

    objects = CourseManager()

    class Meta(NamedRecord.Meta):
        verbose_name = 'curso'
        verbose_name_plural = 'cursos'
        constraints = [models.UniqueConstraint('tenant', Lower('name'), name='course_name_unique_ci')]

    @property
    def is_in_use(self):
        """Diz se alguma turma do curso tem oferta ou aula no ensalamento."""
        return (
            ClassOffering.objects.filter(class_group__course=self).exists()
            or Allocation.objects.filter(class_group__course=self).exists()
        )

    def snapshot(self):
        return {'name': self.name, 'etapa': self.stage}

    def lock(self):
        return type(self).objects.select_for_update().get(pk=self.pk)

    def update_details(self, name, stage):
        """Altera o nome e a etapa, recusado quando o curso está em uso; sem efeito quando igual."""
        with transaction.atomic():
            course = self.lock()
            previous = course.snapshot()
            course.name = name
            course.stage = stage
            course.full_clean()
            if course.snapshot() == previous:
                return
            if course.is_in_use:
                raise CourseInUse(previous['name'], 'alterar')
            course.save(update_fields=['name', 'stage'])
            AuditLog.objects.record_changes(catalog.COURSE, course.pk, previous, course.snapshot())
        self.refresh_from_db()

    def delete_course(self):
        """Exclui o curso sem turmas, com o registro de auditoria."""
        with transaction.atomic():
            course = self.lock()
            if course.class_groups.exists():
                raise CourseInUse(course.name, 'excluir')
            AuditLog.objects.record(catalog.DELETE, catalog.COURSE, resource_id=course.pk, old_values=course.snapshot())
            try:
                course.delete()
            except models.ProtectedError as error:
                raise CourseInUse(course.name, 'excluir') from error


class AcademicRecordInUse(ValidationError):
    """Renomear registro em uso faria a próxima importação criar outro com o nome da planilha."""

    def __init__(self, description, operation):
        if operation == 'renomear':
            message = (
                f'{description} tem ofertas ou aulas no ensalamento e não pode ser renomeada, '
                'porque a próxima importação criaria outro cadastro com o nome da planilha.'
            )
        else:
            message = f'{description} tem ofertas ou aulas no ensalamento e não pode ser excluída.'
        super().__init__(message, code='academic_record_in_use')


def teacher_scope(queryset, user, scope_permission):
    """Todos os registros a quem tem a permissão de alcance; aos demais, os das ofertas do docente do usuário."""
    if user.has_perm(scope_permission):
        return queryset
    teacher = teacher_of(user)
    if teacher is None:
        return queryset.none()
    return queryset.filter(offerings__assignments__teacher=teacher).distinct()


class SubjectQuerySet(TenantQuerySet):
    def visible_to(self, user):
        return teacher_scope(self, user, permissions.SUBJECT_ALL)

    def search(self, term=''):
        return self.filter(name__icontains=term) if term else self


class SubjectManager(NamedManager.from_queryset(SubjectQuerySet)):
    def register(self, name):
        """Cadastra a disciplina pela tela de Disciplinas, com o registro de auditoria."""
        with transaction.atomic():
            subject = self.model(name=name)
            subject.full_clean()
            subject.save()
            AuditLog.objects.record(catalog.CREATE, catalog.SUBJECT, resource_id=subject.pk, new_values=subject.snapshot())
            return subject


class Subject(NamedRecord):
    """Única pelo nome, e não por curso, porque a mesma disciplina atende turmas de cursos diferentes."""

    objects = SubjectManager()

    class Meta(NamedRecord.Meta):
        verbose_name = 'disciplina'
        verbose_name_plural = 'disciplinas'
        constraints = [models.UniqueConstraint('tenant', Lower('name'), name='subject_name_unique_ci')]

    @property
    def description(self):
        return f'A disciplina {self.name}'

    @property
    def is_in_use(self):
        """Diz se o ensalamento usa a disciplina, por oferta ou por aula."""
        return self.offerings.exists() or self.allocations.exists()

    def snapshot(self):
        return {'name': self.name}

    def lock(self):
        return type(self).objects.select_for_update().get(pk=self.pk)

    def update_details(self, name):
        """Altera o nome, recusado quando a disciplina tem uso no ensalamento; sem efeito quando igual."""
        with transaction.atomic():
            subject = self.lock()
            previous = subject.snapshot()
            subject.name = name
            subject.full_clean()
            if subject.name == previous['name']:
                return
            if subject.is_in_use:
                raise AcademicRecordInUse(f'A disciplina {previous["name"]}', 'renomear')
            subject.save(update_fields=['name'])
            AuditLog.objects.record_changes(catalog.SUBJECT, subject.pk, previous, subject.snapshot())
        self.refresh_from_db()

    def delete_subject(self):
        """Exclui a disciplina sem oferta e sem aula, com o registro de auditoria."""
        with transaction.atomic():
            subject = self.lock()
            if subject.is_in_use:
                raise AcademicRecordInUse(subject.description, 'excluir')
            AuditLog.objects.record(catalog.DELETE, catalog.SUBJECT, resource_id=subject.pk, old_values=subject.snapshot())
            try:
                subject.delete()
            except models.ProtectedError as error:
                raise AcademicRecordInUse(subject.description, 'excluir') from error


class ClassGroupQuerySet(TenantQuerySet):
    def visible_to(self, user):
        return teacher_scope(self, user, permissions.CLASS_GROUP_ALL)

    def search(self, term='', course=None):
        """Busca pelo rótulo ou pelo nome do curso e filtra pelo curso informado."""
        queryset = self
        if term:
            queryset = queryset.filter(models.Q(label__icontains=term) | models.Q(course__name__icontains=term))
        if course is not None:
            queryset = queryset.filter(course=course)
        return queryset


class ClassGroupManager(TenantManager.from_queryset(ClassGroupQuerySet)):
    def register(self, course, label):
        """Cadastra a turma do curso pela tela de Turmas, com o registro de auditoria."""
        with transaction.atomic():
            group = self.model(course=course, label=label)
            group.full_clean()
            group.save()
            AuditLog.objects.record(catalog.CREATE, catalog.CLASS_GROUP, resource_id=group.pk, new_values=group.snapshot())
            return group

    def resolve(self, course, label):
        """Devolve a turma deste curso e rótulo, criando-a quando não existir."""
        normalized = normalize_name(label)
        if normalized is None:
            raise ValidationError({'label': ValidationError('Informe o rótulo da turma.', code='required')})
        with transaction.atomic():
            existing = self.filter(course=course, label__iexact=normalized).first()
            if existing is not None:
                return existing, False
            group = self.model(course=course, label=normalized)
            group.full_clean()
            group.save()
            return group, True


class ClassGroup(TenantAwareModel):
    """Turma de um curso, identificada pelo rótulo do cabeçalho da coluna da planilha."""

    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name='class_groups', verbose_name='curso')
    label = models.CharField('rótulo', max_length=200)

    objects = ClassGroupManager()

    class Meta:
        verbose_name = 'turma'
        verbose_name_plural = 'turmas'
        ordering = ['course__name', 'label']
        constraints = [
            models.UniqueConstraint(
                'course', Lower('label'), name='class_group_label_unique_ci',
                violation_error_message='Já existe uma turma com este rótulo neste curso.',
            ),
        ]

    def __str__(self):
        return f'{self.label} ({self.course.name})'

    @property
    def stage(self):
        """A etapa da turma é a do curso, e não um dado próprio."""
        return self.course.stage

    def clean(self):
        super().clean()
        self.label = normalize_name(self.label)
        if self.label is None:
            raise ValidationError({'label': ValidationError('Informe o rótulo da turma.', code='required')})
        taken = type(self).objects.filter(course=self.course_id, label__iexact=self.label)
        if self.pk is not None:
            taken = taken.exclude(pk=self.pk)
        if taken.exists():
            raise ValidationError(
                {'label': ValidationError('Já existe uma turma com este rótulo neste curso.', code='label_taken')},
            )

    @property
    def description(self):
        return f'A turma {self.label} de {self.course.name}'

    @property
    def is_in_use(self):
        """Diz se o ensalamento usa a turma, por oferta ou por aula."""
        return self.offerings.exists() or self.allocations.exists()

    def snapshot(self):
        return {'curso': self.course.name, 'rotulo': self.label}

    def lock(self):
        return type(self).objects.select_for_update().select_related('course').get(pk=self.pk)

    def update_details(self, label, course=None):
        """Altera o rótulo; o curso chega do formulário para que um valor forjado seja recusado."""
        with transaction.atomic():
            group = self.lock()
            if course is not None and course.pk != group.course_id:
                raise ValidationError(
                    {'course': ValidationError('O curso da turma não pode ser alterado.', code='course_immutable')},
                )
            previous = group.snapshot()
            group.label = label
            group.full_clean()
            if group.label == previous['rotulo']:
                return
            if group.is_in_use:
                raise AcademicRecordInUse(f'A turma {previous["rotulo"]} de {group.course.name}', 'renomear')
            group.save(update_fields=['label'])
            AuditLog.objects.record_changes(catalog.CLASS_GROUP, group.pk, previous, group.snapshot())
        self.refresh_from_db()

    def delete_class_group(self):
        """Exclui a turma sem oferta e sem aula, com o registro de auditoria."""
        with transaction.atomic():
            group = self.lock()
            if group.is_in_use:
                raise AcademicRecordInUse(group.description, 'excluir')
            AuditLog.objects.record(catalog.DELETE, catalog.CLASS_GROUP, resource_id=group.pk, old_values=group.snapshot())
            try:
                group.delete()
            except models.ProtectedError as error:
                raise AcademicRecordInUse(group.description, 'excluir') from error


class TimeSlotManager(TenantManager):
    def resolve(self, semester, start_time, end_time):
        """Devolve a faixa de horário deste semestre, criando-a quando não existir."""
        with transaction.atomic():
            existing = self.filter(semester=semester, start_time=start_time, end_time=end_time).first()
            if existing is not None:
                return existing, False
            slot = self.model(semester=semester, start_time=start_time, end_time=end_time)
            slot.full_clean()
            slot.save()
            return slot, True


class TimeSlot(TenantAwareModel):
    """Faixa de horário de um semestre, com o início e o fim que a planilha traz."""

    semester = models.ForeignKey(
        Semester, on_delete=models.PROTECT, related_name='time_slots', verbose_name='semestre',
    )
    start_time = models.TimeField('início')
    end_time = models.TimeField('fim')

    objects = TimeSlotManager()

    class Meta:
        verbose_name = 'faixa de horário'
        verbose_name_plural = 'faixas de horário'
        ordering = ['start_time', 'end_time']
        constraints = [
            models.UniqueConstraint(
                fields=['semester', 'start_time', 'end_time'],
                name='time_slot_unique',
                violation_error_message='Já existe esta faixa de horário neste semestre.',
            ),
            models.CheckConstraint(
                condition=models.Q(start_time__lt=models.F('end_time')),
                name='time_slot_start_before_end',
                violation_error_message='O início deve ser anterior ao fim.',
            ),
        ]

    def __str__(self):
        return f'{self.start_time:%H:%M} - {self.end_time:%H:%M}'

    def change_times(self, start_time, end_time):
        """Troca o início e o fim; recusado quando a faixa tem aula ou passa a se sobrepor a outra."""
        others = [slot for slot in self.semester.slot_list() if slot != (self.start_time, self.end_time)]
        if (self.start_time, self.end_time) == (start_time, end_time):
            return
        self.semester.change_slots([*others, (start_time, end_time)])

    def delete_slot(self):
        others = [slot for slot in self.semester.slot_list() if slot != (self.start_time, self.end_time)]
        self.semester.change_slots(others, field=NON_FIELD_ERRORS)

    def clean(self):
        super().clean()
        if self.start_time is not None and self.end_time is not None and self.start_time >= self.end_time:
            raise ValidationError(
                {'end_time': ValidationError('O início deve ser anterior ao fim.', code='invalid_range')},
            )


def teacher_names(teachers):
    return sorted(teacher.name for teacher in teachers)


class AllocationManager(TenantManager):
    def apply(self, semester, class_group, subject, weekday, time_slot, space=None, teachers=(), versions=None):
        """Cria ou atualiza a alocação sem excluir nada; a versionada pelo sistema volta como `unchanged`."""
        teachers = list(teachers)
        names = teacher_names(teachers)
        if versions is None:
            versions = list(self.filter(
                semester=semester,
                class_group=class_group,
                subject=subject,
                weekday=weekday,
                time_slot=time_slot,
            ).order_by('valid_from', 'pk'))
        versioned = next((version for version in versions if version.is_versioned), None)
        if versioned is not None:
            return versioned, 'unchanged', {}
        if versions:
            return versions[0], *versions[0].update_details(space, teachers)
        with transaction.atomic():
            allocation = self.model(
                semester=semester,
                class_group=class_group,
                subject=subject,
                weekday=weekday,
                time_slot=time_slot,
                space=space,
                origin=Origin.IMPORTED,
            )
            allocation.full_clean(
                exclude=['space', 'semester', 'class_group', 'subject', 'time_slot'], validate_constraints=False,
            )
            allocation.save()
            allocation.set_teachers(teachers, new=True)
        changes = {
            'space': [None, space.name if space else None],
            'teachers': [None, names],
        }
        return allocation, 'create', changes

    def active_on(self, day):
        """Alocações que ocorrem na data, pela mesma regra de `Allocation.occurs_on`."""
        if day.weekday() >= len(WEEKDAY_ORDER):
            return self.none()
        return self.filter(
            models.Q(valid_from__isnull=True) | models.Q(valid_from__lte=day),
            models.Q(valid_until__isnull=True) | models.Q(valid_until__gte=day),
            weekday=WEEKDAY_ORDER[day.weekday()],
            semester__start_date__lte=day,
            semester__end_date__gte=day,
        ).exclude(exceptions__date=day)

    def change_recurrence(self, allocation_ids, cut, executor, weekday, start_time, space, teachers, slot_count=None):
        """Encerra cada alocação na véspera do corte e cria a versão nova, numa transação, e devolve o plano."""
        with transaction.atomic():
            plan = self.plan_recurrence(allocation_ids, cut, executor, weekday, start_time, space, teachers, slot_count)
            for change in plan.changes:
                change.execute(cut)
            created = [change.version.pk for change in plan.changes]
            for change in plan.changes:
                if change.current is None:
                    change.record(created)
            for removal in plan.removals:
                removal.execute(cut)
            return plan

    def plan_recurrence(self, allocation_ids, cut, executor, weekday, start_time, space, teachers, slot_count=None):
        """Confere a alteração e devolve o plano sem gravar, travando as alocações quando há transação."""
        allocation_ids = sorted(set(allocation_ids))
        with transaction.atomic():
            locked = list(
                self.select_for_update(of=('self',))
                .filter(pk__in=allocation_ids)
                .select_related('semester', 'subject', 'time_slot', 'space', 'class_group__course')
                .prefetch_related('teachers')
                .order_by('time_slot__start_time', 'pk'),
            )
            if not allocation_ids or len(locked) != len(allocation_ids):
                raise ValidationError('A aula informada não existe. Atualize a Grade.', code='missing')
            if not executor.has_perm(permissions.SPACE_ALLOCATION_CHANGE_RECURRENCE):
                raise ValidationError('Só quem tem permissão altera a recorrência desta aula.', code='not_allowed')
            first = locked[0]
            if any(
                (item.semester_id, item.class_group_id, item.subject_id, item.weekday)
                != (first.semester_id, first.class_group_id, first.subject_id, first.weekday)
                for item in locked
            ):
                raise ValidationError('A aula informada não existe. Atualize a Grade.', code='missing')
            semester = first.semester
            check_cut(locked, cut)
            slots = consecutive_slots(semester, start_time, slot_count or len(locked))
            if slots is None:
                raise ValidationError(
                    {'horario': ValidationError('Escolha um horário do semestre.', code='invalid_slot')},
                )
            teachers = sorted(teachers, key=lambda teacher: teacher.name)
            if space is not None and not space.is_active and space.pk != first.space_id:
                raise ValidationError(
                    {'espaco': ValidationError(f'O espaço {space.name} está desativado. Escolha outro espaço.', code='inactive')},
                )
            changes = [
                RecurrenceChange(current=item, version=Allocation(
                    semester=semester,
                    class_group=item.class_group,
                    subject=item.subject,
                    space=space,
                    weekday=weekday,
                    time_slot=slot,
                    origin=Origin.MANUAL,
                    valid_from=cut,
                    valid_until=item.valid_until,
                ), teachers=teachers)
                for item, slot in zip(locked, slots)
            ]
            changes += [
                RecurrenceAddition(version=Allocation(
                    semester=semester,
                    class_group=first.class_group,
                    subject=first.subject,
                    space=space,
                    weekday=weekday,
                    time_slot=slot,
                    origin=Origin.MANUAL,
                    valid_from=cut,
                    valid_until=first.valid_until,
                ), teachers=teachers)
                for slot in slots[len(locked):]
            ]
            removals = [RecurrenceRemoval(current=item) for item in locked[len(slots):]]
            plan = RecurrencePlan(cut=cut, changes=changes, executor=executor, removals=removals)
            if plan.before == plan.after:
                raise ValidationError('Altere ao menos um dado da recorrência.', code='unchanged')
            plan.load_exceptions()
            check_duplicates(plan)
            check_conflicts(plan)
            return plan

    def create_recurrence(self, semester, class_group, subject, start, end, executor, start_time, slot_count, space, teachers):
        """Cadastra uma aula recorrente, uma alocação por faixa, numa transação, e devolve o plano."""
        with transaction.atomic():
            plan = self.plan_creation(
                semester, class_group, subject, start, end, executor, start_time, slot_count, space, teachers,
            )
            for change in plan.changes:
                change.execute(plan.cut)
            created = [change.version.pk for change in plan.changes]
            for change in plan.changes:
                change.record(created)
            return plan

    def plan_creations(self, weekdays, start, **arguments):
        """Confere a mesma aula em vários dias da semana, cada um a partir do primeiro dia dele desde `start`."""
        return [
            self.plan_creation(start=first_on(start, weekday), **arguments)
            for weekday in sorted(set(weekdays), key=WEEKDAY_ORDER.index)
        ]

    def create_recurrences(self, weekdays, start, **arguments):
        """Cadastra a aula em todos os dias pedidos numa só transação: um choque em qualquer dia recusa tudo."""
        with transaction.atomic():
            return [
                self.create_recurrence(start=first_on(start, weekday), **arguments)
                for weekday in sorted(set(weekdays), key=WEEKDAY_ORDER.index)
            ]

    def plan_creation(self, semester, class_group, subject, start, end, executor, start_time, slot_count, space, teachers):
        """Confere o cadastro da aula e devolve o plano sem gravar."""
        if not executor.has_perm(permissions.SPACE_ALLOCATION_CREATE_RECURRENCE):
            raise ValidationError('Só quem tem permissão cadastra aula no ensalamento.', code='not_allowed')
        check_start(semester, start)
        if start.weekday() >= len(WEEKDAY_ORDER):
            raise ValidationError(
                {'data': ValidationError('A aula acontece de segunda a sexta-feira. Escolha outra data.', code='weekend')},
            )
        if end is not None:
            if end < start:
                raise ValidationError(
                    {'fim': ValidationError('A última aula não pode ser anterior à primeira. Escolha outra data.', code='before_start')},
                )
            if not semester.contains(end):
                raise ValidationError(
                    {'fim': ValidationError(
                        f'A data {shown_date(end)} está fora do período do semestre {semester}.', code='outside',
                    )},
                )
        slots = consecutive_slots(semester, start_time, slot_count)
        if slots is None:
            raise ValidationError(
                {'horario': ValidationError('Escolha um horário do semestre.', code='invalid_slot')},
            )
        if space is not None and not space.is_active:
            raise ValidationError(
                {'espaco': ValidationError(f'O espaço {space.name} está desativado. Escolha outro espaço.', code='inactive')},
            )
        teachers = sorted(teachers, key=lambda teacher: teacher.name)
        changes = [
            RecurrenceCreation(version=Allocation(
                semester=semester,
                class_group=class_group,
                subject=subject,
                space=space,
                weekday=WEEKDAY_ORDER[start.weekday()],
                time_slot=slot,
                origin=Origin.MANUAL,
                valid_from=start,
                valid_until=end,
            ), teachers=teachers)
            for slot in slots
        ]
        plan = RecurrencePlan(cut=start, changes=changes, executor=executor)
        check_duplicates(plan)
        check_conflicts(plan)
        return plan

    def end_recurrence(self, allocation_ids, cut, executor):
        """Encerra a aula na véspera da data, numa transação, sem excluir nada."""
        with transaction.atomic():
            plan = self.plan_ending(allocation_ids, cut, executor)
            plan.execute()
            return plan

    def plan_ending(self, allocation_ids, cut, executor):
        """Confere o encerramento e devolve o plano sem gravar; antes do início, a aula fica sem ocorrências."""
        allocation_ids = sorted(set(allocation_ids))
        with transaction.atomic():
            locked = list(
                self.select_for_update(of=('self',))
                .filter(pk__in=allocation_ids)
                .select_related('semester', 'subject', 'time_slot', 'space', 'class_group__course')
                .prefetch_related('teachers')
                .order_by('time_slot__start_time', 'pk'),
            )
            if not allocation_ids or len(locked) != len(allocation_ids):
                raise ValidationError('A aula informada não existe. Atualize a Grade.', code='missing')
            if not executor.has_perm(permissions.SPACE_ALLOCATION_END_RECURRENCE):
                raise ValidationError('Só quem tem permissão encerra esta aula.', code='not_allowed')
            first = locked[0]
            if any(
                (item.semester_id, item.class_group_id, item.subject_id, item.weekday)
                != (first.semester_id, first.class_group_id, first.subject_id, first.weekday)
                for item in locked
            ):
                raise ValidationError('A aula informada não existe. Atualize a Grade.', code='missing')
            check_start(first.semester, cut)
            for allocation in locked:
                if not allocation.occurs_on(cut):
                    raise ValidationError(
                        {'data': ValidationError(
                            f'A aula não acontece em {shown_date(cut)}. Escolha uma data da aula.', code='not_occurrence',
                        )},
                    )
            return EndingPlan(cut=cut, allocations=locked, executor=executor)

    def managed_by(self, user):
        """Alocações cujas ocorrências o usuário pode cancelar, pela mesma regra de `manages`."""
        if user.has_perm(permissions.SPACE_ALLOCATION_CANCEL_OCCURRENCE):
            return self.all()
        if not user.is_active or not user.username:
            return self.none()
        return self.filter(teachers__name__iexact=user.username).distinct()


WEEKDAY_ORDER = [Weekday.MONDAY, Weekday.TUESDAY, Weekday.WEDNESDAY, Weekday.THURSDAY, Weekday.FRIDAY]


def first_on(day, weekday):
    """Primeiro dia a partir de `day` que cai no dia da semana pedido."""
    return day + timedelta(days=(WEEKDAY_ORDER.index(weekday) - day.weekday()) % 7)


def shown_date(day):
    return date_format(day, 'SHORT_DATE_FORMAT')


def check_start(semester, day):
    """Confere que a recorrência começa hoje ou depois e dentro do período do semestre."""
    if day < timezone.localdate():
        raise ValidationError(
            {'data': ValidationError('Escolha uma data a partir de hoje. As ocorrências passadas não mudam.', code='past')},
        )
    if not semester.contains(day):
        raise ValidationError(
            {'data': ValidationError(f'A data {shown_date(day)} está fora do período do semestre {semester}.', code='outside')},
        )


def check_cut(allocations, cut):
    """Confere a data de corte, para que a versão encerrada guarde alguma data."""
    check_start(allocations[0].semester, cut)
    for allocation in allocations:
        if not allocation.occurs_on(cut):
            raise ValidationError(
                {'data': ValidationError(f'A aula não acontece em {shown_date(cut)}. Escolha uma data da aula.', code='not_occurrence')},
            )
        if cut <= allocation.starts:
            raise ValidationError(
                {'data': ValidationError(
                    f'A recorrência começa em {shown_date(allocation.starts)}. Escolha uma data posterior.', code='first_date',
                )},
            )


def consecutive_slots(semester, start_time, count):
    """`count` faixas seguidas a partir de `start_time`, ou None quando o semestre não as tem."""
    by_start = {slot.start_time: slot for slot in TimeSlot.objects.filter(semester=semester)}
    found, current = [], by_start.get(start_time)
    while current is not None and len(found) < count:
        found.append(current)
        current = by_start.get(current.end_time)
    return found if len(found) == count else None


def check_duplicates(plan):
    """Recusa alocação que repete turma, disciplina, dia e faixa de outra vigente, que a restrição não alcança."""
    first = plan.changes[0].version
    locked = plan.locked_ids
    for change in plan.changes:
        version = change.version
        taken = (
            Allocation.objects.filter(
                semester=version.semester,
                class_group=version.class_group,
                subject=version.subject,
                weekday=version.weekday,
                time_slot=version.time_slot,
            )
            .exclude(pk__in=locked)
            .filter(models.Q(valid_until__isnull=True) | models.Q(valid_until__gte=plan.cut))
        )
        if version.valid_until is not None:
            taken = taken.filter(models.Q(valid_from__isnull=True) | models.Q(valid_from__lte=version.valid_until))
        if taken.exists():
            raise ValidationError(
                f'A turma {first.class_group} já tem {first.subject} neste horário deste dia. Escolha outro horário.',
                code='duplicate',
            )


def check_conflicts(plan):
    """Recusa o choque com aulas e agendamentos; aula com a mesma disciplina e docentes é turma junta."""
    from schedule.occupancy import grid_sources

    first = plan.changes[0].version
    if first.space is None:
        return
    end = plan.changes[0].version.ends
    days = [
        day for day in dates_from(plan.cut, end)
        if first.occurs_on(day) and day not in plan.moved_dates
    ]
    if not days:
        return
    start_at, end_at = plan.changes[0].version.time_slot.start_time, plan.changes[-1].version.time_slot.end_time
    locked = set(plan.locked_ids)
    wanted = set(days)
    lesson = (first.subject.name.casefold(), frozenset(teacher.name.casefold() for teacher in plan.changes[0].teachers))
    found = []
    for source in grid_sources():
        for occurrence in source.occurrences(first.space, days[0], days[-1]):
            if occurrence.date not in wanted or not (occurrence.start < end_at and occurrence.end > start_at):
                continue
            entry = occurrence.entry
            if getattr(entry, 'is_booking', False):
                found.append((occurrence, None))
                continue
            if set(entry.allocation_ids) & locked:
                continue
            other = (entry.subject.casefold(), frozenset(name.casefold() for name in entry.teachers))
            if other != lesson:
                found.append((occurrence, entry))
    if not found:
        return
    occurrence, entry = min(found, key=lambda item: (item[0].date, item[0].start))
    when = f'em {shown_date(occurrence.date)}, das {occurrence.start:%H:%M} às {occurrence.end:%H:%M}'
    if entry is None:
        message = f'O espaço {first.space.name} tem um agendamento aprovado {when}. Escolha outro espaço ou horário.'
    else:
        message = (
            f'O espaço {first.space.name} está ocupado pela aula de {entry.subject} ({entry.group_label}) {when}. '
            'Escolha outro espaço ou horário.'
        )
    raise ValidationError(message, code='conflict')


def dates_from(start, end):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def slot_text(start, end):
    return f'{start:%H:%M} às {end:%H:%M}'


@dataclass
class RecurrenceChange:
    """Alocação da aula, a versão que a substitui no corte e as exceções que passam a ela."""

    current: object
    version: object
    teachers: list
    moved: list = field(default_factory=list)

    def execute(self, cut):
        """Encerra a alocação na véspera do corte, grava a versão nova e move as exceções."""
        current, version = self.current, self.version
        previous = current.audit_values()
        current.valid_until = cut - timedelta(days=1)
        current.full_clean(exclude=['space'])
        current.save(update_fields=['valid_until'])
        version.full_clean(exclude=['space'])
        version.save()
        version.set_teachers(self.teachers, new=True)
        ClassOffering.objects.record(version.semester, version.subject, version.class_group)
        moved_ids = [exception.pk for exception in self.moved]
        AllocationException.objects.filter(pk__in=moved_ids).update(allocation=version)
        for exception in self.moved:
            AuditLog.objects.record(
                catalog.UPDATE,
                catalog.SPACE_ALLOCATION_EXCEPTION,
                resource_id=exception.pk,
                old_values={'alocacao': current.pk},
                new_values={'alocacao': version.pk},
                metadata={'data': iso(exception.date), 'a_partir_de': iso(cut)},
            )
        after = version.audit_values()
        changed = [key for key in ('dia', 'horario', 'espaco', 'docentes') if previous[key] != after[key]]
        AuditLog.objects.record(
            catalog.UPDATE,
            catalog.SPACE_ALLOCATION,
            resource_id=current.pk,
            old_values={key: previous[key] for key in changed},
            new_values={key: after[key] for key in changed},
            metadata=previous | {
                'vigente_ate': iso(current.valid_until),
                'a_partir_de': iso(cut),
                'nova_alocacao': version.pk,
                'excecoes_transferidas': sorted(iso(exception.date) for exception in self.moved),
            },
        )


@dataclass
class EndingPlan:
    """Encerramento conferido de uma aula: a data, as alocações do bloco e o que some."""

    cut: object
    allocations: list
    executor: object = None

    @property
    def lesson(self):
        return self.allocations[0]

    @property
    def removed(self):
        """Quantas aulas deixam de existir, sem contar as ocorrências já canceladas."""
        first = self.lesson
        cancelled = {
            day for _, day in AllocationException.objects.cancelled([first.pk], self.cut, first.ends)
        }
        return sum(1 for day in dates_from(self.cut, first.ends) if first.occurs_on(day) and day not in cancelled)

    @property
    def removed_text(self):
        count = self.removed
        return '1 aula' if count == 1 else f'{count} aulas'

    def execute(self):
        """Grava o fim da vigência de cada alocação do bloco e registra a auditoria."""
        ended = self.removed
        for allocation in self.allocations:
            previous = allocation.audit_values()
            allocation.valid_until = self.cut - timedelta(days=1)
            allocation.full_clean(exclude=['space'])
            allocation.save(update_fields=['valid_until'])
            AuditLog.objects.record(
                catalog.UPDATE,
                catalog.SPACE_ALLOCATION,
                resource_id=allocation.pk,
                old_values={'vigente_ate': previous['vigente_ate']},
                new_values={'vigente_ate': iso(allocation.valid_until)},
                metadata=previous | {
                    'a_partir_de': iso(self.cut),
                    'aulas_encerradas': ended,
                },
            )


@dataclass
class RecurrenceCreation:
    """Uma alocação de uma aula cadastrada no sistema, sem alocação atual que ela substitua."""

    version: object
    teachers: list
    current: object = None
    moved: list = field(default_factory=list)

    def execute(self, start):
        """Grava a alocação, os docentes e a oferta da disciplina para a turma."""
        version = self.version
        version.full_clean(exclude=['space'])
        version.save()
        version.set_teachers(self.teachers, new=True)
        ClassOffering.objects.record(version.semester, version.subject, version.class_group)

    def record(self, created_ids):
        """Registra a criação só depois de gravar o bloco, para cada registro citar os demais."""
        version = self.version
        values = version.audit_values()
        AuditLog.objects.record(
            catalog.CREATE,
            catalog.SPACE_ALLOCATION,
            resource_id=version.pk,
            new_values={key: values[key] for key in ('turma', 'disciplina', 'dia', 'horario', 'espaco', 'docentes')},
            metadata={
                'semestre': values['semestre'],
                'origem': version.origin,
                'vigente_desde': values['vigente_desde'],
                'vigente_ate': values['vigente_ate'],
                'outras_alocacoes': [pk for pk in created_ids if pk != version.pk],
            },
        )


@dataclass
class RecurrenceAddition(RecurrenceCreation):
    """Faixa a mais na alteração, que herda as ocorrências canceladas a partir do corte."""

    copied: list = field(default_factory=list)
    executor: object = None

    def execute(self, cut):
        super().execute(cut)
        for day in self.copied:
            exception = AllocationException.objects.create(
                allocation=self.version, date=day, kind=AllocationException.Kind.CANCELLED, created_by=self.executor,
            )
            AuditLog.objects.record(
                catalog.CANCEL,
                catalog.SPACE_ALLOCATION_EXCEPTION,
                resource_id=exception.pk,
                new_values={'tipo': exception.kind, 'data': iso(day)},
                metadata=self.version.audit_values() | {'a_partir_de': iso(cut)},
            )


@dataclass
class RecurrenceRemoval:
    """Faixa que deixa a aula na alteração que diminui a duração: só é encerrada."""

    current: object

    def execute(self, cut):
        current = self.current
        previous = current.audit_values()
        current.valid_until = cut - timedelta(days=1)
        current.full_clean(exclude=['space'])
        current.save(update_fields=['valid_until'])
        AuditLog.objects.record(
            catalog.UPDATE,
            catalog.SPACE_ALLOCATION,
            resource_id=current.pk,
            old_values={'vigente_ate': previous['vigente_ate']},
            new_values={'vigente_ate': iso(current.valid_until)},
            metadata=previous | {'a_partir_de': iso(cut), 'faixa_removida': True},
        )


@dataclass(frozen=True)
class LessonSummary:
    """Disciplina e turma de uma aula, como o resumo do cadastro mostra."""

    subject: str
    group: str


@dataclass(frozen=True)
class RecurrenceSummary:
    """Dia, horário, espaço e docentes de uma aula, como o resumo da alteração mostra."""

    weekday: str
    start: object
    end: object
    space: str
    teachers: tuple

    @property
    def text(self):
        parts = [self.text_without_space, self.space or 'Sem espaço']
        return ', '.join(parts)

    @property
    def text_without_space(self):
        """O dia e o horário, para o resumo que mostra o espaço em linha própria."""
        return f'{Weekday(self.weekday).label}, das {slot_text(self.start, self.end)}'


def summary_of(allocations, teachers):
    first, last = allocations[0], allocations[-1]
    return RecurrenceSummary(
        weekday=first.weekday,
        start=first.time_slot.start_time,
        end=last.time_slot.end_time,
        space=first.space.name if first.space else '',
        teachers=tuple(teacher.name for teacher in teachers),
    )


@dataclass
class RecurrencePlan:
    """Recorrência conferida; na criação não há alocação atual e o resumo de antes fica vazio."""

    cut: object
    changes: list
    executor: object = None
    removals: list = field(default_factory=list)

    @property
    def lesson(self):
        return self.changes[0].current

    @property
    def currents(self):
        """Alocações atuais da aula, as substituídas e as encerradas, na ordem das faixas."""
        found = [change.current for change in self.changes if change.current is not None]
        found += [removal.current for removal in self.removals]
        return sorted(found, key=lambda item: item.time_slot.start_time)

    @property
    def locked_ids(self):
        """Alocações da própria aula, que a conferência deixa de fora; na criação não há nenhuma."""
        return [item.pk for item in self.currents]

    @property
    def before(self):
        if self.lesson is None:
            return None
        return summary_of(self.currents, sorted(self.lesson.teachers.all(), key=lambda item: item.name))

    @property
    def after(self):
        return summary_of([change.version for change in self.changes], self.changes[0].teachers)

    @property
    def lesson_summary(self):
        """Disciplina e turma da aula, lidas da alocação nova."""
        version = self.changes[0].version
        return LessonSummary(subject=version.subject.name, group=str(version.class_group))

    @property
    def period_text(self):
        """Período em que a recorrência vale, como o resumo mostra."""
        version = self.changes[0].version
        if version.valid_until is None:
            return f'De {shown_date(version.starts)} até o fim do semestre, em {shown_date(version.ends)}'
        return f'De {shown_date(version.starts)} a {shown_date(version.valid_until)}'

    @property
    def occurrence_count(self):
        """Quantas aulas a recorrência gera no período, sem contar as canceladas."""
        version = self.changes[0].version
        moved = set(self.moved_dates)
        return sum(1 for day in dates_from(self.cut, version.ends) if version.occurs_on(day) and day not in moved)

    @property
    def occurrence_text(self):
        count = self.occurrence_count
        return '1 aula' if count == 1 else f'{count} aulas'

    @property
    def moved_dates(self):
        return sorted({exception.date for change in self.changes for exception in change.moved})

    def load_exceptions(self):
        """Move as exceções a partir do corte e recusa a que não é ocorrência da versão nova."""
        if not self.locked_ids:
            return
        by_allocation = {}
        for exception in AllocationException.objects.filter(
            allocation__in=self.locked_ids, date__gte=self.cut,
        ).order_by('date'):
            by_allocation.setdefault(exception.allocation_id, []).append(exception)
        lost = set()
        replaced = [change for change in self.changes if change.current is not None]
        for change in replaced:
            change.moved = by_allocation.get(change.current.pk, [])
            lost |= {exception.date for exception in change.moved if not change.version.occurs_on(exception.date)}
        copied = sorted({exception.date for exception in replaced[0].moved})
        for change in self.changes:
            if change.current is None:
                change.copied = copied
                change.executor = self.executor
        if lost:
            dates = ', '.join(shown_date(day) for day in sorted(lost))
            raise ValidationError(
                f'As ocorrências canceladas de {dates} não são datas da nova recorrência. '
                'Mantenha o dia da semana ou escolha uma data de início posterior a elas.',
                code='exceptions',
            )


def teacher_of(user):
    """Docente com nome igual ao `username`, sem caixa, ou None."""
    if not user.is_active or not user.username:
        return None
    return Teacher.objects.filter(name__iexact=user.username).first()


def manages(user, teacher_names):
    """Pode quem tem `ENSALAMENTO.CANCELAR_OCORRENCIA` e o docente da aula, pelo `username`."""
    if user.has_perm(permissions.SPACE_ALLOCATION_CANCEL_OCCURRENCE):
        return True
    if not user.is_active or not user.username:
        return False
    return user.username.casefold() in {name.casefold() for name in teacher_names}


class Allocation(TenantAwareModel):
    """Ocupação recorrente; alocações de mesmo espaço e horário são aula compartilhada, e não conflito."""

    semester = models.ForeignKey(
        Semester, on_delete=models.PROTECT, related_name='allocations', verbose_name='semestre',
    )
    class_group = models.ForeignKey(
        ClassGroup, on_delete=models.PROTECT, related_name='allocations', verbose_name='turma',
    )
    subject = models.ForeignKey(
        Subject, on_delete=models.PROTECT, related_name='allocations', verbose_name='disciplina',
    )
    space = models.ForeignKey(
        Space, on_delete=models.PROTECT, related_name='allocations', null=True, blank=True, verbose_name='espaço',
    )
    teachers = models.ManyToManyField(
        Teacher, through='AllocationTeacher', related_name='allocations', blank=True, verbose_name='docentes',
    )
    weekday = models.CharField('dia da semana', max_length=8, choices=Weekday.choices)
    time_slot = models.ForeignKey(
        TimeSlot, on_delete=models.PROTECT, related_name='allocations', verbose_name='faixa de horário',
    )
    origin = models.CharField('origem', max_length=9, choices=Origin.choices, default=Origin.IMPORTED)
    valid_from = models.DateField('vigente desde', null=True, blank=True)
    valid_until = models.DateField('vigente até', null=True, blank=True)

    objects = AllocationManager()

    class Meta:
        verbose_name = 'alocação'
        verbose_name_plural = 'alocações'
        ordering = ['weekday', 'time_slot__start_time', 'class_group__label']
        constraints = [
            models.UniqueConstraint(
                fields=['semester', 'class_group', 'weekday', 'time_slot', 'subject', 'valid_from'],
                name='allocation_unique',
                nulls_distinct=False,
                violation_error_message='Esta turma já tem esta disciplina nesta faixa de horário deste dia.',
            ),
        ]
        indexes = [
            models.Index(fields=['semester', 'space', 'weekday'], name='allocation_space_idx'),
            models.Index(fields=['semester', 'weekday', 'time_slot'], name='allocation_slot_idx'),
            models.Index(fields=['semester', 'class_group'], name='allocation_group_idx'),
        ]

    def __str__(self):
        return f'{self.semester} {self.get_weekday_display()} {self.time_slot} {self.subject}'

    def clean(self):
        super().clean()
        if self.time_slot_id and self.semester_id and self.time_slot.semester_id != self.semester_id:
            raise ValidationError(
                {'time_slot': ValidationError('A faixa de horário é de outro semestre.', code='other_semester')},
            )

    def occurs_on(self, day):
        """Diz se a regra semanal ocorre na data, pelo dia, pelo período e pela vigência."""
        return (
            day.weekday() < len(WEEKDAY_ORDER)
            and WEEKDAY_ORDER[day.weekday()] == self.weekday
            and self.semester.contains(day)
            and (self.valid_from is None or self.valid_from <= day)
            and (self.valid_until is None or day <= self.valid_until)
        )

    @property
    def is_versioned(self):
        """Diz se a alocação faz parte de uma recorrência alterada no sistema."""
        return self.valid_from is not None or self.valid_until is not None

    @property
    def starts(self):
        """Primeira data da vigência: o início dela ou, sem ele, o do semestre."""
        return self.valid_from or self.semester.start_date

    @property
    def ends(self):
        """Última data da vigência: o fim dela ou, sem ele, o do semestre."""
        return self.valid_until or self.semester.end_date

    def update_details(self, space, teachers):
        """Atualiza o espaço e os docentes, os únicos campos fora da identidade."""
        names = teacher_names(teachers)
        current_names = teacher_names(self.teachers.all())
        changes = {}
        if (self.space.name if self.space else None) != (space.name if space else None):
            changes['space'] = [self.space.name if self.space else None, space.name if space else None]
        if current_names != names:
            changes['teachers'] = [current_names, names]
        if not changes:
            return 'unchanged', {}
        with transaction.atomic():
            if 'space' in changes:
                self.space = space
                self.save(update_fields=['space'])
            if 'teachers' in changes:
                self.set_teachers(teachers)
                public_cache.invalidate_on_commit()
        return 'update', changes

    def set_teachers(self, teachers, new=False):
        """Grava os docentes da aula pela tabela da relação, com as instâncias já carregadas.

        O `teachers.set` monta as linhas só com os identificadores, e a conferência de campus consultaria o
        banco por aula e por docente. `new` dispensa a leitura dos docentes atuais da aula recém-gravada.
        """
        teachers = {teacher.pk: teacher for teacher in teachers}
        links = AllocationTeacher.objects.filter(allocation=self)
        current = set() if new else set(links.values_list('teacher_id', flat=True))
        if current - set(teachers):
            links.exclude(teacher_id__in=teachers).delete()
        AllocationTeacher.objects.bulk_create(
            AllocationTeacher(allocation=self, teacher=teacher) for pk, teacher in teachers.items() if pk not in current
        )
        getattr(self, '_prefetched_objects_cache', {}).pop('teachers', None)

    def audit_values(self):
        """Identificação da alocação para o registro de auditoria, em valores canônicos."""
        return {
            'alocacao': self.pk,
            'semestre': self.semester.code,
            'disciplina': self.subject.name,
            'turma': str(self.class_group),
            'dia': self.weekday,
            'horario': str(self.time_slot),
            'espaco': self.space.name if self.space else None,
            'docentes': teacher_names(self.teachers.all()),
            'vigente_desde': iso(self.valid_from),
            'vigente_ate': iso(self.valid_until),
        }


class AllocationTeacher(TenantAwareModel):
    """Docente de uma aula, com o campus para que `teachers.add` e `teachers.set` passem pelas conferências.

    Ocupa a tabela da relação automática que substituiu, com as mesmas colunas e a mesma unicidade.
    """

    allocation = models.ForeignKey(Allocation, on_delete=models.CASCADE, verbose_name='aula')
    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, verbose_name='docente')

    class Meta:
        db_table = 'schedule_allocation_teachers'
        verbose_name = 'docente da aula'
        verbose_name_plural = 'docentes das aulas'
        constraints = [
            models.UniqueConstraint(
                fields=['allocation', 'teacher'], name='schedule_allocation_teac_allocation_id_teacher_id_2917948b_uniq',
            ),
        ]


class ClassOfferingManager(TenantManager):
    def record(self, semester, subject, class_group):
        """Cria a oferta quando falta e sincroniza os docentes com as alocações atuais."""
        with transaction.atomic():
            offering, _ = self.get_or_create(semester=semester, subject=subject, class_group=class_group)
            offering.sync_assignments()
            return offering

    def record_many(self, semester, pairs):
        """`record` de vários pares de disciplina e turma, com poucas consultas."""
        pairs = set(pairs)
        if not pairs:
            return []
        with transaction.atomic():
            self.bulk_create(
                [self.model(semester=semester, subject_id=subject, class_group_id=group) for subject, group in pairs],
                ignore_conflicts=True,
            )
            offerings = [
                offering
                for offering in self.filter(
                    semester=semester,
                    subject_id__in={subject for subject, _ in pairs},
                    class_group_id__in={group for _, group in pairs},
                )
                if (offering.subject_id, offering.class_group_id) in pairs
            ]
            sync_offerings(semester.pk, offerings)
            public_cache.invalidate_on_commit()
            return offerings


class ClassOffering(TenantAwareModel):
    """Oferta de uma disciplina para uma turma num semestre, nunca excluída automaticamente."""

    semester = models.ForeignKey(
        Semester, on_delete=models.PROTECT, related_name='offerings', verbose_name='semestre',
    )
    subject = models.ForeignKey(
        Subject, on_delete=models.PROTECT, related_name='offerings', verbose_name='disciplina',
    )
    class_group = models.ForeignKey(
        ClassGroup, on_delete=models.PROTECT, related_name='offerings', verbose_name='turma',
    )

    objects = ClassOfferingManager()

    class Meta:
        verbose_name = 'oferta de disciplina'
        verbose_name_plural = 'ofertas de disciplina'
        ordering = ['semester__code', 'subject__name', 'class_group__label']
        constraints = [
            models.UniqueConstraint(
                fields=['semester', 'subject', 'class_group'],
                name='class_offering_unique',
                violation_error_message='Esta turma já tem esta disciplina neste semestre.',
            ),
        ]
        indexes = [models.Index(fields=['semester', 'class_group'], name='class_offering_group_idx')]

    def __str__(self):
        return f'{self.semester} {self.subject} {self.class_group}'

    def current_allocations(self):
        """Alocações atuais da oferta: a mesma tripla e sem fim de vigência."""
        return Allocation.objects.filter(
            semester=self.semester_id, subject=self.subject_id, class_group=self.class_group_id, valid_until__isnull=True,
        )

    def sync_assignments(self):
        """Marca os docentes como atuais ou históricos, sem nunca excluir vínculo."""
        sync_offerings(self.semester_id, [self])


def sync_offerings(semester_id, offerings):
    """Sincroniza em conjunto os vínculos de docente de várias ofertas do semestre."""
    by_pair = {(offering.subject_id, offering.class_group_id): offering.pk for offering in offerings}
    if not by_pair:
        return
    present = {
        (by_pair[(subject, group)], teacher)
        for subject, group, teacher in Allocation.objects.filter(
            semester=semester_id,
            subject_id__in={subject for subject, _ in by_pair},
            class_group_id__in={group for _, group in by_pair},
            valid_until__isnull=True,
            teachers__isnull=False,
        ).values_list('subject_id', 'class_group_id', 'teachers')
        if (subject, group) in by_pair
    }
    TeachingAssignment.objects.bulk_create(
        [TeachingAssignment(offering_id=offering, teacher_id=teacher, is_current=True) for offering, teacher in present],
        ignore_conflicts=True,
    )
    current, former = [], []
    for pk, offering, teacher, is_current in TeachingAssignment.objects.filter(
        offering__in=by_pair.values(),
    ).values_list('pk', 'offering_id', 'teacher_id', 'is_current'):
        if ((offering, teacher) in present) != is_current:
            (current if not is_current else former).append(pk)
    if current:
        TeachingAssignment.objects.filter(pk__in=current).update(is_current=True)
    if former:
        TeachingAssignment.objects.filter(pk__in=former).update(is_current=False)
    public_cache.invalidate_on_commit()


class TeachingAssignmentQuerySet(TenantQuerySet):
    def available(self, semester, teacher=None, subject=None, class_group=None):
        """Vínculos atuais de docente, disciplina e turma do semestre, numa consulta."""
        queryset = self.filter(is_current=True, offering__semester=semester)
        if teacher is not None:
            queryset = queryset.filter(teacher=teacher)
        if subject is not None:
            queryset = queryset.filter(offering__subject=subject)
        if class_group is not None:
            queryset = queryset.filter(offering__class_group=class_group)
        return queryset.select_related('teacher', 'offering__subject', 'offering__class_group__course')

    def is_available(self, semester, teacher, subject, class_group):
        """Diz se a combinação é um vínculo atual do semestre."""
        return self.available(semester, teacher, subject, class_group).exists()


class TeachingAssignment(TenantAwareModel):
    """Vínculo de docente com a oferta; `is_current=False` é histórico, e não responsabilidade pela disciplina."""

    offering = models.ForeignKey(
        ClassOffering, on_delete=models.PROTECT, related_name='assignments', verbose_name='oferta',
    )
    teacher = models.ForeignKey(
        Teacher, on_delete=models.PROTECT, related_name='assignments', verbose_name='docente',
    )
    is_current = models.BooleanField('atual', default=True)

    objects = TenantManager.from_queryset(TeachingAssignmentQuerySet)()

    class Meta:
        verbose_name = 'docente da oferta'
        verbose_name_plural = 'docentes das ofertas'
        ordering = ['teacher__name']
        constraints = [
            models.UniqueConstraint(
                fields=['offering', 'teacher'],
                name='teaching_assignment_unique',
                violation_error_message='Este docente já está nesta oferta.',
            ),
        ]
        indexes = [models.Index(fields=['teacher', 'offering'], name='assignment_teacher_idx')]

    def __str__(self):
        return f'{self.teacher} {self.offering}'


class AllocationExceptionManager(TenantManager):
    def cancelled(self, allocation_ids, start_date, end_date):
        """Pares (alocação, data) cancelados no intervalo, o filtro único das telas de ocupação."""
        allocation_ids = list(allocation_ids)
        if not allocation_ids:
            return set()
        return set(
            self.filter(
                allocation__in=allocation_ids,
                date__range=(start_date, end_date),
                kind=AllocationException.Kind.CANCELLED,
            ).values_list('allocation_id', 'date'),
        )

    def cancel(self, allocation_ids, day, executor):
        """Cancela a ocorrência das alocações na data, conferindo todas antes de gravar."""
        allocation_ids = sorted(set(allocation_ids))
        with transaction.atomic():
            locked = list(
                Allocation.objects.select_for_update(of=('self',))
                .filter(pk__in=allocation_ids)
                .select_related('semester', 'subject', 'time_slot', 'space', 'class_group__course')
                .prefetch_related('teachers')
                .order_by('pk'),
            )
            if not allocation_ids or len(locked) != len(allocation_ids):
                raise ValidationError('A aula informada não existe. Atualize a Grade.', code='missing')
            shown = date_format(day, 'SHORT_DATE_FORMAT')
            for allocation in locked:
                if not manages(executor, [teacher.name for teacher in allocation.teachers.all()]):
                    raise ValidationError(
                        'Só um docente da aula ou quem tem permissão cancela esta ocorrência.',
                        code='not_allowed',
                    )
                if not allocation.occurs_on(day):
                    raise ValidationError(
                        f'A aula não acontece em {shown}. Escolha uma data da aula.', code='not_occurrence',
                    )
            if self.filter(allocation__in=locked, date=day).exists():
                raise ValidationError(f'A ocorrência de {shown} já está cancelada.', code='already_cancelled')
            created = []
            for allocation in locked:
                exception = self.create(
                    allocation=allocation, date=day, kind=AllocationException.Kind.CANCELLED, created_by=executor,
                )
                AuditLog.objects.record(
                    catalog.CANCEL,
                    catalog.SPACE_ALLOCATION_EXCEPTION,
                    resource_id=exception.pk,
                    new_values={'tipo': exception.kind, 'data': iso(day)},
                    metadata=allocation.audit_values(),
                )
                created.append(exception)
            return created


class AllocationException(TenantAwareModel):
    """Cancelamento de uma ocorrência; sobrevive à reimportação porque a alocação é reaproveitada."""

    class Kind(models.TextChoices):
        CANCELLED = 'CANCELADA', 'Cancelada'

    allocation = models.ForeignKey(
        Allocation, on_delete=models.PROTECT, related_name='exceptions', verbose_name='alocação',
    )
    date = models.DateField('data')
    kind = models.CharField('tipo', max_length=9, choices=Kind.choices, default=Kind.CANCELLED)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+', verbose_name='registrada por',
    )
    created_at = models.DateTimeField('registrada em', auto_now_add=True)

    objects = AllocationExceptionManager()

    class Meta:
        verbose_name = 'exceção do ensalamento'
        verbose_name_plural = 'exceções do ensalamento'
        ordering = ['-created_at', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['allocation', 'date'],
                name='allocation_exception_unique',
                violation_error_message='Esta ocorrência já tem uma exceção.',
            ),
        ]

    def __str__(self):
        return f'{self.allocation} {self.date} {self.get_kind_display()}'


def decision_values(decision):
    """Valores canônicos de uma decisão, para o registro de auditoria da importação."""
    if decision is None:
        return {}
    return {
        'nome_encontrado': decision.found_name,
        'decisao': decision.kind,
        'espaco': decision.space.name if decision.space_id else (decision.target_name or None),
    }


class SpaceDecisionManager(TenantManager):
    """Decisões de espaço aplicadas só na confirmação, sem tocar o cadastro de espaços."""

    def locked_import(self, importation):
        """Trava a importação sem esperar, recusando a que tem operação pendente."""
        from imports.models import Import

        current = Import.objects.get(pk=importation.pk).lock_idle()
        if current.status not in (Import.Status.VALIDATED, Import.Status.PENDING):
            raise ValidationError(
                f'Esta importação está {current.get_status_display().lower()} e não aceita decisões de espaço.',
                code='decision_closed',
            )
        return current

    def check_permissions(self, executor, required):
        if any(not executor.has_perm(code) for code in required):
            raise ValidationError(SPACE_PERMISSION_MESSAGE, code='space_permission')

    def decide(self, importation, found_name, kind, executor, space=None, target_name=''):
        """Grava a decisão do nome encontrado, substituindo a anterior, e devolve a decisão."""
        from schedule import spaces

        with transaction.atomic():
            current = self.locked_import(importation)
            resolution = spaces.classify_import(current)
            entry = resolution.found.get(spaces.key_of(normalize_name(found_name) or ''))
            if entry is None or kind not in spaces.options_of(entry):
                raise ValidationError('Esta decisão não se aplica a este espaço.', code='decision_invalid')
            target_name = normalize_name(target_name) or ''
            if kind == self.model.Kind.SAME:
                target = resolution.found.get(spaces.key_of(target_name)) if target_name else None
                if (space is None) == (target is None):
                    raise ValidationError('Escolha o espaço que é o mesmo.', code='decision_target')
                if target is not None and (target.key == entry.key or target.outcome != spaces.CREATE):
                    raise ValidationError('O espaço escolhido não será cadastrado por esta importação.', code='decision_target')
                if target is not None:
                    target_name = target.name
            else:
                space, target_name = None, ''
            self.check_permissions(executor, spaces.decision_permissions(entry, kind, space, target_name))
            previous = self.filter(importation=current, found_name__iexact=entry.name).select_related('space').first()
            old_values = decision_values(previous)
            if previous is not None:
                previous.delete()
            decision = self.create(
                importation=current, found_name=entry.name, kind=kind, space=space,
                target_name=target_name, decided_by=executor,
            )
            AuditLog.objects.record(
                catalog.UPDATE,
                catalog.SPACE_ALLOCATION_IMPORT,
                resource_id=current.pk,
                old_values=old_values,
                new_values=decision_values(decision),
            )
            return decision

    def withdraw(self, importation, found_name, executor):
        """Desfaz a decisão do nome encontrado, que volta a ser classificado sem ela."""
        from schedule import spaces

        with transaction.atomic():
            current = self.locked_import(importation)
            decision = self.filter(
                importation=current, found_name__iexact=normalize_name(found_name) or '',
            ).select_related('space').first()
            if decision is None:
                raise ValidationError('Este espaço não tem decisão para desfazer.', code='decision_missing')
            entry = spaces.classify_import(current).found.get(spaces.key_of(decision.found_name))
            if entry is not None:
                required = spaces.decision_permissions(entry, decision.kind, decision.space, decision.target_name)
                self.check_permissions(executor, required)
            AuditLog.objects.record(
                catalog.UPDATE,
                catalog.SPACE_ALLOCATION_IMPORT,
                resource_id=current.pk,
                old_values=decision_values(decision),
            )
            decision.delete()


class SpaceDecision(TenantAwareModel):
    """Decisão sobre um nome encontrado, aplicada só na confirmação."""

    class Kind(models.TextChoices):
        NEW = 'NOVO', 'É um espaço novo'
        SAME = 'ASSOCIAR', 'É o mesmo que'
        REACTIVATE = 'REATIVAR', 'Reativar'

    importation = models.ForeignKey(
        'imports.Import', on_delete=models.CASCADE, related_name='space_decisions', verbose_name='importação',
    )
    found_name = models.CharField('nome encontrado', max_length=200)
    kind = models.CharField('decisão', max_length=8, choices=Kind.choices)
    space = models.ForeignKey(
        Space, on_delete=models.CASCADE, related_name='decisions', null=True, blank=True, verbose_name='espaço',
    )
    target_name = models.CharField('nome de destino', max_length=200, blank=True, default='')
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+', verbose_name='decidida por',
    )
    decided_at = models.DateTimeField('decidida em', auto_now=True)

    objects = SpaceDecisionManager()

    class Meta:
        verbose_name = 'decisão de espaço'
        verbose_name_plural = 'decisões de espaço'
        ordering = ['found_name']
        constraints = [
            models.UniqueConstraint('importation', Lower('found_name'), name='space_decision_unique_ci'),
        ]

    def __str__(self):
        return f'{self.found_name}: {self.get_kind_display()}'
