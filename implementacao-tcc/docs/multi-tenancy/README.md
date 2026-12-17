# IFAgenda multi-tenant: arquitetura e plano

Especificação para transformar o IFAgenda, hoje feito para o IFNMG – Campus Salinas, numa plataforma que atende vários campi com **uma aplicação Django, um banco PostgreSQL e isolamento lógico por campus**. Os documentos nasceram como investigação e planejamento, feitos em 16/12/2026 sobre a branch `create-tenants` (commit `c469aa1`); nos trechos desse levantamento, "encontrado no código" vem com `arquivo:linha`, e o restante era proposta.

**Situação em 17/12/2026:** implementado e homologado no ensaio local (fases F1 a F11), com a documentação do projeto atualizada (F13). Falta a implantação na Railway (F10 e F12), que depende do domínio. A situação de cada fase e os desvios do plano estão no [plano de implementação](plano-de-implementacao.md); o comportamento atual também está descrito na [documentação do projeto](../README.md).

## Resumo da arquitetura

- **Campus = tenant**, model `Tenant` (app novo `tenancy`), identificado pelo subdomínio: `salinas.ifagenda.com.br`. O host é a única fonte do campus da requisição.
- **`TenantAwareModel`**: base abstrata com FK `tenant`, herdada por 21 models de campus existentes (mais o novo through `AllocationTeacher`). `User`, `Permission` e `Tenant` são globais; `AuditLog`, `OutboxEntry` e `SystemSetting` têm regra especial.
- **Filtro global**: `TenantManager` como manager padrão aplica `tenant_id = <campus corrente>` por uma expressão resolvida ao gerar o SQL. Sem campus definido, a consulta **falha** (`TenantContextMissing`), nunca devolve tudo. O acesso entre campi é explícito (`Model.all_tenants` dentro de `platform_scope(reason)`) e auditado.
- **Contexto** em `ContextVar`, aberto pelo `TenantMiddleware` (HTTP), por um middleware ASGI (WebSocket) e por `tenant_context()` nos workers e comandos.
- **Escrita conferida** no `save()` e no `bulk_create()`: o campus é preenchido pelo contexto, e FKs para outro campus são recusadas. Depois, FKs compostas no PostgreSQL reforçam isso no banco.
- **Uma conta, vários campi**: `Membership` (o `UsuarioTenant` do pedido) guarda perfil, `is_tenant_admin` e situação **por campus**. O perfil sai do usuário e vai para o vínculo.
- **Três papéis distintos**: administrador da plataforma (`admin.ifagenda.com.br`), administrador do campus (pelo vínculo) e usuário (pelo perfil do vínculo).
- **Troca de campus** por redirecionamento entre subdomínios, com sessão compartilhada no domínio-pai e CSRF por host.
- **Provisionamento** atômico e idempotente pelo painel global; sem ação de infraestrutura por campus, graças ao wildcard DNS/TLS na Railway.
- **Migração de Salinas** só por acréscimo de colunas, numa janela curta com backup externo e verificação por SQL.
- **Nenhum signal novo** (ADR-07).

Esforço estimado: **≈ 380 horas** (316 + 20% de contingência), em 14 fases ([plano](plano-de-implementacao.md)).

## Documentos

| # | Documento | Conteúdo |
|---|---|---|
| 01 | README.md | Este índice e o resumo |
| 02 | [diagnostico-atual.md](diagnostico-atual.md) | Estado real do código: tecnologias, 27 models, consultas, autorização, infraestrutura, testes |
| 03 | [arquitetura-proposta.md](arquitetura-proposta.md) | Componentes, fluxo HTTP/WebSocket/workers, camadas de isolamento |
| 04 | [tenant-e-heranca-de-models.md](tenant-e-heranca-de-models.md) | `Tenant`, `TenantAwareModel`, classificação de cada model, impacto em managers, restrições e índices |
| 05 | [filtro-global-e-tenant-context.md](filtro-global-e-tenant-context.md) | Contexto, filtro com avaliação tardia, cobertura por operação do ORM, o que escapa, RLS e FKs compostas |
| 06 | [usuarios-e-autorizacao.md](usuarios-e-autorizacao.md) | `Membership`, papéis, `has_perm` por vínculo, administração de vínculos, e-mails duplicados |
| 07 | [troca-de-instituicao.md](troca-de-instituicao.md) | Abordagens A × B, sessão entre subdomínios, fluxo de troca, casos de borda |
| 08 | [administracao-global.md](administracao-global.md) | Painel da plataforma em `admin.` |
| 09 | [administracao-do-tenant.md](administracao-do-tenant.md) | Reaproveitamento das telas de gestão no campus |
| 10 | [dominios-e-infraestrutura.md](dominios-e-infraestrutura.md) | DNS, wildcard, TLS e proxy na Railway, settings do Django, desenvolvimento local |
| 11 | [provisionamento-de-tenants.md](provisionamento-de-tenants.md) | Cadastro atômico e idempotente de campus |
| 12 | [migracao-campus-salinas.md](migracao-campus-salinas.md) | Migrations, vínculos, backup, verificação e rollback |
| 13 | [seguranca-e-isolamento.md](seguranca-e-isolamento.md) | Modelo de ameaça, 30 cenários com controle e teste, riscos residuais |
| 14 | [estrategia-de-testes.md](estrategia-de-testes.md) | Adaptação da suíte, matriz de cenários, teto de 800 testes |
| 15 | [plano-de-implementacao.md](plano-de-implementacao.md) | Fases, dependências, riscos, critérios e horas |
| 16 | [decisoes-arquiteturais.md](decisoes-arquiteturais.md) | ADR-01 a ADR-14 e a revisão crítica final |

Ordem de leitura sugerida: 02 → 03 → 16 → 04 → 05 → 06 → demais.

## Fatos que mudaram a proposta inicial

| Pedido | Encontrado | Efeito |
|---|---|---|
| MySQL | PostgreSQL 17, com `ExclusionConstraint` contra sobreposição de agendamentos | Mantido PostgreSQL (ADR-02) |
| Hospedagem na Railway | Projeto ainda não implantado; Railway estudada em `docs/operacao/requisitos-de-deploy.md` | Plano de infraestrutura do zero, com wildcard |
| Superadmin com acesso total | `is_superadmin` libera tudo hoje | Vira administrador da plataforma sem acesso implícito aos campi (ADR-08) |
| Perfil por usuário | `UserRole` com um perfil por usuário | Perfil no vínculo, por campus (ADR-06) |
| `Tenant.domain` | — | Domínio derivado do slug (ADR-09) |
| Filtro por Manager | Há querysets criados no carregamento de módulos de forms | Expressão resolvida ao gerar o SQL (ADR-03) |
| Django Admin | Não instalado, por decisão do projeto | Telas próprias (ADR-12) |

## Decisões da F0

Fechadas em 16/12/2026 com o responsável pelo projeto.

| # | Tema | Decisão | Onde |
|---|---|---|---|
| 1 | Base de Salinas em uso | **Não há** base com dados reais; só desenvolvimento. As migrations continuam aditivas; janela, backup externo e rollback ficam opcionais | [Migração, 0](migracao-campus-salinas.md#0-situação-da-base) |
| 2 | Perfis | **Por campus**, copiados dos perfis padrão no provisionamento | ADR-06 |
| 3 | SMTP | **Único da plataforma**; o campus define só o nome do remetente | ADR-11 |
| 4 | Conta existente ao cadastrar | **Associar direto**, mostrando o nome para conferência e avisando o usuário por e-mail | ADR-08 |
| 5 | `username` | **Único na plataforma** | [Usuários, 6.3](usuarios-e-autorizacao.md#63-e-mails-duplicados-e-contas-existentes) |
| 6 | Domínio | **Ainda não registrado**; será decidido no fim. O formato é `<slug>.<domínio>`, e o domínio entra só pela variável `DJANGO_TENANT_BASE_DOMAIN`. Nos documentos, `ifagenda.com.br` é um exemplo | ADR-09, [domínios](dominios-e-infraestrutura.md) |
| 7 | Hospedagem e plano | **Railway, plano Pro**, sem nginx | ADR-14 |
| 8 | Teto de testes | **800** métodos `test_` (era 700), continuando a agrupar variações com `self.case`/`subTest` | [Testes, 1](estrategia-de-testes.md#1-restrições-do-projeto) |

Continua pendente, para a F10/F11:

- registrar o domínio e configurar o DNS (apex com CNAME flattening ou Cloudflare, wildcard e `_acme-challenge`);
- confirmar em homologação se o cabeçalho `Host` chega com o nome público ou se é preciso `USE_X_FORWARDED_HOST`.

## Principais riscos

| Risco | Onde está tratado |
|---|---|
| Consulta que escapa do filtro (FK direta, `JOIN`, SQL cru) | [Filtro, 6–7](filtro-global-e-tenant-context.md#6-o-que-escapa-do-filtro) |
| Regra de continuidade administrativa por campus | [Usuários, 5](usuarios-e-autorizacao.md#5-regras-que-passam-a-considerar-o-vínculo) |
| Cache, tempo real e workers fora do ORM | [Filtro, 8](filtro-global-e-tenant-context.md#8-cache-e-tempo-real), [arquitetura, 5](arquitetura-proposta.md#5-processos-em-segundo-plano) |
| Cookie de sessão compartilhado | [Troca, 3](troca-de-instituicao.md#3-sessão-entre-subdomínios) |
| Migração sem perda | [Migração](migracao-campus-salinas.md) |
| Volume de alterações em `accounts` (165 testes) | [Plano, F4](plano-de-implementacao.md#f4-membership-e-autorização-por-vínculo) |
