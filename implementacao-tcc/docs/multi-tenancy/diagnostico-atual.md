# Diagnóstico do estado atual

Levantamento do código da branch `create-tenants` (commit `c469aa1`), feito em 16/12/2026 só com leitura. Cada fato traz o arquivo e a linha em que foi encontrado. O que é proposta fica nos demais documentos.

## 1. Resumo

O IFAgenda foi construído para **uma única instituição**. Nenhum model tem coluna de campus, todas as unicidades são globais, as configurações são linhas únicas por tipo e o superadmin tem acesso a tudo. Não existe nenhum mecanismo de tenant, nem parcial.

Ao mesmo tempo, o projeto tem características que **facilitam** a mudança:

- regras de negócio concentradas em models e managers (ADR 1 em [`../decisoes/README.md`](../decisoes/README.md)), o que dá poucos pontos de entrada para o filtro;
- autorização num único ponto, o `PermissionMiddleware` (`accounts/middleware.py:14`), e uma matriz de testes que obriga a classificar toda rota (`accounts/tests/test_route_protection.py`);
- `ContextVar` já usado para dados de requisição (`audit/context.py:22`, `accounts/models.py:168`, `schedule/imports.py:102-103`);
- nenhum SQL cru na aplicação, nenhum `Subquery`/`OuterRef`, nenhum `FileField`;
- sem `django.contrib.admin`, sem API REST.

## 2. Tecnologias reais × tecnologias do pedido

| Item | Pedido | Encontrado | Consequência |
|---|---|---|---|
| Banco | MySQL | **PostgreSQL 17** (`config/settings.py` `ENGINE postgresql`; `compose.yaml` `postgres:17`) | Mantido PostgreSQL (decisão confirmada). O projeto depende de `ExclusionConstraint` com `btree_gist` (`bookings/models.py:599`, `bookings/migrations/0001_initial.py:23`), que o MySQL não tem. Ver ADR-02 |
| Framework | Django | Django 5.2.17 (`requirements.txt`) | — |
| Servidor | — | Daphne/ASGI com Channels (`Dockerfile` CMD, `config/asgi.py`) | O tenant precisa ser resolvido também no WebSocket |
| Hospedagem | Railway | Não implantado. `docs/operacao/deploy.md` diz que "o sistema ainda não foi implantado"; `docs/operacao/requisitos-de-deploy.md:56` estuda a Railway | Ver [pontos a confirmar](#10-pontos-a-confirmar) |
| Processos | — | `web`, `process_outbox`, `process_imports` (`compose.yaml`) | Os dois workers precisam do contexto de tenant |
| Cache/tempo real | — | Redis: cache `public` e channel layer (`config/settings.py:129-160`) | Chaves e grupos sem campus |
| Autenticação | — | django-allauth, login só por e-mail, sem cadastro aberto (`config/settings.py:196-206`, `accounts/adapters.py:25`) | Conta única por e-mail já existe: atende "uma conta, vários campi" |
| Admin | Django Admin? | **Não instalado**; telas próprias de usuários, perfis e configurações | Painéis serão telas próprias |
| API | "acesso por API" | Não existe API (nem DRF) | Cenários de API valem para o futuro |

## 3. Apps

| App | Tem models | Papel |
|---|---|---|
| `accounts` | sim | Usuário, perfis, permissões, importação de usuários, comandos de gestão |
| `audit` | sim | `AuditLog`, middleware e contexto do ator |
| `bookings` | sim | Solicitações e agendamentos de espaço |
| `imports` | sim | Motor genérico de importação de planilhas e worker |
| `notices` | sim | Notificações, publicação manual, WebSocket |
| `outbox` | sim | Fila de e-mails e worker |
| `schedule` | sim | Ensalamento: semestres, espaços, docentes, cursos, disciplinas, turmas, faixas, aulas, ofertas, calendário público |
| `system_settings` | sim | Configurações gerais e SMTP |
| `panel` | não | Painel com indicadores |
| `reports` | não | Mapa de calor e relatório de solicitações |
| `ui` | não | Layout, componentes, regras de texto |
| `tutorials` | não | Central de ajuda |

## 4. Models encontrados

São 27 models concretos em 8 apps, mais a base abstrata `NamedRecord` (`schedule/models.py:73`). A classificação proposta está em [tenant-e-heranca-de-models.md](tenant-e-heranca-de-models.md).

| Model | App | Linha | Unicidades e restrições relevantes |
|---|---|---|---|
| `User` | accounts | `accounts/models.py:322` | `email unique`; `user_email_unique_ci` (`Lower(email)`); `user_username_unique_ci` (`Lower(username)`) |
| `Role` | accounts | `:586` | `code unique`; `role_code_format`; `role_name_unique_ci` |
| `Permission` | accounts | `:684` | `code unique`; `permission_code_format` |
| `UserRole` | accounts | `:723` | `user_role_unique`; `user_role_one_per_user` (um perfil por usuário) |
| `RolePermission` | accounts | `:756` | `role_permission_unique` |
| `AuditLog` | audit | `audit/models.py:122` | Só inserção: QuerySet bloqueia `update`/`delete` (`:50-54`) |
| `BookingRequest` | bookings | `bookings/models.py:221` | `booking_request_range_valid`, `booking_request_suggestion_range_valid` |
| `Booking` | bookings | `:568` | `booking_range_valid`; **`booking_no_overlap`** (`ExclusionConstraint` em `space` + `TSTZRANGE`) |
| `Import` | imports | `imports/models.py:119` | `import_operation_matches_status`; índice parcial `import_pending_operation_idx` |
| `ImportRow` | imports | `:502` | `import_row_line_unique` |
| `Notice` | notices | `notices/models.py:74` | — |
| `Notification` | notices | `:216` | índice `notification_recipient_read` |
| `OutboxEntry` | outbox | `outbox/models.py:27` | `outbox_entry_pending_unique` (parcial) |
| `Semester` | schedule | `schedule/models.py:195` | **`code unique`** (`AAAA/1`); `semester_period_valid` |
| `Space` | schedule | `:537` | **`space_name_unique_ci`** |
| `SpaceName` | schedule | `:653` | **`space_alias_unique_ci`** (global) |
| `Teacher` | schedule | `:673` | **`teacher_name_unique_ci`** |
| `Course` | schedule | `:718` | **`course_name_unique_ci`** |
| `Subject` | schedule | `:816` | **`subject_name_unique_ci`** |
| `ClassGroup` | schedule | `:908` | `class_group_label_unique_ci` (curso + rótulo) |
| `TimeSlot` | schedule | `:1008` | `time_slot_unique`; `time_slot_start_before_end` |
| `Allocation` | schedule | `:1780` | `allocation_unique`; M2M automático `teachers` |
| `ClassOffering` | schedule | `:1927` | `class_offering_unique` |
| `TeachingAssignment` | schedule | `:2019` | `teaching_assignment_unique` |
| `AllocationException` | schedule | `:2105` | `allocation_exception_unique` |
| `SpaceDecision` | schedule | `:2232` | `space_decision_unique_ci` |
| `SystemSetting` | system_settings | `system_settings/models.py:282` | **`kind unique`** (`smtp`, `geral`): singleton por tipo |

Em negrito, as unicidades que **impedem dois campi** de ter o mesmo semestre, espaço, docente, curso, disciplina ou configuração. Sem trocá-las, o segundo campus não consegue importar o próprio ensalamento.

Além disso há uma tabela M2M criada automaticamente pelo Django, `schedule_allocation_teachers` (`Allocation.teachers`, `schedule/models.py:1795`), sem model próprio.

## 5. Managers, querysets e consultas

### 5.1 Managers personalizados

Quase todo model tem manager próprio, e vários fazem consultas que hoje são globais por definição:

| Manager/método | Local | Comportamento atual |
|---|---|---|
| `NamedManager.resolve(name)` | `schedule/models.py:58` | busca ou cria pelo nome em toda a base |
| `NamedRecord.clean()` | `:92` | unicidade por `name__iexact` em toda a base |
| `SemesterManager.resolve/default_source/with_slots` | `:101`, `:141`, `:154` | semestres de toda a base |
| `SpaceManager.named/register`, `Space.refuse_taken` | `:478`, `:486`, `:513` | nome de espaço em toda a base |
| `AllocationManager.active_on/managed_by/plan_*` | `:1101`, `:1320`, `:1132`, `:1287` | aulas de toda a base |
| `UserQuerySet.with_permission/with_administrative_capability` | `accounts/models.py:225`, `:232` | usuários de toda a base |
| `lock_active_users`, `ensure_administrative_continuity` | `accounts/models.py:154`, `:163` | trava e verifica **todos** os usuários ativos |
| `SystemSettingQuerySet.general/smtp` | `system_settings/models.py:201-210` | `filter(kind=...).first()` |
| `NoticeQuerySet.global_ones`, `resolve_recipients` | `notices/models.py:70`, `:57` | `ALL_USERS` = todos os usuários ativos |
| `ImportManager.due`, `OutboxEntryQuerySet` | `imports/models.py:97`, `outbox/models.py:14` | fila inteira |
| `AuditLogManager.record` | `audit/models.py:83` | grava e lê `SystemSetting.general().audit_enabled` |

Como o filtro de tenant será aplicado no `get_queryset()` do manager padrão, **todos esses métodos passam a ser filtrados sem alteração**, desde que o manager herde do manager de tenant (ver [filtro-global-e-tenant-context.md](filtro-global-e-tenant-context.md)). As exceções são os que tocam models globais (`User`, `Permission`), que precisam ser reescritos para passar pelo vínculo com o campus.

### 5.2 Volume de consultas

Contagem de `.objects.` fora de `models.py`, migrations e testes (grep):

| Arquivo | `.objects.` | `get_object_or_404` |
|---|---|---|
| `schedule/views.py` | 41 | 4 |
| `schedule/forms.py` | 21 | 0 |
| `schedule/imports.py` | 21 | 0 |
| `bookings/forms.py` | 15 | 0 |
| `panel/indicators.py` | 9 | 0 |
| `accounts/views.py`, `accounts/forms.py`, `system_settings/views.py` | 7 cada | 3, 0, 2 |
| demais (25 arquivos) | 1 a 6 | até 4 |
| **total aproximado** | **≈ 240** | **17** |

Nos models: schedule 62, accounts 35, bookings 16, imports 10, system_settings 3, notices 2, audit 1.

- **Subquery/OuterRef**: nenhum uso.
- **aggregate/annotate**: `panel/indicators.py:54`, `accounts/views.py:316` e `:332`, `accounts/models.py:235`, `imports/views.py:165`, `schedule/views.py:793`, `:916`, `:952`, `:1023`, `:1050`, `:1231`.
- **Relações reversas**: `importation.rows` (`imports/views.py:248` e outros), `target.class_groups`/`allocations`/`time_slots` (`schedule/views.py:952`, `:1311`, `:1050`), `*.allocations.exists()` em `schedule/models.py`, `role.permissions`, `user.roles`.
- **Joins reversos em filtro**: `Teacher.objects.filter(allocations__semester=…)` (`schedule/public.py:156`) e semelhantes (`:159`, `:168`).

### 5.3 Operações que contornam `save()`

| Operação | Local |
|---|---|
| `bulk_create` | `schedule/models.py:532` (`save_names`), `:1909`, `:1985`; `accounts/models.py:569`, `:657`; `imports/models.py:88`; `notices/models.py:157`; `outbox/models.py:24` |
| `bulk_update` | `imports/models.py:265`, `:394`; comando `set_passwords` |
| `QuerySet.update()` | `schedule/models.py:1477`, `:1998`; `accounts/models.py:404`; `notices/models.py:213` |
| `QuerySet.delete()` | vários em `schedule/models.py`, `accounts/models.py:656`, `imports/models.py:489` |
| `select_for_update` | `schedule/models.py:267`, `:568`, `:1132`, `:1287`, `:2068`; `bookings/models.py:191`, `:330`, `:342`, `:427`, `:475`; `imports/models.py:246`, `:311`; `accounts/models.py:154`, `:473`, `:652`, `:671`; `system_settings/models.py:214-279` |

### 5.4 SQL cru

Nenhum `.raw(`, `RawSQL` ou `.extra(` na aplicação. Uso de `connection`:

- `imports/worker.py:56`: `set_config('lock_timeout', …)`;
- `accounts/utils.py:35-36`, `:68`: `require_safe_database` (trava de comandos destrutivos);
- `accounts/management/commands/clear_data.py:32-35`: `TRUNCATE … CASCADE` em todas as tabelas fora de `accounts`, `auth`, `contenttypes`, `sessions`;
- `accounts/management/commands/delete_users.py:32`: `_raw_delete` recursivo que contorna `PROTECT` e auditoria;
- `schedule/public_cache.py:99`: inspeção de `connection.run_on_commit`.

## 6. Usuários, perfis e autorização

- `User` é próprio (`AbstractBaseUser`), autenticado pelo e-mail; `username` é identificador de domínio, **não** credencial (`accounts/models.py:322-343`).
- E-mail restrito ao domínio `ifnmg.edu.br` (`INSTITUTIONAL_EMAIL_DOMAIN`, `accounts/models.py:29`).
- **Um perfil por usuário**, garantido no banco por `user_role_one_per_user` (`accounts/models.py:745`).
- `is_superadmin` é atributo do usuário, controlado por comando (`create_superadmin`, `set_superadmin`) e sem perfil. `has_perm` devolve `True` para o superadmin (`accounts/models.py:423-428`).
- Permissões reservadas ao superadmin: `PERFIL.*` e `CONFIGURACAO.EDITAR` (`accounts/permissions.py:90-97`).
- `ADMINISTRATIVE_CAPABILITY` = permissões de gestão de usuários (`accounts/permissions.py:82-88`) e **regra de continuidade administrativa global**: nenhuma operação pode deixar o sistema sem usuário ativo com essa capacidade (`accounts/models.py:154-187`).
- `session_epoch` derruba as sessões de quem teve conta alterada por outro (`accounts/models.py:393-405`).
- Rotas: `login_required` no `urls.py`, `permission_required` na view (97 views), verificado pelo `PermissionMiddleware`.
- **Docente sem FK para usuário**: `Teacher.name` casa com `User.username` sem caixa (`schedule/models.py:1764`, `:1320`; ADR 8 do projeto). O cadastro de usuário com `username` cria o docente (`accounts/models.py:114`, `:291`).

Para o multi-tenant isso significa:

1. o "perfil" (`Role`) e a capacidade administrativa hoje são **globais ao usuário**; precisam passar para o vínculo com o campus;
2. o superadmin hoje é **superusuário de dados**; na plataforma ele deve ser administrador da plataforma, sem acesso implícito aos campi;
3. a continuidade administrativa precisa ser calculada **por campus**.

## 7. Infraestrutura e componentes transversais

| Componente | Estado atual | Impacto |
|---|---|---|
| `ALLOWED_HOSTS` | lista da variável `DJANGO_ALLOWED_HOSTS` (`config/settings.py:33`) | Passa a usar `.ifagenda.com.br` |
| `CSRF_TRUSTED_ORIGINS` | variável (`:51`) | Passa a usar `https://*.ifagenda.com.br` |
| `SESSION_COOKIE_DOMAIN`, `CSRF_COOKIE_DOMAIN` | não definidos (host-only) | Decisão de sessão entre subdomínios |
| Proxy | `SECURE_PROXY_SSL_HEADER` por variável; Daphne `--proxy-headers` | Railway envia `X-Forwarded-Proto` e `X-Forwarded-Host` |
| `SITE_URL` | um único endereço (`config/settings.py:267`), usado só em `accounts/emails.py:33` | Links de e-mail precisam apontar para o subdomínio do campus |
| Cache público | geração global `public:generation`; chave `public:{resource}:g{n}:{hash}` (`schedule/public_cache.py:17`, `:62-68`) | Chave e geração por campus |
| Invalidação do cache | `post_save`/`post_delete` registrados em `schedule/apps.py:17-23` e `bookings/apps.py:19-20` | Invalidar só o campus da instância |
| WebSocket | `ws/notificacoes/`, grupo `notificacoes-{user_id}` (`notices/consumers.py:10`) | Grupo precisa incluir o campus |
| Workers | `select_for_update(skip_locked=True)` na fila inteira (`outbox/worker.py:80`, `imports/worker.py:24`) | Reservam globalmente e precisam executar dentro do campus do item |
| Outbox | `reference` = `user.pk` em texto; handler monta URL com `SITE_URL` (`accounts/emails.py:14-33`) | Item precisa saber o campus |
| Arquivos | nenhum `FileField`; planilha lida em memória (`imports/workbook.py:80-83`) | Sem risco de arquivo cruzado hoje |

## 8. Identidade do Campus Salinas fixa no código

- `ui/templates/ui/layouts/auth.html:8`, `:11`, `:13`: logo, texto e rodapé com "IFNMG Campus Salinas".
- `accounts/templates/account/email/password_reset_key_message.txt:1`.
- `schedule/templates/schedule/public/calendar.html:4`, `:11` ("Horários do campus").
- `ui/text_rules.py:81-87` (`PROPER_NOUNS`), `schedule/ics.py:14` (`PRODID`), `ACCOUNT_EMAIL_SUBJECT_PREFIX` (`config/settings.py:207`).
- Imagens em `ui/static/ui/img/`.

Esses textos passam a vir do `Tenant` (nome, sigla, logotipo).

## 9. Testes

- 114 arquivos em `*/tests/`, **700 métodos `test_`** (schedule 238, accounts 165, bookings 79, imports 44, ui 40, notices 38, audit 29, reports 18, panel 15, system_settings 13, outbox 12, tutorials 9).
- `config/testing.py`: `IsolatedCasesMixin.case()` roda variações em `subTest` com savepoint.
- Sem factories; helpers manuais (`accounts/tests/roles.py`, `bookings/tests/base.py`, …). 51 arquivos usam `setUpTestData`.
- **Toda a suíte cria dados sem tenant.** Depois do filtro, cada teste precisa de um contexto de tenant ativo; isso é resolvido na classe base, não teste a teste (ver [estrategia-de-testes.md](estrategia-de-testes.md)).
- O projeto seguia a regra de **no máximo 700 testes**; na F0 o teto passou a **800**. Os novos cenários continuam agrupados com `self.case`/`subTest`.

## 10. Pontos a confirmar

Respondidos na F0; as decisões estão no [README](README.md#decisões-da-f0). A lista abaixo é a original.

1. **Salinas já está em produção?** A documentação do projeto diz que não; o pedido diz que sim. A migração ([migracao-campus-salinas.md](migracao-campus-salinas.md)) cobre os dois casos.
2. **Perfis (`Role`) por campus ou da plataforma?** A proposta recomenda por campus, copiados de um modelo na criação.
3. **SMTP único da plataforma ou por campus?** A proposta recomenda único na plataforma, com nome de remetente por campus.
4. **Domínio**: `ifagenda.com.br` ainda não é usado pelo projeto; precisa ser registrado e ter DNS gerenciável (wildcard e `_acme-challenge`).
5. **Plano da Railway**: SMTP só no Pro (`docs/operacao/requisitos-de-deploy.md:78`).
6. **`username` global**: hoje é único na base toda e liga o usuário ao docente. A proposta mantém global (é o login institucional), mas isso precisa ser confirmado.
