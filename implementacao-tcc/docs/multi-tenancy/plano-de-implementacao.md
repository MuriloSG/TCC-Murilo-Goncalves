# Plano de implementação

As fases da sugestão inicial foram reordenadas pelas dependências encontradas no código. Duas diferenças principais:

1. **A identificação por subdomínio vem antes da migração de Salinas.** O filtro global sem contexto lança exceção, então a suíte e a aplicação só funcionam depois que algo define o contexto (middleware e mixin de testes).
2. **A autorização por vínculo vem junto com a migração dos models**, porque `UserRole` é substituída por `Membership.role` e o perfil (`Role`) passa a ser do campus.

Cada fase termina com a suíte verde e pode ser revisada em separado (um PR por fase).

As estimativas consideram um desenvolvedor que conhece Django e o projeto. A base para o dimensionamento está no [diagnóstico](diagnostico-atual.md): 27 models, ≈ 20 managers/querysets, ≈ 240 consultas fora dos models, 97 views protegidas, 700 testes (teto de 800) e 3 processos.

## Visão geral

| Fase | Nome | Depende de | Horas |
|---|---|---|---|
| F0 | Preparação e decisões | — | 6 |
| F1 | Núcleo `tenancy`: `Tenant`, contexto, managers, `TenantAwareModel` | F0 | 24 |
| F2 | Contexto na requisição e nos testes | F1 | 24 |
| F3 | Models tenant-aware, migrations e Salinas | F1, F2 | 40 |
| F4 | `Membership` e autorização por vínculo | F3 | 36 |
| F5 | Componentes transversais (cache, tempo real, workers, e-mails, auditoria, configurações, comandos) | F3, F4 | 32 |
| F6 | Troca de instituição e páginas do apex | F4 | 16 |
| F7 | Administração do campus | F4 | 28 |
| F8 | Administração global e provisionamento | F4, F5 | 40 |
| F9 | Endurecimento de segurança | F3–F8 | 24 |
| F10 | Infraestrutura Railway e domínio | F0 (paralela) | 10 |
| F11 | Homologação | F9, F10 | 16 |
| F12 | Produção e migração de Salinas | F11 | 8 |
| F13 | Contração (`UserRole`) e documentação | F12 | 12 |
| | **Subtotal** | | **316** |
| | Contingência (20%) | | 64 |
| | **Total** | | **≈ 380 h** |

Caminho crítico: F0 → F1 → F2 → F3 → F4 → F5 → F8 → F9 → F11 → F12. F6, F7 e F10 correm em paralelo depois de F4 (F10 a qualquer momento).

---

## F0. Preparação e decisões

- **Situação:** **concluída em 16/12/2026.** Decisões no [README](README.md#decisões-da-f0).
- **Objetivo:** fechar as decisões abertas antes de escrever código.
- **Alterações:** nenhuma no código.
- **Decisões:** sem base de Salinas com dados reais; perfis por campus (ADR-06); SMTP da plataforma (ADR-11); associar conta existente direto (ADR-08); `username` global; domínio a definir no fim (só variável); Railway Pro sem nginx (ADR-14); teto de 800 testes.
- **Riscos:** começar sem a decisão de perfis obrigaria a refazer F3/F4.
- **Critério de conclusão:** decisões registradas.
- **Horas:** 6.

## F1. Núcleo `tenancy`

- **Situação:** **concluída em 16/12/2026.** O check ganhou também o `tenancy.E002` (manager adicional que não filtra), e as escritas em massa (`bulk_create`, `bulk_update`, `update()`) aplicam as conferências do `save()`.
- **Objetivo:** mecanismo de isolamento pronto e testado isoladamente, ainda sem uso pelos models.
- **Alterações:** app `tenancy` com `Tenant`, `context.py` (`tenant_context`, `platform_scope`, `current_tenant`), `expressions.py` (`CurrentTenantId`), `managers.py` (`TenantQuerySet`, `TenantManager`, `UnscopedManager`), `TenantAwareModel`, exceções, check `tenancy.E001`, `testing.py`.
- **Apps/models:** `tenancy` (novo); `config/settings.py` (`INSTALLED_APPS`).
- **Arquivos:** `tenancy/*`, `config/settings.py`.
- **Riscos:** semântica da expressão tardia em casos raros (`union`, `values()` + `distinct`); cobrir nos testes.
- **Critério de conclusão:** testes do 4.2 de [testes](estrategia-de-testes.md#42-filtro-global) verdes usando models de teste (`tenancy/tests/models.py`).
- **Testes:** filtro, escrita, ausência de contexto, aninhamento, async.
- **Horas:** 24. É código pequeno, mas é o coração da segurança e precisa de testes exaustivos.

## F2. Contexto na requisição e nos testes

- **Situação:** **concluída em 16/12/2026**, com quatro ajustes de escopo:
  - a migration `tenancy.0002_salinas` (passo 2 da [migração](migracao-campus-salinas.md#2-ordem-das-migrations)) veio para a F2, porque o middleware e os testes precisam de um campus com identificador estável. O slug é fixo (`salinas`), sem `DJANGO_INITIAL_TENANT_SLUG`;
  - o host dos testes é definido uma vez no `config.test_runner.TestRunner`: toda requisição do `Client` e do `RequestFactory` sai de `salinas.testserver`, sem alterar as classes de teste. O `TenantTestMixin` e o vínculo nos helpers (`roles.py`, `bookings/tests/base.py`, `system_settings/tests/base.py`) ficam para a F3 e a F4, quando os models passam a ter campus e o vínculo passa a existir;
  - o domínio base e o subdomínio `admin` respondem 404 até a F6 e a F8, que criam as rotas deles; o `config/urls_public.py` nasce na F6;
  - o cache do campus por slug (60 s, só campus ativo) é invalidado pelo `Tenant.save()` e `delete()`, agora e no commit.
- **Objetivo:** toda requisição e todo teste rodam com campus definido.
- **Alterações:** `TenantMiddleware` (host → campus, URLConf por host, 404), settings novos ([domínios, 5](dominios-e-infraestrutura.md#5-variáveis-de-ambiente-novas)), suporte a `*.localhost`, `TenantTestMixin` nas classes base de teste, `HTTP_HOST` nos clientes de teste.
- **Apps:** `tenancy`, `config`, testes de todos os apps (só classes base e helpers).
- **Arquivos:** `tenancy/middleware.py`, `config/settings.py`, `config/urls.py` (+ `config/urls_public.py`), `config/testing.py`, `accounts/tests/roles.py`, `bookings/tests/base.py`, `system_settings/tests/base.py`, `.env.example`, `compose.yaml`, `Makefile` (`dev-network`).
- **Dependências:** F1.
- **Riscos:** testes que montam URL absoluta com `SITE_URL` ou `testserver`.
- **Critério de conclusão:** suíte verde com o middleware ativo (models ainda sem tenant, então o filtro ainda não atua).
- **Horas:** 24.

## F3. Models tenant-aware, migrations e Salinas

- **Situação:** **concluída em 16/12/2026.** Diferenças em relação ao previsto:
  - as migrations ficaram em duas por app (`*_tenant_add`: coluna nula e preenchimento com Salinas por `tenancy.backfill.fill_tenant`; `*_tenant_required`: `NOT NULL` e unicidades por campus), testadas com reversão numa cópia da base de desenvolvimento;
  - a suíte roda dentro do Campus Salinas, aberto uma vez pelo `config.test_runner.TestRunner`, em vez de um `TenantTestMixin` por classe; teste sem campus usa `tenancy.context.without_tenant`, e thread de teste usa `config.testing.context_thread`;
  - os workers de importação e de e-mail já executam cada item no campus dele (previsto para a F5), para os processos continuarem funcionando entre as fases;
  - os docentes da aula são gravados por `Allocation.set_teachers`, com as instâncias carregadas, porque `teachers.set`/`add` montam as linhas só com identificadores e a conferência de campus custaria duas consultas por linha importada;
  - a unicidade `(campus, campo)` aparece no erro do campo no formulário, como antes com `unique=True`;
  - os índices com `tenant` à frente (seção 4.4 da [herança](tenant-e-heranca-de-models.md#44-constraints-e-índices)) ficaram para a F9: a FK já cria o índice de `tenant_id`, e só há um campus;
  - no DER físico, a coluna `tenant_id` aparece em cada tabela de campus, sem a ligação com `tenancy_tenant`.
- **Objetivo:** todos os models de campus com `tenant`, filtrados e com unicidades por campus; Salinas criado e dados preenchidos.
- **Alterações:** herança em `NamedRecord` e nos models da [classificação](tenant-e-heranca-de-models.md#31-pertencentes-a-um-campus); bases de managers/querysets; `AllocationTeacher`; `AuditLog`, `OutboxEntry`, `SystemSetting` especiais; migrations 1–4 e 6 da [migração](migracao-campus-salinas.md#2-ordem-das-migrations); `Role` por campus.
- **Apps:** `schedule`, `bookings`, `imports`, `notices`, `audit`, `outbox`, `system_settings`, `accounts` (só `Role`/`RolePermission`).
- **Arquivos:** `*/models.py`, `*/migrations/00xx_*`, `tenancy/migrations/*`.
- **Dependências:** F1, F2.
- **Riscos:** `QuerySet.as_manager()` esquecido (o check pega); `bulk_create` com FKs por id; nomes de restrições da tabela M2M; `accounts/migrations/0001_initial.py` cria perfis sem campus.
- **Critério de conclusão:** `check` sem erros; suíte verde; script de integridade zerado numa cópia da base.
- **Testes:** regressão completa + migração (4.7 de [testes](estrategia-de-testes.md#47-migração)).
- **Horas:** 40. São 21 models tenant-aware e 3 especiais, ≈ 20 managers, 8 restrições trocadas e as migrations de dados, que precisam de reversas.

## F3.1. Campus ativo da conta

- **Situação:** **concluída em 16/12/2026**, pedida antes da F4.
- **Objetivo:** a conta opera um campus por vez, em todos os aparelhos ([troca de instituição, 5.1](troca-de-instituicao.md#51-um-campus-por-vez-decidido-em-16122026-antes-da-f4)).
- **Alterações:** `User.active_tenant` e `User.activate_tenant` (migration `accounts/0005_user_active_tenant`); `tenancy.middleware.ActiveTenantMiddleware`; `tenancy.views.TenantSwitchView` em `/campus/trocar/`; o login pelo adaptador escolhe o campus do endereço; ação de auditoria `TROCAR_CAMPUS`; `tenancy.hosts.tenant_url`.
- **Testes:** `tenancy/tests/test_active_tenant.py` (adoção na primeira requisição, desvio de página, htmx e formulário, rotas liberadas, troca auditada, destino de outro endereço recusado, login); rota na matriz de `accounts/tests/test_route_protection.py`.
- **Na F4:** a confirmação passa a exigir o vínculo com o campus de destino.

## F4. `Membership` e autorização por vínculo

- **Situação:** **concluída em 16/12/2026.** Diferenças em relação ao previsto:
  - o `Membership` ficou em `accounts` (`accounts/models.py`), e não em `tenancy`, porque depende de `User` e `Role`; ele herda `TenantAwareModel`, e o recorte por campus vem do manager, como nos outros models. O `UserRole` foi removido pela migration `accounts/0006_membership`, que cria em Salinas o vínculo de cada conta com perfil e o de administrador para cada superadmin, e passa a situação da conta para o vínculo;
  - não há `MembershipMiddleware` separado: o `ActiveTenantMiddleware` da F3.1 exige o vínculo ativo antes da troca de campus e responde "sem acesso" (403) sem ele;
  - desativar e reativar na tela do campus mudam só o vínculo; `User.is_active` continua bloqueando a conta inteira, sem tela por enquanto (painel global);
  - o administrador do campus é promovido e rebaixado pelo `User.set_tenant_admin` e pelo comando `set_campus_admin`; a tela fica para a [administração do campus](administracao-do-tenant.md);
  - associar conta existente não envia e-mail de aviso nesta fase: a mensagem na tela informa que a conta foi associada;
  - o `create_superadmin` cria também o vínculo de administrador do campus de `--campus` (padrão `salinas`), para que a instalação tenha quem administre o primeiro campus;
  - a regra 6.2 vale para nome, e-mail e nome de usuário de conta com vínculo em outro campus; a regra do e-mail de superadmin, só por superadmin, continua;
  - no DER conceitual, entram Campus e Vínculo com o campus, com a nota de pertencimento.
- **Objetivo:** permissões, administração e continuidade por campus.
- **Alterações:** `Membership` + migration 5; `MembershipMiddleware`; `User.has_perm`/`effective_permissions`/`role`/`covers` por vínculo; `UserQuerySet.with_permission`/`with_administrative_capability` por campus; `lock_tenant_memberships`; `register`, `change_role`, `deactivate`, `reactivate`, `update_details` (regra 6.2); `check_role_assignable`/`check_account_manageable`; `accounts/views.py`, `accounts/forms.py`, `accounts/imports.py`; `notices/models.py:57`; `bookings/notifications.py:44`; permissões reservadas.
- **DER conceitual** (decidido em 16/12/2026): entra a entidade Campus, ligada só às entidades do topo da hierarquia (Semestre, Espaço, Docente, Curso, Disciplina e Perfil) e ao Usuário pelo vínculo, com a nota "Toda entidade, exceto Usuário e Permissão, pertence a um campus". As demais pertencem ao campus por elas. A especificação fica em `export_er_diagram`, e os diagramas são regenerados no mesmo commit.
- **Apps:** `accounts`, `tenancy`, `notices`, `bookings`.
- **Arquivos:** `accounts/models.py`, `accounts/permissions.py`, `accounts/views.py`, `accounts/forms.py`, `accounts/imports.py`, `accounts/middleware.py` (sem mudança de forma), `tenancy/models.py`, `tenancy/middleware.py`.
- **Dependências:** F3.
- **Riscos:** `accounts` tem 165 testes; muitos dependem de "superadmin passa em tudo". A regra de continuidade é a mais delicada.
- **Critério de conclusão:** testes 4.3 e 4.5 verdes; matriz de rotas sem regressão.
- **Horas:** 36. É o maior volume de regra de negócio alterada.

## F5. Componentes transversais

- **Situação:** **concluída em 16/12/2026.** Parte já tinha sido feita na F3 (workers em `tenant_context`, `enqueue` com o campus, auditoria por campus, configuração geral por campus e SMTP da plataforma). Na F5:
  - o cache público tem chave e geração por campus; o `watch` de `User` invalida os campi dos vínculos da conta, e o `clear_data`, todos os campi;
  - o `TenantScopeMiddleware` (`tenancy/asgi.py`) resolve o campus pelo host do handshake e recusa host sem campus; o consumidor exige vínculo ativo e o campus ativo da conta; o grupo é `notificacoes-<campus>-<usuário>`; a troca de campus encerra a conexão do campus anterior;
  - as filas de e-mail e de importação deixam esperando os itens de campus desativado, sem consumir tentativas, até a reativação; os envios da plataforma seguem;
  - o link do e-mail de senha usa o subdomínio do campus do envio, com o esquema e a porta de `SITE_URL` (`tenancy.hosts.site_url`), e o texto traz o nome do campus;
  - o context processor `tenancy.context_processors.campus` leva o campus aos templates: o login mostra o nome do campus do host, e o cabeçalho mostra o perfil (ou "Administrador do campus") e a sigla do campus;
  - nenhum comando de gestão precisou de `--tenant`: os que tocam dados de campus já recebem `--campus` (`create_superadmin`, `set_campus_admin`), os workers são globais e os demais tratam só de contas ou arquivos;
  - o encerramento das conexões pelo bloqueio global da conta (`User.is_active`) fica para o painel da plataforma, que é quem o fará.
- **Objetivo:** nada fora do ORM vaza entre campi.
- **Alterações:** `schedule/public_cache.py` (chave e geração por campus; `watch` de `User` invalida os campi do usuário); `config/asgi.py` + `TenantScopeMiddleware`; `notices/consumers.py`, `notices/realtime.py` (grupo por campus); `outbox/models.py` (`enqueue` com tenant), `outbox/worker.py`, `accounts/emails.py` (`tenant_url`); `imports/worker.py`; `audit/context.py`, `audit/middleware.py`, `audit/views.py`; `system_settings/models.py` e views (geral por campus, SMTP da plataforma); comandos de gestão (`--tenant`); context processor e templates com nome do campus.
- **Apps:** `schedule`, `notices`, `outbox`, `imports`, `audit`, `system_settings`, `accounts`, `ui`, `config`.
- **Dependências:** F3, F4.
- **Riscos:** worker processando item de campus desativado; e-mails antigos na fila sem tenant (preenchidos com Salinas na migração).
- **Critério de conclusão:** testes de workers, WebSocket e cache com dois campi verdes.
- **Horas:** 32. São muitos pontos pequenos espalhados por 9 apps.

## F6. Troca de instituição e páginas do apex

- **Situação:** **concluída em 16/12/2026.** A troca em si (view, confirmação e auditoria `TROCAR_CAMPUS`) e a página "sem acesso" vieram da F3.1 e da F4, e o `SESSION_COOKIE_DOMAIN`, da F2. Na F6:
  - o domínio base responde pelas rotas de `config/urls_apex.py`, sem campus: a página institucional, com os campi ativos (o calendário de cada um) e o login central; as rotas de entrada, saída e senha ficaram em `config/account_urls.py`, servidas nos campi e no domínio base;
  - quem entra pelo domínio base vê os campi com vínculo ativo, com o campus ativo destacado; com um campus só, vai direto para ele; sem nenhum, vê "Sem acesso a nenhum campus". Entrar pelo domínio base não muda o campus ativo;
  - o menu do usuário oferece "Trocar para <campus>" para cada outro campus com vínculo ativo, e some com um campus só; a página "sem acesso" oferece os mesmos campi;
  - diferença em relação ao fluxo da seção 4 da [troca](troca-de-instituicao.md#4-fluxo): a escolha leva à confirmação no endereço do campus de destino (`/campus/trocar/`), que confere o vínculo e faz o POST com o CSRF daquele host, em vez de um POST no campus de origem; o `next` continua aceito só do mesmo endereço;
  - a sessão no domínio base continua sem o `last_tenant_slug`: o campus ativo já fica na conta (F3.1).
- **Objetivo:** usuário com vários vínculos troca de campus; apex com página institucional e login central.
- **Alterações:** view `trocar-campus` (POST), seletor no cabeçalho (`ui/`), página "sem acesso", página do apex com lista de campi do usuário, `SESSION_COOKIE_DOMAIN`, auditoria `TROCA_CAMPUS`.
- **Apps:** `tenancy`, `ui`, `config`.
- **Dependências:** F4.
- **Riscos:** `next` aberto a redirecionamento externo.
- **Critério de conclusão:** testes 4.4 verdes.
- **Horas:** 16.

## F7. Administração do campus

- **Situação:** **concluída em 16/12/2026.** As telas de usuários já agiam sobre os vínculos desde a F4, e o nome do campus nos textos veio do context processor da F5. Na F7:
  - promover e rebaixar o administrador do campus pela tela de usuários (`/usuarios/<id>/administrador/conceder/` e `/retirar/`), com confirmação, só pelo administrador do campus e com a continuidade administrativa; o texto da desativação passou a falar do acesso ao campus;
  - `/admin/` reúne os atalhos dos grupos "Administração" e "Configurações" do menu liberados à conta, sem regra própria; sem nenhum, 403;
  - `/admin/campus/` (item "Campus" em Configurações, `CONFIGURACAO.EDITAR`, reservada ao administrador do campus) edita o nome, a sigla, o nome do remetente e o logotipo do campus do endereço, com auditoria no módulo novo `CAMPUS`; o endereço e a situação continuam com a plataforma;
  - o logotipo fica no banco (`Tenant.logo`), e não em armazenamento de arquivos: só PNG de até 512 KB e 2000 × 1000 pixels, validado pelo cabeçalho do arquivo, sem `Pillow`; é servido em `/campus/logotipo/<versão>.png` com cache de um ano, e a versão muda a cada troca. Assim a instalação não precisa de `MEDIA` nem de volume na Railway. SVG ficou de fora;
  - o nome do remetente do campus substitui o nome do remetente da plataforma nos e-mails do campus, com o mesmo endereço;
  - a cor de destaque não foi implementada: a identidade visual do IFNMG é a mesma em todos os campi;
  - as regras de texto reconhecem "Campus <Nome>" por expressão regular; "Salinas" continua na lista por ser o campus inicial;
  - pendente para a F8: a tela do servidor SMTP ainda aparece ao administrador do campus (`CONFIGURACAO.EDITAR`), embora a configuração seja da plataforma; ela passa ao painel da plataforma.
- **Objetivo:** administrador do campus gerencia vínculos e identidade.
- **Alterações:** telas de usuários adaptadas a vínculos; promover/rebaixar administrador; `/admin/` (índice); `/admin/campus/` (identidade visual); logotipo (storage + `Pillow`); textos de Salinas trocados pelo context processor; regras de texto (`ui/text_rules.py`).
- **Apps:** `accounts`, `tenancy`, `ui`, `system_settings`.
- **Dependências:** F4 (e F5 para o context processor).
- **Riscos:** upload de imagem (validação, SVG malicioso; preferir PNG); `ui/tests` que conferem textos fixos.
- **Critério de conclusão:** administrador de um campus gerencia vínculos sem alcançar outro campus.
- **Horas:** 28 (8 delas para armazenamento e upload do logotipo).

## F8. Administração global e provisionamento

- **Situação:** **concluída em 16/12/2026.** O host `admin.<domínio base>` passa a responder pelo URLConf `platform_admin.urls`, sem campus no contexto, e só ao superadmin ativo (`PLATAFORMA.ADMINISTRAR`, que `has_perm` só concede fora de campus e que nenhum perfil nem vínculo dá). Na F8:
  - telas de campi (lista, cadastro, dados, edição do nome, da sigla e do remetente, desativação e reativação), de administradores de cada campus (nomear por e-mail e retirar), de contas (busca em todos os campi, vínculos e desativação da conta inteira), de auditoria com filtro por campus ou só a plataforma, e a página inicial com contagens por campus;
  - `tenancy/provisioning.py` com `provision_tenant`, chamado pela tela e pelo comando `create_tenant`: campus, configuração geral, perfis Administrador e Docente (`accounts/initial_roles.py`, com as mesmas concessões que Salinas recebeu) e o administrador inicial, numa transação; conta nova recebe o e-mail de definição de senha com o link do campus, conta existente é associada. Repetir com o mesmo endereço e nome completa o que faltar; com outro nome, recusa;
  - a tela do servidor de e-mail saiu dos campi (rotas, menu e ajuda) e foi para o painel; o administrador do campus deixa de alcançá-la;
  - desativar a conta pelo painel encerra as sessões e as notificações em tempo real em todos os campi dela, com a continuidade administrativa de cada campus;
  - as escritas do painel pedem a senha de novo quando o último login ou a última confirmação tem mais de 15 minutos; a confirmação é própria (`accounts/reauthentication.py`), sem a tela de reautenticação do allauth;
  - a auditoria das ações do painel tem a origem nova "Painel da plataforma"; as ações num campus ficam com o campus do registro;
  - o layout das telas é o mesmo dos campi; sem campus, o menu é o da plataforma e somem a ajuda, as notificações e as informações pessoais.
- **Desvios:** o acesso de suporte (vínculo temporário do superadmin com um campus) e a edição do e-mail e do nome de uma conta compartilhada não foram feitos: o superadmin entra num campus por um vínculo comum, nomeando-se pelo painel. O endereço do campus não muda depois do cadastro. Retirar a administração segue a continuidade administrativa de sempre: basta ficar no campus alguém com toda a gestão de usuários, mesmo sem ser administrador do campus.
- **Objetivo:** painel em `admin.` e cadastro de campi.
- **Alterações:** app `platform_admin` (URLConf, telas de campi, administradores, contas, indicadores, auditoria, SMTP); `provision_tenant` e comando `create_tenant`; `accounts/initial_roles.py`; reautenticação; matriz de rotas da plataforma.
- **Apps:** `platform_admin` (novo), `tenancy`, `accounts`, `system_settings`, `audit`.
- **Dependências:** F4, F5.
- **Riscos:** confundir papéis; contas sendo editadas por dois caminhos (plataforma e campus).
- **Critério de conclusão:** criar um campus pela tela, receber o e-mail e entrar como administrador no novo subdomínio.
- **Horas:** 40. São cerca de 10 telas novas no padrão de `ui/`, com testes.

## F9. Endurecimento de segurança

- **Situação:** **concluída em 16/12/2026.**
  - FKs compostas `(tenant_id, <fk>)` em todas as 28 relações entre models de campus, com `UNIQUE (tenant_id, id)` nos 14 destinos, pela operação `TenantCompositeForeignKeys` (migration `tenancy.0004`), idempotente e reversível. Nem SQL cru grava referência a outro campus;
  - matriz de rotas: toda rota de campus com `<int:…>` recebe um registro de outro campus e responde 404 (ou 405 no método que ela não aceita); rota nova sem registro na matriz faz o teste falhar. A única exceção é o logotipo, público e conferido pela versão do campus do endereço;
  - varredura do código: SQL cru, `all_tenants` e chamadas de cache só nos módulos conferidos, e todo model fora de `TenantAwareModel` está na lista dos globais;
  - cenários S-08, S-17, S-26 e S-28, que ainda não tinham teste próprio, foram cobertos; o mapa de todos está em [segurança, 8](seguranca-e-isolamento.md#8-cobertura-dos-cenários-f9);
  - RLS medido e adiado ([ADR-04](decisoes-arquiteturais.md#adr-04-fks-compostas-no-banco-rls-adiada)).
- **Objetivo:** defesa em profundidade.
- **Alterações:** FKs compostas por `RunSQL` nas relações críticas ([filtro, 7.1](filtro-global-e-tenant-context.md#7-defesa-em-profundidade-no-postgresql-fase-de-endurecimento)); teste de todas as rotas com `pk`; testes de varredura; revisão dos cenários S-01 a S-30; avaliação (medição) de RLS.
- **Apps:** todos os de campus; `tenancy`.
- **Dependências:** F3 a F8.
- **Riscos:** FK composta exige `UNIQUE (tenant_id, id)` em cada tabela-alvo; migrations reversas precisam removê-las.
- **Critério de conclusão:** [segurança](seguranca-e-isolamento.md) sem cenário sem teste.
- **Horas:** 24.

## F10. Infraestrutura Railway e domínio

- **Situação:** **preparada em 16/12/2026; falta a execução com o domínio e a conta da Railway.**
  - o `check --deploy` recusa a combinação errada de domínio base, hosts, cookies, origens do CSRF e links dos e-mails (`tenancy.E005`–`E009`, `W002`);
  - testado que o campus vem do `Host` e que o `X-Forwarded-Host` só vale se ligado, e que os links saem em HTTPS atrás do proxy;
  - ensaio local de produção (`make homolog-up`): a imagem real atrás de um Caddy com HTTPS e certificado coringa em `*.ifagenda.test`, com sessão entre campi, troca de campus, CSRF por host, WebSocket, cópia e restauração conferidos;
  - passo a passo com serviços, variáveis, DNS, conferências e backup em [implantação na Railway](../operacao/railway.md).
  - Desvio: o `www.` responde 404, sem registro próprio no DNS.
- **Objetivo:** wildcard funcionando em homologação e produção.
- **Alterações:** DNS (apex, wildcard, `_acme-challenge`, TXT), domínios no serviço `web`, variáveis, teste do cabeçalho `Host` ([domínios, 3](dominios-e-infraestrutura.md#3-railway)), backup agendado.
- **Dependências:** F0. Pode começar cedo (propagação de até 72 h).
- **Riscos:** provedor sem CNAME flattening no apex; Cloudflare com proxy no `_acme-challenge`.
- **Critério de conclusão:** `https://qualquer.homolog…` responde com certificado válido.
- **Horas:** 10.

## F11. Homologação

- **Situação:** **feita em 17/12/2026 no ensaio local**, sem falha de isolamento; resultado em [estratégia de testes, 6.1](estrategia-de-testes.md#61-resultado-f11-17122026). Correção: o nome do campus no cabeçalho da página pública. Desvios: não há base real de Salinas, então a cópia cronometrada foi a da base de desenvolvimento (1 s para copiar e 1 s para restaurar), e o e-mail foi conferido até a montagem da mensagem, sem SMTP. Falta só a conferência visual no navegador.
- **Objetivo:** validar com dois campi e usuários reais de teste.
- **Alterações:** nenhuma de código; roteiro da [estratégia de testes, 6](estrategia-de-testes.md#6-homologação-manual); ensaio completo da migração numa cópia restaurada da base de Salinas, cronometrado.
- **Dependências:** F9, F10.
- **Critério de conclusão:** roteiro sem falhas; tempo da janela conhecido.
- **Horas:** 16.

## F12. Produção e migração de Salinas

- **Objetivo:** primeira implantação na Railway, já multi-tenant, com Salinas como primeiro campus.
- **Alterações:** como não há base com dados reais (F0), não há janela de migração: `migrate` cria Salinas e o administrador inicial é criado por `create_tenant`/`create_superadmin`. A [janela, 5.1](migracao-campus-salinas.md#51-recomendada-janela-curta) só vale se surgir um ambiente com dados reais antes.
- **Riscos:** configuração de domínio e DNS (domínio ainda a definir).
- **Critério de conclusão:** verificações da [migração, 8](migracao-campus-salinas.md#8-verificação-de-integridade) aprovadas e fumaça em `salinas.<domínio>`.
- **Horas:** 8.

## F13. Contração e documentação

- **Situação:** **concluída em 17/12/2026**, antes da F12, porque não há código de transição a esperar: a tabela `UserRole` já tinha saído na migration `accounts.0006`, junto com a criação do vínculo, e não sobrou outro resto da transição no código.
  - documentação do projeto atualizada para o multi-campus: arquitetura (caminho da requisição, apps `tenancy` e `platform_admin`, campus fora da requisição), estrutura do projeto, visão geral do sistema, permissões, regras de negócio, usuários, operação (o passo a passo antigo da Railway, com um campus só no domínio gerado, foi substituído pelo [da implantação](../operacao/railway.md)) e decisões do projeto (revisões das decisões 2, 3 e 13 e a decisão 17);
  - catálogo de testes com os apps `tenancy` e `platform_admin`, conferido contra o código nos dois sentidos;
  - DER regenerado; o arquivo de restrições passou a listar as 42 chaves compostas por campus, que ficam fora dos models;
  - links e âncoras de toda a documentação conferidos.
- **Objetivo:** remover o que ficou para trás e atualizar a documentação do projeto.
- **Alterações:** migration 7 (remove `UserRole`); atualizar `docs/arquitetura`, `docs/regras/permissoes.md`, `docs/operacao/*`, `docs/decisoes/README.md` (novas decisões), DER (`make er-diagram`).
- **Dependências:** F12 estável (duas semanas sem rollback).
- **Horas:** 12.

## Marcos

| Marco | Fases | Entrega |
|---|---|---|
| M1 – Isolamento interno | F0–F5 | Sistema funciona como hoje para Salinas, já com campus em todos os dados |
| M2 – Multi-campus | F6–F8 | Campi novos podem ser criados e usados |
| M3 – Produção | F9–F12 | Salinas migrado; plataforma aberta a novos campi |
| M4 – Limpeza | F13 | Dívida de transição removida |
