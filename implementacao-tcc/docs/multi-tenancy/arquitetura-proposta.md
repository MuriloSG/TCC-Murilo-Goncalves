# Arquitetura proposta

**Shared Database + Shared Application + Tenant Isolation**, com o PostgreSQL atual. Uma aplicação Django, um banco, um esquema; cada linha de dado de campus carrega `tenant_id`.

## 1. Visão geral

```text
                 DNS: ifagenda.com.br, *.ifagenda.com.br  ──►  Railway (TLS, proxy)
                                                                   │
                         ┌─────────────────────────────────────────┴──────────────┐
                         │  web (Daphne / ASGI)                                    │
                         │   HTTP:  TenantMiddleware ► Session ► Auth ►            │
                         │          MembershipMiddleware ► PermissionMiddleware ►  │
                         │          AuditMiddleware ► view                         │
                         │   WS:    TenantScopeMiddleware ► AuthMiddlewareStack    │
                         └────────────┬────────────────────────────┬──────────────┘
                                      │ ORM (TenantManager)         │ Redis (cache por tenant,
                                      ▼                             │  grupos por tenant)
                         PostgreSQL 17 (tenant_id em cada tabela de campus)
                                      ▲
            worker (process_outbox) ──┤  reservam globalmente, executam em tenant_context(item.tenant)
     import_worker (process_imports) ─┘
```

| Endereço | Quem atende | URLConf |
|---|---|---|
| `ifagenda.com.br` (e `www.`) | página institucional, login central e escolha de campus | `config.urls_public` (novo) |
| `admin.ifagenda.com.br` | administração global | `platform_admin.urls` (novo) |
| `<slug>.ifagenda.com.br` | o campus | `config.urls` (atual) |

O `TenantMiddleware` escolhe o URLConf por host (`request.urlconf`). Assim as rotas da plataforma **não existem** nos hosts de campus, e as do campus não existem no host `admin.`: conhecer o endereço não basta para alcançá-las.

## 2. Componentes novos

| Componente | Onde | Função |
|---|---|---|
| `Tenant` | `tenancy/models.py` | Campus: nome, sigla, slug, domínio, situação, identidade visual |
| `Membership` (`UsuarioTenant`) | `tenancy/models.py` | Vínculo usuário × campus, com perfil, `is_tenant_admin`, situação |
| `TenantAwareModel` | `tenancy/models.py` | Base abstrata com a FK `tenant`, `TenantManager` e validação de escrita |
| `TenantQuerySet` / `TenantManager` | `tenancy/managers.py` | Filtro automático pelo tenant corrente; exceção sem contexto |
| `tenancy/context.py` | — | `ContextVar` do tenant; `tenant_context()`, `current_tenant()`, `platform_scope()` |
| `TenantMiddleware` | `tenancy/middleware.py` | Host → tenant; escolhe URLConf; define e limpa o contexto |
| `MembershipMiddleware` | `tenancy/middleware.py` | Depois da autenticação: exige vínculo ativo no campus; carrega o vínculo em `request.membership` |
| `TenantScopeMiddleware` | `tenancy/asgi.py` | O mesmo para WebSocket (escopo ASGI) |
| `provision_tenant` | `tenancy/provisioning.py` | Cadastro atômico e idempotente de campus |
| App `platform_admin` (o nome `platform` colidiria com o módulo `platform` da biblioteca padrão) | `platform_admin/` | Telas do painel global |

Nenhum signal novo é criado. O isolamento depende de manager, queryset, `save()`, middleware e `ContextVar`, todos chamados explicitamente (ADR-07).

## 3. Fluxo de uma requisição HTTP

1. A requisição chega com `Host: salinas.ifagenda.com.br` (ou `X-Forwarded-Host`, ver [domínios](dominios-e-infraestrutura.md)).
2. `SecurityMiddleware`/`CommonMiddleware`: `get_host()` valida contra `ALLOWED_HOSTS = ['.ifagenda.com.br']`.
3. **`TenantMiddleware`** (logo depois do `SecurityMiddleware`):
   - extrai o rótulo à esquerda do domínio base (`DJANGO_TENANT_BASE_DOMAIN`);
   - `admin` → URLConf da plataforma, contexto de plataforma, **sem tenant**;
   - vazio ou `www` → URLConf público;
   - outro rótulo → busca `Tenant` ativo pelo slug (cache de 60 s no alias `default`); não encontrado ou inativo → 404 genérico, sem revelar se o campus existe;
   - define `request.tenant` e abre `tenant_context(tenant)`; o contexto é desfeito no `finally`, mesmo com exceção.
4. `SessionMiddleware`, `AuthenticationMiddleware`, allauth.
5. **`MembershipMiddleware`**: para usuário autenticado num host de campus, carrega o vínculo ativo (`Membership` do usuário com o tenant corrente). Sem vínculo ativo:
   - rotas públicas do campus (calendário público, login, recuperação de senha) seguem;
   - demais rotas → página "sem acesso a este campus" (403) com link para os campi em que tem vínculo.
6. `PermissionMiddleware`: inalterado na forma; `user.has_perm()` passa a consultar o perfil **do vínculo corrente** (ver [usuários](usuarios-e-autorizacao.md)).
7. `AuditMiddleware`: o `Actor` passa a levar o tenant; o `AuditLog` grava `tenant_id`.
8. View → forms/models → `Model.objects` filtra por `current_tenant()`.
9. Resposta; o `TenantMiddleware` restaura o contexto anterior (`ContextVar.reset(token)`).

## 4. Fluxo do WebSocket

`config/asgi.py` passa a montar `AllowedHostsOriginValidator(TenantScopeMiddleware(AuthMiddlewareStack(URLRouter(...))))`. O `TenantScopeMiddleware` lê o `host` dos cabeçalhos do escopo, resolve o tenant como no HTTP e grava `scope['tenant']`. O `NotificationsConsumer.connect` (`notices/consumers.py:17`) passa a recusar a conexão se o usuário não tiver vínculo ativo com `scope['tenant']`, e o grupo vira `notificacoes-{tenant_id}-{user_id}`. `close_connections(user_id)` passa a receber o tenant ou a fechar os grupos de todos os vínculos do usuário.

## 5. Processos em segundo plano

| Processo | Reserva | Execução |
|---|---|---|
| `process_outbox` | `OutboxEntry.all_tenants.due()…select_for_update(skip_locked=True)` dentro de `platform_scope('outbox')` | `with tenant_context(entry.tenant)` (ou sem tenant, para e-mails da plataforma) |
| `process_imports` | `Import.all_tenants.due()…` dentro de `platform_scope('imports')` | `with tenant_context(importation.tenant), acting_as(...)` |
| comandos de gestão | — | `--tenant <slug>` obrigatório para comandos de dados de campus; `--all-tenants` explícito quando fizer sentido |

O contexto nunca é herdado de uma iteração para a outra: cada item abre e fecha o seu bloco.

## 6. Responsabilidades por papel

| Papel | Onde atua | Origem da autorização |
|---|---|---|
| Administrador da plataforma | `admin.ifagenda.com.br` | `User.is_superadmin` (renomeável para `is_platform_admin`) + login recente |
| Administrador do campus | `<slug>.ifagenda.com.br`, telas de gestão existentes | `Membership.is_tenant_admin` do vínculo com **aquele** campus |
| Usuário do campus | `<slug>.ifagenda.com.br` | Perfil (`Role`) do vínculo com aquele campus |
| Visitante | calendário público do campus | Nenhuma; só dados públicos do tenant do host |

O administrador da plataforma **não** ganha acesso implícito aos dados dos campi. Para agir num campus ele precisa de um vínculo (que fica auditado) ou de uma operação explícita de `platform_scope` no painel global.

## 7. Camadas de isolamento

| Camada | Mecanismo | Protege contra |
|---|---|---|
| 1. Roteamento | URLConf por host; 404 para host desconhecido/inativo | Painel global em host de campus; campus inexistente |
| 2. Vínculo | `MembershipMiddleware` | Usuário sem vínculo ou com vínculo inativo |
| 3. Permissão | `PermissionMiddleware` + `has_perm` pelo vínculo | Ação sem perfil adequado naquele campus |
| 4. Leitura | `TenantManager` padrão; exceção sem contexto | Consulta que esquece o filtro; IDs manipulados na URL |
| 5. Escrita | `TenantAwareModel.save()` e `TenantQuerySet.bulk_create()` | Registro gravado no campus errado; FK para objeto de outro campus |
| 6. Banco (fase de endurecimento) | FKs compostas e/ou RLS do PostgreSQL | Falhas das camadas 4 e 5, SQL cru, bugs futuros |
| 7. Testes | Suíte de isolamento com dois campi | Regressões |

As camadas 4 e 5 são o "filtro global" pedido. A camada 6 existe porque o filtro no ORM **não** é absoluto ([limitações](filtro-global-e-tenant-context.md#6-o-que-escapa-do-filtro)).

## 8. Configurações por campus e da plataforma

| Configuração | Escopo proposto | Motivo |
|---|---|---|
| `GeneralSettings` (aprovação manual, prazo de cancelamento, auditoria) | campus | Regras de cada campus |
| SMTP | plataforma | Uma conta de envio; senha cifrada com `CREDENTIALS_KEY`; campus só define o nome do remetente |
| Identidade visual (nome, sigla, logotipo, cor) | campus, no `Tenant` | Substitui os textos fixos de Salinas |
| Domínio de e-mail institucional (`ifnmg.edu.br`) | plataforma | Todos os campi são IFNMG; vira configuração se outra instituição entrar |
| Catálogo de permissões (`Permission`) | plataforma | Código define as ações |

## 9. Fora do escopo desta proposta

- Banco ou esquema separado por campus (avaliado e descartado, ADR-01).
- Domínio próprio por campus: previsto como evolução ([domínios](dominios-e-infraestrutura.md#8-domínios-personalizados-no-futuro)).
- API pública: não existe hoje; as regras de isolamento valem para ela se for criada.
- Compartilhamento de dados entre campi (por exemplo, um espaço usado por dois campi): não suportado; cada registro pertence a um campus.
