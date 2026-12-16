# Tenant e herança de models

## 1. Model `Tenant`

**Proposta.** Novo app `tenancy`, registrado em `INSTALLED_APPS` antes de `accounts`.

```python
class Tenant(models.Model):
    """Campus atendido pela plataforma; o slug é o rótulo do subdomínio."""

    name = models.CharField('nome', max_length=150)              # "IFNMG – Campus Salinas"
    short_name = models.CharField('sigla', max_length=30)        # "Salinas"
    slug = models.SlugField('slug', max_length=40, unique=True)  # "salinas"
    custom_domain = models.CharField('domínio próprio', max_length=253, null=True, blank=True, unique=True)
    is_active = models.BooleanField('ativo', default=True)
    logo = models.ImageField(..., null=True, blank=True)        # ver seção 6 de seguranca-e-isolamento.md
    primary_color = models.CharField(max_length=7, blank=True)
    email_sender_name = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(slug__regex=r'^[a-z][a-z0-9-]{1,38}[a-z0-9]$'), name='tenant_slug_format'),
            models.UniqueConstraint(Lower('slug'), name='tenant_slug_unique_ci'),
        ]
```

Diferenças em relação ao exemplo do pedido:

| Campo do pedido | Proposta | Motivo |
|---|---|---|
| `domain` obrigatório e único | **removido**; o domínio do campus é derivado: `f'{slug}.{DJANGO_TENANT_BASE_DOMAIN}'`. `custom_domain` opcional para o futuro | Guardar o domínio completo duplica o slug, cria duas fontes de verdade e quebra ao trocar o domínio base (homologação × produção) |
| — | `short_name`, `logo`, `primary_color`, `email_sender_name` | Substituem os textos fixos de Salinas ([diagnóstico, seção 8](diagnostico-atual.md#8-identidade-do-campus-salinas-fixa-no-código)) |
| — | `tenant_slug_format` | Slug válido como rótulo DNS (minúsculas, dígitos, hífen; 3–40 caracteres) |
| — | slugs reservados | Validados no `clean()`: `admin`, `www`, `api`, `static`, `media`, `mail`, `smtp`, `ftp`, `status`, `app`, `ws`, `assets`, `docs`, `suporte`, `ajuda` |

O slug é **imutável depois do primeiro acesso** ao campus (troca quebra links de e-mail, favoritos e ICS assinados). Mudança de slug, se necessária, é operação da plataforma, com redirecionamento 301 do slug antigo (campo `previous_slugs` ou tabela `TenantAlias`, fase futura).

`Tenant` **não** herda `TenantAwareModel` e não é filtrado.

## 2. Classe abstrata `TenantAwareModel`

```python
class TenantAwareModel(models.Model):
    tenant = models.ForeignKey(
        'tenancy.Tenant', on_delete=models.PROTECT, related_name='+', editable=False, verbose_name='campus',
    )

    objects = TenantManager()          # primeiro manager declarado = manager padrão (filtrado)
    all_tenants = UnscopedManager()    # sem filtro; só funciona dentro de platform_scope()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self._assign_and_check_tenant()   # preenche pelo contexto; recusa outro tenant; confere FKs
        super().save(*args, **kwargs)
```

Pontos de projeto:

- **`related_name='+'`**: não cria `tenant.space_set`, `tenant.booking_set` etc. Acesso reverso a partir do tenant seria um caminho sem filtro e sem necessidade.
- **`on_delete=PROTECT`**: campus não é apagado com dados; é desativado ([provisionamento](provisionamento-de-tenants.md#7-desativação-e-exclusão)).
- **`editable=False`**: o campo não aparece em nenhum `ModelForm`; nenhum formulário aceita `tenant` vindo do usuário.
- **Imutável**: `save()` com `pk` existente recusa mudança de `tenant_id`; `TenantQuerySet.update()` recusa a chave `tenant`/`tenant_id`.
- **Índice**: a FK já cria índice em `tenant_id`; os índices compostos existentes ganham `tenant` como primeira coluna quando a consulta típica filtra por ele (seção 5).
- Detalhes do manager e do contexto estão em [filtro-global-e-tenant-context.md](filtro-global-e-tenant-context.md).

### 2.1 Validação de FKs na escrita

`_assign_and_check_tenant()` percorre os campos `ForeignKey`/`OneToOneField` concretos do model cujo destino também é `TenantAwareModel` e recusa (`CrossTenantReference`, subclasse de `ValidationError`) quando o objeto relacionado pertence a outro tenant:

- se o objeto relacionado está em cache na instância (o caso normal: `booking.space = space`), compara `space.tenant_id` sem consulta;
- se só o `*_id` foi atribuído, consulta `Related._base_manager.filter(pk=…, tenant_id=self.tenant_id).exists()`.

O custo é de zero a uma consulta por FK atribuída só pelo id. FKs para models globais (`User`) não são verificadas aqui; o vínculo do usuário com o campus é regra de negócio própria ([usuários](usuarios-e-autorizacao.md#5-regras-que-passam-a-considerar-o-vínculo)).

## 3. Classificação dos models

Legenda da coluna **Herda?**: **Sim** = herda `TenantAwareModel`; **Não** = global; **Especial** = tem `tenant`, mas com regra própria.

### 3.1 Pertencentes a um campus

| Model | App | Responsabilidade | Relacionamentos | Herda? | Justificativa | Impacto |
|---|---|---|---|---|---|---|
| `Semester` | schedule | Semestre letivo e período | ← TimeSlot, Allocation, ClassOffering | Sim | Cada campus tem seu calendário | `code unique` → `(tenant, code)`; `SemesterManager` deriva de `TenantManager` |
| `Space` | schedule | Espaço físico | → Import (`source_import`); ← SpaceName, Allocation, BookingRequest, Booking, SpaceDecision | Sim (via `NamedRecord`) | Prédios são do campus | `space_name_unique_ci` → `(tenant, Lower(name))`; `named()`/`refuse_taken()` passam a ser por campus |
| `SpaceName` | schedule | Grafias de um espaço | → Space (CASCADE) | Sim (desnormalizado) | Filho de Space; unicidade do apelido precisa ser por campus | `space_alias_unique_ci` → `(tenant, Lower(name))`; `save_names` usa `bulk_create` (preenche tenant) |
| `Teacher` | schedule | Docente (nome) | ← Allocation (M2M), TeachingAssignment | Sim (via `NamedRecord`) | O mesmo nome pode existir em dois campi; o vínculo com o usuário é por `username` (ADR 8 do projeto) | `teacher_name_unique_ci` → `(tenant, Lower(name))` |
| `Course` | schedule | Curso | ← ClassGroup | Sim (via `NamedRecord`) | Oferta é do campus | `course_name_unique_ci` → por tenant |
| `Subject` | schedule | Disciplina | ← Allocation, ClassOffering | Sim (via `NamedRecord`) | Idem | `subject_name_unique_ci` → por tenant |
| `ClassGroup` | schedule | Turma de um curso | → Course | Sim (desnormalizado) | Filtro direto sem join; FK conferida | `class_group_label_unique_ci` mantém `(course, Lower(label))` (já implica o tenant) |
| `TimeSlot` | schedule | Faixa de horário do semestre | → Semester | Sim (desnormalizado) | Idem | `time_slot_unique` mantido |
| `Allocation` | schedule | Aula recorrente | → Semester, ClassGroup, Subject, Space, TimeSlot; M2M Teacher | Sim | Núcleo do ensalamento | Índices ganham `tenant` à frente; M2M vira through explícito (3.4) |
| `AllocationTeacher` (novo) | schedule | Through de `Allocation.teachers` | → Allocation, Teacher | Sim | A tabela automática não tem `save()` próprio nem tenant | Migration que preserva `schedule_allocation_teachers` (`db_table` igual) |
| `ClassOffering` | schedule | Oferta de disciplina para turma | → Semester, Subject, ClassGroup | Sim | — | `bulk_create(ignore_conflicts=True)` passa pelo `TenantQuerySet` |
| `TeachingAssignment` | schedule | Docente × oferta | → ClassOffering, Teacher | Sim | Base do escopo do docente na Agenda | `TeachingAssignmentQuerySet.as_manager()` precisa virar `TenantManager.from_queryset(...)` |
| `AllocationException` | schedule | Ocorrência cancelada | → Allocation; → User (`created_by`) | Sim | — | — |
| `SpaceDecision` | schedule | Decisão sobre nome de espaço na importação | → Import, Space; → User | Sim | — | `space_decision_unique_ci` mantido (importação já é do tenant) |
| `BookingRequest` | bookings | Solicitação de uso | → User (vários), TeachingAssignment, Space (2) | Sim | — | Índices `booking_request_owner_idx`/`status_idx` ganham `tenant` |
| `Booking` | bookings | Agendamento aprovado | → BookingRequest (1:1), Space, User | Sim | — | `booking_no_overlap` mantida (espaço já é de um único tenant); ver 4.4 |
| `Import` | imports | Importação e fila | → User (3) | Sim | Planilhas são do campus; worker executa no campus | Worker reserva por `all_tenants` |
| `ImportRow` | imports | Linha da importação | → Import | Sim (desnormalizado) | `rows` é lido por relação reversa e filtrado | `request_preview` usa `bulk_create` |
| `Notice` | notices | Publicação manual | → User | Sim | Avisos são do campus | `ALL_USERS` passa a ser "usuários com vínculo ativo no campus" |
| `Notification` | notices | Notificação por destinatário | → User, Notice | Sim | O sino mostra as notificações do campus atual | `mark_all_as_read` (`update`) fica restrito ao campus |
| `Role` | accounts | Perfil | M2M Permission (through RolePermission) | Sim | Cada campus administra os próprios perfis (decisão a confirmar, ADR-06) | `code unique` e `role_name_unique_ci` → por tenant |
| `RolePermission` | accounts | Perfil × permissão | → Role, Permission | Sim (desnormalizado) | Filho de Role | — |

### 3.2 Globais da plataforma

| Model | App | Responsabilidade | Herda? | Justificativa | Impacto |
|---|---|---|---|---|---|
| `Tenant` | tenancy | Campus | Não | É a própria divisão | Novo |
| `User` | accounts | Conta (e-mail, senha, nome, `username`) | Não | Uma conta para vários campi (requisito) | `UserQuerySet.with_permission`/`with_administrative_capability` passam a receber o tenant e a consultar o vínculo |
| `Permission` | accounts | Catálogo `RECURSO.ACAO` | Não | Definido pelo código e pelas migrations | — |
| `Membership` (novo) | tenancy | Vínculo usuário × campus | Não (tem `tenant`, mas é consultado pelos dois lados) | Fonte de verdade dos vínculos; o usuário precisa listar os próprios vínculos em qualquer host | Ver [usuários](usuarios-e-autorizacao.md) |
| `EmailAddress` (allauth) | allauth | E-mail do usuário | Não | Segue o `User` | — |
| `Session` (django) | sessions | Sessão | Não | Ver [troca de instituição](troca-de-instituicao.md) | — |

### 3.3 Exigem análise especial

| Model | Proposta | Motivo |
|---|---|---|
| `AuditLog` | `tenant` **nulo permitido**; não herda `TenantAwareModel`; `AuditLogManager` filtra pelo tenant no contexto de campus, vê tudo só em `platform_scope` e lança `TenantContextMissing` sem contexto | Eventos da plataforma (login no apex, cadastro de campus, ações do admin global) não têm campus. O QuerySet já bloqueia `update`/`delete` (`audit/models.py:50-54`) |
| `OutboxEntry` | `tenant` **nulo permitido**; sem filtro automático; `enqueue` grava o tenant do contexto | É fila interna lida só pelo worker, que precisa ver todos os itens. Nenhuma tela lista a fila |
| `SystemSetting` | `tenant` nulo permitido; `kind='geral'` exige tenant; `kind='smtp'` exige `tenant IS NULL`; unicidade `(tenant, kind)` com `nulls_distinct=False` + `CheckConstraint` | Regras gerais por campus, SMTP da plataforma ([arquitetura, seção 8](arquitetura-proposta.md#8-configurações-por-campus-e-da-plataforma)) |
| `UserRole` | **substituído** por `Membership.role` e removido depois da migração | O perfil passa a ser do vínculo, não do usuário |
| `Allocation.teachers` (tabela automática) | substituída por `AllocationTeacher` explícito, mesmo `db_table` | Permite tenant e validação no `save()` sem signal |

## 4. Compatibilidade da herança

### 4.1 Herança atual

- `NamedRecord` (`schedule/models.py:73`) é abstrata e declara `objects = NamedManager()`. Passa a ser `class NamedRecord(TenantAwareModel)`, também abstrata. Herança abstrata em cadeia é suportada pelo Django.
- `Space`, `Teacher`, `Course`, `Subject` herdam de `NamedRecord` e usam `class Meta(NamedRecord.Meta)`. A herança de `Meta` continua válida; as `constraints` declaradas nas filhas **substituem** a lista da base, então cada filha precisa declarar a nova unicidade por tenant.
- Não há herança multi-tabela nem proxy models. Não há herança múltipla de models.

### 4.2 Managers

Todo manager e queryset de model tenant-aware precisa derivar das bases de tenant. A lista abaixo é a alteração mecânica mínima:

| Atual | Passa a ser |
|---|---|
| `NamedManager(models.Manager)` | `NamedManager(TenantManager)` |
| `SemesterManager`, `TimeSlotManager`, `AllocationManager`, `ClassOfferingManager`, `AllocationExceptionManager`, `SpaceDecisionManager`, `BookingRequestManager`, `BookingManager`, `ImportManager`, `RoleManager` (`models.Manager`) | derivam de `TenantManager` |
| `SpaceManager(models.Manager.from_queryset(SpaceQuerySet))` e semelhantes (`ClassGroupManager`, `CourseManager`, `SubjectManager`, `NotificationManager`) | `TenantManager.from_queryset(SpaceQuerySet)`, com `SpaceQuerySet(TenantQuerySet)` |
| `TeachingAssignmentQuerySet.as_manager()`, `NoticeQuerySet.as_manager()` | **`TenantManager.from_queryset(...)()`**. `QuerySet.as_manager()` gera um `Manager` comum, que **não** aplicaria o filtro |

Para não depender de revisão manual, um **system check** (`tenancy.E001`, framework de checks do Django, não signal) falha na inicialização se algum `TenantAwareModel` tiver `_default_manager` que não seja `TenantManager`, ou declarar outro manager antes de `objects`.

### 4.3 ForeignKeys, M2M e GenericForeignKey

- Todas as FKs entre models de campus passam a ser verificadas na escrita (2.1).
- FKs para `User` continuam globais: `requested_by`, `created_by`, `decided_by`, etc. A regra "o usuário precisa ter vínculo com o campus" fica nas operações de negócio.
- `Space.source_import` → `Import`: ambos tenant-aware; verificado.
- M2M `User.roles` (through `UserRole`) deixa de existir; `Role.permissions` (through `RolePermission`) continua, com `RolePermission` tenant-aware.
- M2M `Allocation.teachers`: through explícito `AllocationTeacher(TenantAwareModel)`. `allocation.teachers.add(t)` com through explícito chama `through_defaults` e cria linhas por `bulk_create` do manager do through, que é `TenantManager` → tenant preenchido e verificado. A conferência de que `t` é do mesmo campus fica no `TenantQuerySet.bulk_create` (verifica FKs por lote).
- **GenericForeignKey**: nenhum. `AuditLog` usa `resource` + `resource_id` em texto, sem GFK.

### 4.4 Constraints e índices

| Constraint atual | Nova forma |
|---|---|
| `Semester.code unique` | `UniqueConstraint(fields=['tenant', 'code'], name='semester_code_unique_per_tenant')` |
| `space_name_unique_ci`, `space_alias_unique_ci`, `teacher_name_unique_ci`, `course_name_unique_ci`, `subject_name_unique_ci` | `UniqueConstraint('tenant', Lower('name'), name='<model>_name_unique_ci')` (nome mantido) |
| `Role.code unique`, `role_name_unique_ci` | `(tenant, code)` e `(tenant, Lower(name))` |
| `SystemSetting.kind unique` | `(tenant, kind)` com `nulls_distinct=False` + `CheckConstraint` de coerência |
| `user_role_*` | removidas com `UserRole` |
| `class_group_label_unique_ci`, `time_slot_unique`, `allocation_unique`, `class_offering_unique`, `teaching_assignment_unique`, `allocation_exception_unique`, `space_decision_unique_ci`, `import_row_line_unique` | mantidas: já incluem um pai que pertence a um único tenant |
| `booking_no_overlap` | mantida: compara `space` e faixa de tempo; o espaço é de um tenant só |
| `NamedRecord.clean()` (`name__iexact`) | sem alteração: o manager padrão já restringe ao campus |

Índices: `tenant_id` como primeira coluna em `allocation_space_idx`, `allocation_slot_idx`, `allocation_group_idx`, `booking_request_owner_idx`, `booking_request_status_idx`, `notification_recipient_read`, `audit_log_created_idx` (este como `(tenant, -created_at)`), `import_kind_created_idx`. Com poucos campi e poucos dados por campus, o ganho é pequeno; o motivo principal é que toda consulta passará a ter `tenant_id = ?`.

### 4.5 Signals existentes

- `audit/signals.py` (login, logout, reset): passam a gravar o tenant do contexto, que já estará definido pelo `TenantMiddleware` (ou nulo no apex).
- `schedule/public_cache.watch` (`post_save`/`post_delete`): `invalidate_on_commit()` passa a receber o tenant da instância e incrementa a geração **daquele** campus. Para `User` (global), invalida a geração de todos os campi em que o usuário tem vínculo.

Nenhum signal novo é proposto (ADR-07).

### 4.6 Migrations

Ver [migracao-campus-salinas.md](migracao-campus-salinas.md). Resumo: por app, (1) adicionar `tenant` nulo; (2) preencher com Salinas; (3) tornar `NOT NULL` e trocar as unicidades. As migrations de dados (`accounts/migrations/0001_initial.py:114`, `0002_semester_permissions.py`) criam perfis iniciais sem tenant e passam a ser tratadas na migração.
