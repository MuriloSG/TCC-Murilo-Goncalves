# Decisões arquiteturais (ADRs)

Formato: contexto, alternativas, decisão, consequências. Situação de todas: **aceitas e implementadas** nas fases F1 a F11 (dezembro de 2026); a ADR-14 depende do domínio para ser executada. A numeração é própria deste conjunto (ADR-01…). As decisões existentes do projeto ficam em [`../decisoes/README.md`](../decisoes/README.md) e são citadas como "ADR n do projeto".

| # | Decisão |
|---|---|
| [ADR-01](#adr-01-banco-e-esquema-compartilhados-com-tenant_id) | Banco e esquema compartilhados, com `tenant_id` |
| [ADR-02](#adr-02-manter-o-postgresql) | Manter o PostgreSQL |
| [ADR-03](#adr-03-filtro-no-manager-padrão-com-avaliação-tardia-e-falha-sem-contexto) | Filtro no manager padrão, avaliação tardia, falha sem contexto |
| [ADR-04](#adr-04-fks-compostas-no-banco-rls-adiada) | FKs compostas no banco; RLS adiada |
| [ADR-05](#adr-05-subdomínio-por-campus-e-sessão-compartilhada) | Subdomínio por campus e sessão compartilhada |
| [ADR-06](#adr-06-perfis-por-campus) | Perfis por campus |
| [ADR-07](#adr-07-sem-signals-novos) | Sem signals novos |
| [ADR-08](#adr-08-vínculo-como-fonte-de-verdade-da-autorização) | Vínculo como fonte de verdade da autorização |
| [ADR-09](#adr-09-domínio-derivado-do-slug) | Domínio derivado do slug |
| [ADR-10](#adr-10-tenant-desnormalizado-nos-filhos) | Tenant desnormalizado nos filhos |
| [ADR-11](#adr-11-smtp-da-plataforma-regras-gerais-por-campus) | SMTP da plataforma, regras gerais por campus |
| [ADR-12](#adr-12-painel-global-em-app-próprio-com-urlconf-por-host) | Painel global em app próprio, URLConf por host |
| [ADR-13](#adr-13-migração-de-salinas-em-janela-curta) | Migração de Salinas em janela curta |
| [ADR-14](#adr-14-railway-sem-proxy-próprio) | Railway, sem proxy próprio |

---

## ADR-01. Banco e esquema compartilhados, com `tenant_id`

**Contexto.** Vários campi numa aplicação, com isolamento e administração independente.

| Alternativa | Vantagens | Desvantagens |
|---|---|---|
| Banco por campus | Isolamento físico; backup por campus | Uma instância de banco e um conjunto de migrations por campus; provisionamento de infraestrutura a cada campus; consultas globais impossíveis; custo |
| Esquema PostgreSQL por campus (`django-tenants`) | Isolamento forte; código quase inalterado | Migrations rodam N vezes; usuários compartilhados entre campi ficam no esquema público com tabelas de vínculo especiais; dependência externa; `search_path` em conexões persistentes; provisionamento cria esquema (DDL em tempo de execução) |
| **Tabelas compartilhadas com `tenant_id`** | Uma migration; usuário único entre campi natural; provisionamento só de dados; indicadores globais fáceis | Isolamento lógico: depende de código e de restrições |

**Decisão.** Tabelas compartilhadas, como pedido.

**Consequências.** O isolamento é responsabilidade da aplicação (ADR-03, ADR-08) com reforço no banco (ADR-04). Backup e restauração são da base inteira; restaurar um campus isolado exige script.

## ADR-02. Manter o PostgreSQL

**Contexto.** O pedido citava MySQL; o projeto usa PostgreSQL 17.

| Alternativa | Avaliação |
|---|---|
| Migrar para MySQL | Perde `ExclusionConstraint` (`booking_no_overlap`, `bookings/models.py:599`), que impede agendamentos sobrepostos no banco (ADR 10 do projeto); a regra teria de virar trava na aplicação. Perde índices e unicidades parciais (`import_pending_operation_idx`, `outbox_entry_pending_unique`, que o MySQL não suporta), `nulls_distinct=False` (usado em `allocation_unique`) e RLS; as unicidades por `Lower(...)` dependeriam de índices funcionais do MySQL 8, com outra semântica de collation. Exige migrar dados e reescrever a documentação de operação |
| **Manter PostgreSQL** | Nenhuma perda; a Railway tem template de PostgreSQL 17 com `btree_gist`, já conferido no projeto |

**Decisão.** Manter PostgreSQL (confirmado pelo responsável em 16/12/2026).

## ADR-03. Filtro no manager padrão com avaliação tardia e falha sem contexto

**Contexto.** Evitar escrever `tenant=` em ≈ 240 consultas e não depender da memória do desenvolvedor.

| Alternativa | Avaliação |
|---|---|
| Filtro manual em cada consulta | Muitas alterações; um esquecimento vaza dados |
| `get_queryset()` que lê o contexto ao **criar** o queryset | Quebra querysets criados no carregamento do módulo (`schedule/forms.py:216`, `:279`, `:357`) |
| Monkey patching do ORM / `QuerySet` global | Frágil entre versões do Django; afeta models globais |
| Biblioteca (`django-scopes`, `django-multitenant`) | `django-scopes` tem a mesma ideia de "falhar sem escopo"; adiciona dependência e convenções próprias; `django-multitenant` é voltada a Citus |
| **`TenantManager` padrão + expressão `CurrentTenantId` resolvida ao compilar o SQL + `TenantContextMissing`** | Usa só API pública; funciona com querysets de módulo, gerenciadores relacionados, subqueries, agregações, `update`/`delete`; nunca devolve tudo por engano |

**Decisão.** A última, com `Model.all_tenants` explícito para a plataforma e workers, liberado só em `platform_scope(reason)`.

**Consequências.** `_base_manager` e `JOIN`s continuam sem filtro (limitação documentada); integridade de escrita no `save()`/`bulk_create()` é obrigatória; check `tenancy.E001` garante o manager certo.

## ADR-04. FKs compostas no banco; RLS adiada

**Contexto.** O filtro do ORM não cobre SQL cru, `_base_manager` e `JOIN`s.

| Alternativa | Avaliação |
|---|---|
| Só ORM | Simples; cobertura depende de disciplina |
| FKs compostas `(tenant_id, x_id)` | Garante no banco que relações não cruzam campi; custo baixo; não depende de conexão |
| Row-Level Security | Cobre leitura até em SQL cru; mas exige `SET LOCAL` por transação, `FORCE ROW LEVEL SECURITY`, papel com `BYPASSRLS` para workers e cuidado com conexões persistentes e PgBouncer |

**Decisão.** FKs compostas nas relações críticas na fase F9; RLS só após medição e se houver SQL cru relevante.

**Implementação e medição (F9, 16/12/2026).** As FKs compostas cobrem todas as 28 relações entre models de campus, e não só as críticas, com 14 `UNIQUE (tenant_id, id)` nos destinos (`tenancy/composite_keys.py`, migration `tenancy.0004`). Elas são adiadas até o fim da transação, como as FKs do Django, e a operação é idempotente: uma migration futura com FK nova entre models de campus a repete, e um teste falha enquanto faltar alguma. O RLS foi medido numa base temporária com as tabelas da grade (3.000 aulas) e as políticas por `current_setting`, com `pgbench`, 4 clientes por 15 s: 1,13 ms por consulta sem RLS, 1,15 ms com `SET LOCAL` sem política e 1,04 ms com RLS forçado, diferença dentro do ruído. O custo de desempenho não impede o RLS; o que o adia são os pontos operacionais acima (`SET LOCAL` exige transação em toda leitura, conexões persistentes, papel com `BYPASSRLS` para os workers e o `platform_scope`) e o fato de o projeto não ter SQL cru fora dos utilitários, conferido por teste. A medição também confirmou que, sem `SET LOCAL`, a consulta com RLS falha em vez de devolver tudo.

## ADR-05. Subdomínio por campus e sessão compartilhada

**Contexto.** Abordagem A (subdomínios) × B (domínio central com campus na sessão). Análise em [troca de instituição](troca-de-instituicao.md#2-abordagens).

**Decisão.** Abordagem A. Campus sempre pelo host. `SESSION_COOKIE_DOMAIN=.ifagenda.com.br` para conta única sem novo login; `CSRF_COOKIE_DOMAIN` host-only.

**Alternativa registrada.** Cookie host-only e token de troca de uso único, para quando houver domínio próprio de campus.

**Consequências.** Nada além da aplicação pode ser publicado sob o domínio; slugs reservados; sessão invalidada na implantação.

## ADR-06. Perfis por campus

**Contexto.** Hoje `Role` é global e só o superadmin a gerencia. O pedido quer que o administrador do campus defina "papéis e permissões".

| Alternativa | Avaliação |
|---|---|
| Perfis globais, só a plataforma edita | Padronização entre campi; campus não adapta perfis; plataforma vira gargalo |
| **Perfis por campus, copiados de um modelo no provisionamento** | Autonomia do campus; permissões novas precisam ser concedidas em cada campus (migration itera) |
| Perfis globais + perfis locais | Mais flexível; dobra a complexidade de telas e regras |

**Decisão.** Perfis por campus (confirmado na F0, em 16/12/2026).

## ADR-07. Sem signals novos

**Contexto.** Signals (`pre_save`, `m2m_changed`, `class_prepared`) foram avaliados para preencher e conferir o tenant.

**Decisão.** Não usar. `pre_save`/`post_save` não disparam em `bulk_create` e `update()`, que o projeto usa (diagnóstico 5.3); `m2m_changed` não existe para through explícito criado por `bulk_create`; regras em signals ficam fora do model, contra o ADR 1 do projeto. O mecanismo usa `save()`, `TenantQuerySet`, middleware e `ContextVar`, chamados explicitamente. `Allocation.teachers` ganha through explícito.

**Consequências.** Os signals existentes (auditoria de login/logout/reset e invalidação do cache público) permanecem, adaptados ao campus.

## ADR-08. Vínculo como fonte de verdade da autorização

**Decisão.**
- `Membership` (vínculo) guarda perfil, `is_tenant_admin` e situação por campus; `UniqueConstraint(user, tenant)`.
- `is_tenant_admin` equivale, dentro do campus, ao superadmin de hoje.
- `User.is_superadmin` passa a significar administrador da plataforma, **sem** acesso implícito aos campi. A migração cria vínculo de administrador em Salinas para os superadmins atuais.
- `User.is_active` = bloqueio da conta (plataforma); `Membership.is_active` = acesso ao campus.
- Ao associar conta existente, o administrador do campus fica sabendo que o e-mail tem conta (risco aceito na F0: contas institucionais). O convite com aceite foi descartado.
- `tenant` no vínculo é `PROTECT` (o pedido sugeria `CASCADE`).

**Alternativa rejeitada.** Flag de administrador no usuário: daria privilégio em todos os campi.

## ADR-09. Domínio derivado do slug

**Contexto.** O exemplo do pedido tinha `Tenant.domain` único e obrigatório.

**Decisão.** Não guardar o domínio completo. O host é `{slug}.{DJANGO_TENANT_BASE_DOMAIN}`; `custom_domain` opcional para o futuro.

**Motivo.** Evita duas fontes de verdade e permite usar a mesma base em homologação (`*.homolog…`) e desenvolvimento (`*.localhost`).

**Situação (F0).** O domínio de produção ainda não existe e será escolhido no fim; a decisão não bloqueia a implementação, porque ele entra só por `DJANGO_TENANT_BASE_DOMAIN`.

## ADR-10. Tenant desnormalizado nos filhos

**Contexto.** `SpaceName`, `ClassGroup`, `TimeSlot`, `ImportRow`, `RolePermission`, `AllocationTeacher` poderiam herdar o campus do pai por `JOIN`.

**Decisão.** Todos têm `tenant_id` próprio.

**Motivo.** Filtro direto sem `JOIN`; o filtro automático só atua na tabela raiz da consulta, então filhos sem coluna ficariam sem filtro em consultas diretas; FKs compostas (ADR-04) precisam da coluna.

**Custo.** Uma coluna e um índice por tabela; coerência garantida no `save()` e no banco.

## ADR-11. SMTP da plataforma, regras gerais por campus

**Decisão.** `SystemSetting` com `tenant` nulo para SMTP e obrigatório para configurações gerais. O campus define o nome do remetente.

**Alternativa.** SMTP por campus: cada campus teria de gerir credenciais e SPF/DKIM; possível no futuro, já que o model aceita. SMTP único confirmado na F0.

## ADR-12. Painel global em app próprio com URLConf por host

**Decisão.** App `platform_admin`, servido só em `admin.`; URLConf escolhido pelo `TenantMiddleware`; sem `django.contrib.admin` (mantém o ADR 3 do projeto).

**Motivo.** Uma rota que não existe no host do campus é mais segura do que uma rota existente protegida só por permissão.

## ADR-13. Migração de Salinas em janela curta

**Decisão.** Uma janela de 15 a 30 min, com backup externo, migrations "adicionar nulo → preencher → exigir", verificação por SQL e rollback por migrations reversas ou restauração. A alternativa progressiva (três versões) fica documentada para o caso de a janela não ser possível.

## ADR-14. Railway, sem proxy próprio

**Contexto.** Avaliado colocar um nginx como balanceador antes da implementação. Hospedagem confirmada na Railway em 16/12/2026.

| Alternativa | Avaliação |
|---|---|
| nginx na frente do `web` | Duplica o que a borda da Railway já faz (TLS wildcard, HTTPS, WebSocket); um salto e um serviço a mais; risco de perder o `Host` original ou de confiar no `X-Forwarded-For` errado |
| **Borda da Railway + réplicas do `web`** | Balanceamento já incluído; nenhuma configuração extra de proxy |

**Decisão.** Sem nginx. Escala por réplicas do `web`, com Redis obrigatório e cache host → campus invalidado por geração no Redis ([domínios, 9](dominios-e-infraestrutura.md#9-proxy-reverso-e-réplicas)).

**Consequências.** Rate limit só na aplicação. Mudar de hospedagem reabre a decisão.

---

## Revisão crítica final

| # | Pergunta | Conclusão |
|---|---|---|
| 1 | A herança `TenantAwareModel` é compatível com os models atuais? | **Sim**, com ajustes conhecidos: `NamedRecord` passa a herdar dela (abstrata em cadeia é suportada); as filhas redeclaram as unicidades; ≈ 20 managers trocam de base; `as_manager()` troca por `TenantManager.from_queryset()`; a M2M `Allocation.teachers` ganha through explícito. Não há herança multi-tabela, proxy ou GFK que complique |
| 2 | O filtro cobre os caminhos de consulta previstos? | **Cobre** os caminhos que o código usa: managers, querysets de módulo, `get_object_or_404`, relações reversas e M2M, `prefetch`, agregações na raiz, paginação, `update`/`delete` em massa. **Não cobre** sozinho: FK direta, `select_related`, `JOIN`s, SQL cru |
| 3 | O que contorna o filtro? | `_base_manager`, `JOIN`s, `raw()`/`cursor()`/`RawSQL`/`extra()`, `all_tenants`, managers mal declarados, models globais, caches e canais. Cada um tem controle em [filtro, 6](filtro-global-e-tenant-context.md#6-o-que-escapa-do-filtro) |
| 4 | O `TenantContext` é seguro em requisições concorrentes? | **Sim**: `ContextVar` com cópia por tarefa no ASGI, preservado no `sync_to_async`, sempre restaurado com `reset` em `finally`. `threading.local` foi descartado. Limite: `StreamingHttpResponse` (não usado hoje) |
| 5 | `Membership` permite múltiplos vínculos? | **Sim**: N vínculos por usuário, um por campus (`membership_user_tenant_unique`) |
| 6 | Privilégios administrativos são independentes por campus? | **Sim**: `is_tenant_admin` e perfil no vínculo; `has_perm` lê o vínculo do host; cache de permissões por campus; continuidade por campus |
| 7 | A troca de instituição mantém o contexto correto? | **Sim**: a troca só redireciona; o campus da nova requisição vem do host, e o vínculo é validado de novo |
| 8 | Subdomínio e campus ativo permanecem coerentes? | **Sim por construção**: não existe "campus ativo" separado do host. A sessão não decide o campus |
| 9 | A administração global está isolada da local? | **Sim**: URLConf diferente por host (rotas inexistentes nos campi), `is_superadmin` só por comando, administrador da plataforma sem poder implícito nos campi |
| 10 | A migração de Salinas preserva os dados? | **Sim**: só acrescenta colunas e tabelas; IDs e sequências intactos; verificação por contagem, nulos e vínculos; reversas e backup externo |
| 11 | O provisionamento automático é viável na Railway? | **Sim**, porque é só de dados: o wildcard (`*.ifagenda.com.br`, com `_acme-challenge` para o certificado) cobre todos os slugs. Exigências: domínio com DNS gerenciável e apex com CNAME flattening; dois domínios customizados no serviço `web` |
| 12 | Há risco de vazamento entre instituições? | **Residual**, nos pontos da [segurança, 7](seguranca-e-isolamento.md#7-riscos-residuais): SQL cru futuro, FK cruzada por caminho imprevisto (mitigada por FKs compostas), cookie compartilhado se algo além da aplicação for publicado no domínio. Nenhum risco conhecido no código atual após a implementação proposta |

### Pontos da proposta inicial ajustados

| Proposta inicial | Problema | Ajuste |
|---|---|---|
| MySQL | O projeto depende de recursos do PostgreSQL | Manter PostgreSQL (ADR-02) |
| `Tenant.domain` obrigatório e único | Duplica o slug; quebra entre ambientes | Domínio derivado; `custom_domain` opcional (ADR-09) |
| "Sobrescrever o Manager" | Sozinho não cobre FK direta, `JOIN`s, SQL cru; ler o contexto na criação do queryset quebra forms | Expressão tardia + integridade de escrita + FKs compostas (ADR-03, ADR-04) |
| `UsuarioTenant.tenant` com `CASCADE` | Apagar campus apagaria vínculos em silêncio | `PROTECT`; campus é desativado |
| Superadmin atual mantido como está | Daria acesso total a todos os campi | Administrador da plataforma sem acesso implícito (ADR-08) |
| Perfil (`Role`) e `UserRole` globais | Um perfil por usuário em todos os campi | Perfil no vínculo e por campus (ADR-06) |
| `salinas.ifagenda.com.br/admin/` como painel separado | Duplicaria telas e regras | `/admin/` é só um índice das telas de gestão existentes |
| App chamado `platform` | Colide com o módulo `platform` da biblioteca padrão | `platform_admin` |
| Signals para o filtro | Não disparam em `bulk_create`/`update` | Nenhum signal novo (ADR-07) |
