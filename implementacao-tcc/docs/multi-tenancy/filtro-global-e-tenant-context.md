# Filtro global e Tenant Context

Objetivo: `Space.objects.all()` devolver só os espaços do campus da requisição, sem que views, forms e managers existentes precisem escrever `tenant=request.tenant`; e **nunca** devolver tudo por falta de contexto.

## 1. Componentes

| Componente | Arquivo proposto | Papel |
|---|---|---|
| `ContextVar` do tenant e do modo | `tenancy/context.py` | Guarda o tenant corrente e se o código está em `platform_scope` |
| `CurrentTenantId` | `tenancy/expressions.py` | Expressão do ORM que lê o `ContextVar` **na hora de compilar o SQL** |
| `TenantQuerySet` | `tenancy/managers.py` | Escrita segura (`bulk_create`, `update`, `bulk_update`) |
| `TenantManager` | `tenancy/managers.py` | Manager padrão: aplica `filter(tenant_id=CurrentTenantId())` |
| `UnscopedManager` | `tenancy/managers.py` | `Model.all_tenants`: sem filtro, só dentro de `platform_scope` |
| `TenantMiddleware` / `TenantScopeMiddleware` | `tenancy/middleware.py`, `tenancy/asgi.py` | Abrem e fecham o contexto por requisição/conexão |
| Check `tenancy.E001` | `tenancy/checks.py` | Falha se um model tenant-aware não tiver `TenantManager` como manager padrão |

Signals foram avaliados e descartados (ADR-07).

## 2. Tenant Context

```python
_tenant = ContextVar('tenancy_tenant', default=None)
_platform = ContextVar('tenancy_platform_scope', default=None)   # motivo do acesso global, ou None


def current_tenant():
    return _tenant.get()


@contextmanager
def tenant_context(tenant):
    """Executa o bloco dentro de um campus; aninhável; sempre restaura o anterior."""
    if tenant is None or not tenant.pk:
        raise TenantContextMissing('tenant_context exige um campus salvo.')
    token = _tenant.set(tenant)
    try:
        yield tenant
    finally:
        _tenant.reset(token)


@contextmanager
def platform_scope(reason):
    """Libera Model.all_tenants; exige motivo, que vai para a auditoria."""
    token = _platform.set(reason)
    try:
        yield
    finally:
        _platform.reset(token)
```

Uma classe-fachada `TenantContext` com `get_current_tenant()`/`set()`/`clear()` pode existir para quem prefere o nome do pedido, mas o uso recomendado é o gerenciador de contexto: `set` sem `reset` é a causa clássica de vazamento de contexto entre tarefas.

### 2.1 Isolamento entre requisições, threads e tarefas

| Cenário | Por que o `ContextVar` é seguro |
|---|---|
| Requisições concorrentes no Daphne (ASGI) | Cada requisição roda numa `asyncio.Task` própria, que recebe **uma cópia** do contexto. `set()` numa tarefa não aparece em outra |
| Views e middlewares síncronos sob ASGI | O Django os executa por `sync_to_async`; a documentação do Django garante que "threadlocals and contextvars values are preserved across the boundary in both directions" (`docs.djangoproject.com/en/5.2/topics/async/`). Como a tarefa tem contexto próprio, o valor visto na thread é o da requisição |
| `thread_sensitive=True` (uma thread para várias requisições) | O contexto viaja com a chamada, não com a thread; por isso `ContextVar` e não `threading.local` (que vazaria entre requisições que reutilizam a thread) |
| WSGI/`runserver` | Uma requisição por thread; o `reset` no `finally` limpa o valor |
| Workers (`process_outbox`, `process_imports`) | Laço síncrono; cada item é processado dentro de `with tenant_context(item.tenant)`; o `reset` garante que o próximo item comece sem campus |
| Comandos de gestão | Não há requisição: sem `--tenant`, qualquer acesso a model de campus lança `TenantContextMissing` |
| `transaction.on_commit` | O callback roda ao fim do `atomic` mais externo, que fica dentro do bloco do middleware; o contexto ainda é o da requisição |
| Testes | Classe base abre `tenant_context` no `setUp`/`setUpTestData` (ver [testes](estrategia-de-testes.md)) |

**Limite conhecido:** respostas com `StreamingHttpResponse` produzem o corpo depois que o middleware retornou, com o contexto já restaurado. Hoje não há nenhuma (só `HttpResponse`); se surgirem, o gerador precisa abrir o próprio `tenant_context`.

## 3. O filtro: avaliação tardia

Encontrado no código: há querysets criados **no carregamento do módulo**, por exemplo `queryset=Course.objects.all()` em `schedule/forms.py:216`, `:232`, `Space.objects.all()` em `:279` e `Teacher.objects.all()` em `:357`. Eles são criados uma vez, sem requisição, e reutilizados em todas.

Por isso o filtro **não pode** ler o tenant quando o queryset é criado. Se lesse, o form usaria o tenant de quando o módulo foi importado (ou falharia na importação). A solução é uma expressão que só resolve o tenant ao gerar o SQL:

```python
class CurrentTenantId(Expression):
    output_field = models.BigIntegerField()

    def as_sql(self, compiler, connection):
        tenant = current_tenant()
        if tenant is None:
            raise TenantContextMissing('Consulta a dados de campus sem campus definido.')
        return '%s', [tenant.pk]


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    def get_queryset(self):
        return super().get_queryset().filter(tenant_id=CurrentTenantId())
```

Consequências:

- `Course.objects.all()` no nível do módulo produz, a cada execução, `WHERE tenant_id = <tenant da requisição>`.
- A ausência de contexto lança `TenantContextMissing` **no momento da consulta**, com mensagem clara. Não existe caminho em que a falta de contexto resulte em `WHERE` vazio.
- Usa só a API pública de expressões do ORM. Não há monkey patching.
- O SQL não é cacheado entre execuções pelo Django; cada execução compila de novo.

## 4. Cobertura por operação (leitura)

"Coberto" significa: passa pelo `get_queryset()` do `TenantManager` e recebe o `WHERE tenant_id = ?`.

| Operação | Coberta? | Observação |
|---|---|---|
| `all()`, `filter()`, `exclude()`, `get()`, `first()`, `last()`, `count()`, `exists()`, `in_bulk()`, `values()`, `values_list()`, `iterator()` | **Sim** | Todas partem de `get_queryset()` |
| `get_object_or_404(Model, pk=…)` | **Sim** | Usa `_default_manager`; ID de outro campus → 404 (17 usos) |
| Paginação (`Paginator`, `ui/pagination.py`) | **Sim** | Pagina um queryset já filtrado; `count()` também |
| `aggregate()`, `annotate()` na raiz | **Sim** | Ex.: `BookingRequest.objects.aggregate(...)` (`panel/indicators.py:54`) |
| `annotate(Count('allocations'))` (relação reversa) | **Parcial** | A raiz é filtrada; as linhas filhas no `JOIN` **não**. Correto enquanto a integridade de escrita (seção 5) garantir filhos do mesmo campus |
| Subquery feita com `Model.objects…` | **Sim** | A subconsulta também passa pelo manager (não há uso hoje) |
| Gerenciador reverso (`space.bookings`, `importation.rows`, `semester.time_slots`) | **Sim** | O Django cria o gerenciador reverso a partir da **classe** do `_default_manager` do model relacionado |
| M2M (`role.permissions`, `allocation.teachers`) | **Sim** para destinos tenant-aware | `Permission` é global (sem filtro, correto) |
| `prefetch_related` de relação reversa/M2M | **Sim** | Usa o gerenciador relacionado |
| `Prefetch('teachers', queryset=Teacher.objects…)` (`schedule/public.py:215`) | **Sim** | |
| Acesso direto a FK (`booking.space`, `allocation.semester`) | **Não** | O Django usa `_base_manager`, que não deve ser filtrado (a documentação desaconselha filtrar o base manager). Seguro porque a FK só aponta para o mesmo campus (seção 5) |
| `select_related('space')` | **Não** (no `JOIN`) | Mesmo motivo; a linha raiz é filtrada |
| `filter(space__name=…)`, `filter(allocations__semester=…)` | **Raiz sim, `JOIN` não** | Ex.: `schedule/public.py:156-168`. Correto com integridade de escrita |
| `Model.objects.raw()` | **Não** | O `RawQuerySet` não passa pelo `get_queryset`. Não há uso hoje; proibido por revisão e por teste de varredura |
| `connection.cursor()` | **Não** | Só em utilitários (`imports/worker.py:56`, `accounts/utils.py`, comandos destrutivos) |
| `dumpdata`/`loaddata` | **Não** | Usam o manager padrão: sem contexto, `dumpdata` falha (seguro); `--all` usa o base manager (sem filtro). Fixtures não são usadas no projeto |
| `Model.all_tenants` | **Não, por definição** | Só funciona dentro de `platform_scope(reason)`; fora dele lança exceção |
| Models globais (`User`, `Permission`) | **Não se aplica** | Ver [usuários](usuarios-e-autorizacao.md): o recorte de usuários por campus passa pelo vínculo |

## 5. Cobertura por operação (escrita)

| Operação | Comportamento proposto |
|---|---|
| `Model(...).save()` / `objects.create()` | `tenant` vazio → preenchido com `current_tenant()`; sem contexto → `TenantContextMissing`; `tenant` diferente do contexto → `CrossTenantWrite`; FKs para outro campus → `CrossTenantReference` ([herança, 2.1](tenant-e-heranca-de-models.md#21-validação-de-fks-na-escrita)) |
| `save()` de registro existente | Recusa troca de `tenant_id` |
| `get_or_create`, `update_or_create` | Passam por `get()` filtrado e `create()`/`save()` → cobertos |
| `TenantQuerySet.bulk_create(objs)` | Override: preenche e confere `tenant` de cada objeto e confere FKs em lote (uma consulta por FK/model relacionado). Usado em `schedule/models.py:532`, `:1909`, `:1985`, `imports/models.py:88`, `notices/models.py:157`, `accounts/models.py:569`, `:657` |
| `QuerySet.update(**kw)` | Filtrado pela raiz (só atualiza linhas do campus). Override recusa `tenant`/`tenant_id` em `kw` e recusa FK atribuída a objeto de outro campus |
| `bulk_update(objs, fields)` | O Django implementa como `filter(pk__in=…).update(...)`, logo filtrado; override recusa `tenant` em `fields` e objetos de outro campus (lança em vez de ignorar em silêncio) |
| `QuerySet.delete()` | Filtrado pela raiz. As cascatas usam o base manager, mas atingem só filhos do mesmo campus (integridade de escrita) |
| `instance.delete()` | A instância só foi obtida pelo manager filtrado; nenhuma alteração |
| `select_for_update()` | Sem alteração: trava só as linhas do campus |
| M2M `add()`/`set()`/`remove()` | Com through explícito, criam/apagam linhas pelo manager do through → cobertos |

Este conjunto garante a premissa usada na seção 4: **um registro de campus só referencia registros do mesmo campus**. É essa premissa que torna seguros o acesso direto a FK, `select_related` e os `JOIN`s. Por isso a fase de endurecimento propõe garanti-la também no banco (seção 7).

## 6. O que escapa do filtro

Lista honesta das rotas que o mecanismo **não** cobre e do controle de cada uma:

| Rota de escape | Risco | Controle |
|---|---|---|
| `_base_manager` (FK direta, `select_related`, cascatas) | Ler objeto de outro campus se uma FK cruzada existir | Integridade de escrita (seção 5) + FKs compostas no banco (seção 7) |
| `JOIN`s em `filter`/`annotate` | Contar ou filtrar por filhos de outro campus | Idem |
| `raw()`, `cursor()`, `RawSQL`, `extra()` | Ignoram o manager | Teste de varredura que falha se aparecerem fora de uma lista permitida; RLS (seção 7) |
| `Model.all_tenants` | Acesso global | Só em `platform_scope(reason)`; motivo vai para a auditoria; teste de varredura lista os usos permitidos |
| Managers adicionais declarados sem base de tenant | Consulta sem filtro | Check `tenancy.E001` |
| `QuerySet.as_manager()` sem adaptação | Manager comum, sem filtro | Check `tenancy.E001` |
| Models globais (`User`) usados para listar pessoas | Listar usuários de outros campi | Toda listagem de usuários parte de `Membership` (ver [usuários](usuarios-e-autorizacao.md)) |
| Cache (`caches['public']`, `caches['default']`) | Servir página de um campus em outro | Chave com `tenant_id` (seção 8) |
| Channel layer | Notificar usuário no campus errado | Grupo com `tenant_id` |
| Comandos destrutivos (`clear_data`, `delete_users`) | Apagar todos os campi | Já restritos ao banco local (`accounts/utils.py:33`); passam a exigir `--tenant` ou `--all-tenants` |
| Dados em sessão | Tenant da sessão usado como autoridade | O tenant vem sempre do host; a sessão nunca define o campus ([troca](troca-de-instituicao.md)) |

## 7. Defesa em profundidade no PostgreSQL (fase de endurecimento)

Duas opções, independentes, que cobrem as rotas da seção 6 no próprio banco:

**7.1 FKs compostas.** Para cada relação entre models de campus, criar por `RunSQL` (o Django 5.2 não tem FK composta declarativa):

```sql
ALTER TABLE schedule_space ADD CONSTRAINT schedule_space_tenant_pk UNIQUE (tenant_id, id);
ALTER TABLE bookings_booking
  ADD CONSTRAINT bookings_booking_space_same_tenant
  FOREIGN KEY (tenant_id, space_id) REFERENCES schedule_space (tenant_id, id);
```

Garante no banco que nenhum agendamento aponte para espaço de outro campus, inclusive vindo de SQL cru. Custo: um índice único extra por tabela-alvo e uma restrição por FK (~30 relações). Recomendado para as relações críticas: `Booking.space`, `BookingRequest.space/suggested_space/teaching_assignment`, `Allocation.*`, `AllocationTeacher.*`, `TeachingAssignment.*`, `ClassOffering.*`.

**7.2 Row-Level Security.** Política por tabela `USING (tenant_id = current_setting('ifagenda.tenant_id')::bigint)`, com o valor definido por `SET LOCAL` no início de cada transação. Cobre `raw()` e cursor. Problemas a resolver antes de adotar:
- o usuário do banco dono das tabelas ignora RLS, salvo `FORCE ROW LEVEL SECURITY`;
- `SET LOCAL` só vale dentro de transação; o projeto não usa `ATOMIC_REQUESTS`, então leituras fora de `atomic` precisariam de `SET` de sessão, que vaza entre requisições com conexão persistente (`CONN_MAX_AGE`) ou PgBouncer;
- os workers e o `platform_scope` precisariam de um papel de banco com `BYPASSRLS`.

Recomendação: **7.1 sim, 7.2 só depois de medir**, como ADR-04.

## 8. Cache e tempo real

- `schedule/public_cache.py`: `GENERATION_KEY` vira `f'public:{tenant_id}:generation'` e `cache_key` passa a ser `public:{tenant_id}:{resource}:g{n}:{hash}`. `invalidate_on_commit(tenant_id)` incrementa a geração só daquele campus.
- `caches['default']` (limites de tentativa do allauth, etc.): chaves por IP/e-mail continuam globais, o que é desejável (tentativa de força bruta não é por campus).
- Qualquer cache novo com dados de campus **deve** incluir `tenant_id` na chave. Um helper `tenant_cache_key(*parts)` lança `TenantContextMissing` sem contexto.

## 9. Compatibilidade com o código existente

### 9.1 O que passa a ser filtrado sem alteração

- As ≈ 240 consultas `.objects.` fora dos models e as ≈ 130 dentro deles que tocam models de campus: views, forms (inclusive os querysets de módulo), `schedule/public.py`, `schedule/occupancy.py`, `bookings/occupancy.py`, `panel/indicators.py`, `reports/*`, `schedule/ics.py`, `schedule/imports.py`.
- Os 17 `get_object_or_404`.
- Todas as relações reversas e M2M listadas no [diagnóstico](diagnostico-atual.md#52-volume-de-consultas).
- Os métodos de manager com semântica "global" (`resolve`, `named`, `default_source`, `active_on`, `managed_by`), que passam a ser "do campus".

### 9.2 O que exige alteração manual

| Ponto | Alteração |
|---|---|
| Bases de managers/querysets (≈ 20 classes) | Trocar `models.Manager`/`QuerySet` pelas bases de tenant ([herança, 4.2](tenant-e-heranca-de-models.md#42-managers)) |
| `UserQuerySet.with_permission`, `with_administrative_capability`, `lock_active_users`, `ensure_administrative_continuity` | Passar a operar sobre `Membership` do tenant corrente |
| `User.has_perm`, `effective_permissions`, `role`, `change_role`, `deactivate`, `reactivate`, `UserManager.register` | Ler e gravar o vínculo do campus ([usuários](usuarios-e-autorizacao.md)) |
| `accounts/views.py` (lista de usuários, perfis) e `accounts/imports.py` | Listar pela relação com `Membership` do campus |
| `notices/models.py:57` (`ALL_USERS`), `bookings/notifications.py:44` | Destinatários = usuários com vínculo ativo no campus |
| `SystemSetting.general()`/`smtp()` | `general()` do campus; `smtp()` da plataforma |
| `AuditLog` e `audit/middleware.py`, `audit/context.py` | Gravar tenant; consulta filtrada |
| `outbox/worker.py`, `imports/worker.py`, `outbox/models.py` (`enqueue`) | Reserva por `all_tenants`; execução em `tenant_context` |
| `accounts/emails.py:33` | URL do campus em vez de `SITE_URL` |
| `schedule/public_cache.py`, `notices/consumers.py`, `notices/realtime.py`, `config/asgi.py` | Chaves e grupos por tenant |
| Comandos de gestão | `--tenant`/`--all-tenants` |
| Templates com "Campus Salinas" | Dados do `Tenant` via context processor |
| Classes base de teste | Abrir `tenant_context` |

Estimativa: ≈ 35 arquivos de produção alterados, a maioria com mudanças de poucas linhas; os maiores são `accounts/models.py`, `accounts/views.py` e `accounts/forms.py`.

## 10. Comportamento sem contexto (resumo)

| Situação | Resultado |
|---|---|
| Consulta a model de campus sem `tenant_context` | `TenantContextMissing` (erro 500 em requisição, logado; nunca lista vazia nem lista completa) |
| Gravação sem contexto | `TenantContextMissing` |
| `Model.all_tenants` fora de `platform_scope` | `PlatformScopeRequired` |
| Host `admin.` (plataforma) consultando model de campus sem escolher o campus | `TenantContextMissing`; o painel global usa `all_tenants` explicitamente ou abre `tenant_context(t)` para um campus escolhido |

Um usuário comum não tem como remover o isolamento: `platform_scope` não é acionável por parâmetro de requisição; só código do painel global e dos workers o abre, e o painel global só existe no URLConf do host `admin.`, atrás de `is_superadmin`.
