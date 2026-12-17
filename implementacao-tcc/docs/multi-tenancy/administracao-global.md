# Administração global da plataforma

> **Implementado na F8 (16/12/2026).** O que mudou em relação a esta proposta está no [plano](plano-de-implementacao.md#f8-administração-global-e-provisionamento): sem acesso de suporte nem edição de conta compartilhada; a confirmação da senha é própria do projeto; as rotas não usam namespace, e as do servidor de e-mail mantêm os nomes `settings_email*`.

## 1. Situação atual (encontrado no código)

- Não há `django.contrib.admin` (`config/settings.py:63-87`) e o projeto decidiu não usá-lo (ADR 3 em [`../decisoes/README.md`](../decisoes/README.md)): ele autoriza por `is_staff`/`is_superuser` e contornaria as operações que garantem as regras.
- O superadmin (`User.is_superadmin`) é criado e promovido por comando (`create_superadmin`, `set_superadmin`) e hoje tem acesso total aos dados.
- Reaproveitável: o padrão de telas próprias (`ui/` com componentes, tabelas, paginação), o `AuditLog`, o `PermissionMiddleware`, o outbox para e-mails e o comando `create_superadmin`.

## 2. Proposta

Um app novo, `platform_admin`, servido **apenas** em `admin.ifagenda.com.br`, com URLConf próprio escolhido pelo `TenantMiddleware`. O app `platform` não é usado como nome porque colidiria com o módulo `platform` da biblioteca padrão do Python.

| Aspecto | Decisão |
|---|---|
| Endereço | `admin.<domínio base>`; nenhum caminho do painel existe nos hosts de campus |
| Quem entra | `User.is_active` e `User.is_superadmin` (administrador da plataforma). Vínculos e `is_tenant_admin` não contam |
| Autenticação | O mesmo login (allauth); exigência de login recente (≤ 15 min) para ações de escrita, por reautenticação (`allauth` oferece `reauthenticate`) |
| Contexto | Sem tenant. Leituras globais usam `Model.all_tenants` dentro de `platform_scope(reason)`. Ações dentro de um campus abrem `tenant_context(campus)` explicitamente |
| Auditoria | Toda ação grava `AuditLog` com `tenant` nulo (ou o campus afetado) e `origin='PLATAFORMA'` |
| Proteção de rotas | Matriz própria em teste, como `accounts/tests/test_route_protection.py`: toda rota do URLConf da plataforma precisa estar classificada |
| Concessão | `is_superadmin` continua só por comando (`set_superadmin`), nunca por tela. Isso evita que um administrador do campus se promova |

Três papéis que não se confundem:

| | Administrador da plataforma | Administrador do campus | Usuário comum |
|---|---|---|---|
| Fonte | `User.is_superadmin` | `Membership.is_tenant_admin` | `Membership.role` |
| Escopo | Plataforma (`admin.`) | Um campus | Um campus |
| Acessa dados de um campus | Só por ação explícita e auditada (ou vínculo próprio) | Os do seu campus | Os permitidos pelo perfil |
| Entra no painel global | Sim | **Não** (404 em host de campus; 403 em `admin.`) | Não |

## 3. Funcionalidades

| Tela | Conteúdo | Observações |
|---|---|---|
| Campi | Lista com nome, sigla, slug, situação, nº de vínculos ativos, data de criação | `Tenant` não é tenant-aware; contagens via `Membership` |
| Novo campus | Nome, sigla, slug, administrador inicial (e-mail) | Chama `provision_tenant` ([provisionamento](provisionamento-de-tenants.md)) |
| Editar campus | Nome, sigla, cor, logotipo, nome do remetente | Slug só editável antes do primeiro acesso |
| Ativar/desativar campus | Com confirmação e motivo | Desativar não apaga dados |
| Administradores do campus | Lista dos vínculos com `is_tenant_admin`; nomear/retirar | Respeita a continuidade administrativa por campus |
| Usuários (contas) | Busca global por e-mail/nome; vínculos de cada conta; bloquear/desbloquear conta (`User.is_active`); alterar e-mail/nome/`username` de conta compartilhada | Única tela que lista usuários de todos os campi |
| Acesso de suporte | Cria vínculo temporário do administrador da plataforma com um campus, com prazo e motivo | Auditado; o campus vê o vínculo na sua lista |
| Indicadores | Nº de campi ativos, usuários, vínculos, solicitações e agendamentos por campus no mês | Somente contagens agregadas (`all_tenants` + `values('tenant').annotate(...)`) |
| Auditoria da plataforma | `AuditLog` com `tenant` nulo e filtro por campus | Mesmo layout da auditoria existente (`audit/views.py`) |
| Configurações globais | SMTP da plataforma (hoje em **Configurações > E-mail**), domínio institucional de e-mail | Move a tela SMTP de `system_settings` para cá |

## 4. Rotas propostas (URLConf `platform_admin.urls`)

| Rota | Nome | Permissão |
|---|---|---|
| `/` | `platform_admin:home` | administrador da plataforma |
| `/campi/`, `/campi/novo/`, `/campi/<slug>/`, `/campi/<slug>/editar/`, `/campi/<slug>/situacao/` | `platform_admin:tenant_*` | idem + login recente na escrita |
| `/campi/<slug>/administradores/` | `platform_admin:tenant_admins` | idem |
| `/contas/`, `/contas/<id>/` | `platform_admin:user_*` | idem |
| `/auditoria/` | `platform_admin:audit` | idem |
| `/configuracoes/email/` | `platform_admin:smtp` | idem |
| `/contas/login/`, `/contas/logout/` e recuperação de senha | allauth | públicas |

O `PermissionMiddleware` é reaproveitado: as views da plataforma declaram `permission_required = 'PLATAFORMA.ADMINISTRAR'`, e `has_perm` só devolve verdadeiro para essa família quando não há tenant no contexto e o usuário é administrador da plataforma ([usuários, seção 4](usuarios-e-autorizacao.md#4-nova-regra-de-has_perm)).

## 5. Segurança

- **Defesa por roteamento**: em `salinas.ifagenda.com.br/campi/` a rota não existe (404).
- **Defesa por autorização**: em `admin.ifagenda.com.br`, um administrador de campus autenticado recebe 403 em todas as rotas.
- **Sem parâmetro de escopo**: nenhuma rota aceita `?tenant=` para "ver como"; o campus alvo vem do slug na URL do próprio painel e é resolvido por `Tenant.objects.get(slug=…)`.
- **Ações cross-tenant explícitas**: cada view que lê dados de campi abre `platform_scope('motivo')`; o motivo é gravado.
- **Bootstrap**: o primeiro administrador da plataforma é criado por `create_superadmin` (já existe).
