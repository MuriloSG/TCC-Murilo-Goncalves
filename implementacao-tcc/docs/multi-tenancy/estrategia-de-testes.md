# Estratégia de testes

## 1. Restrições do projeto

- A suíte tem **700 métodos `test_`**. Na F0 o teto passou de 700 para **800**. Os cenários abaixo continuam agrupados em poucos métodos com `self.case(...)`/`subTest` (`config/testing.py`, `IsolatedCasesMixin`), e testes atuais que ficarem redundantes com a matriz de isolamento são fundidos. Meta: ≈ 60 métodos novos, deixando folga abaixo de 800.
- Sem factories; helpers manuais (`accounts/tests/roles.py`, `bookings/tests/base.py`). Os novos helpers seguem o mesmo estilo.
- Testes rodam no PostgreSQL (necessário para `ExclusionConstraint`), com `config/test_runner.py`.

## 2. Adaptação da suíte existente

Toda a suíte grava e lê models de campus. Depois do filtro, sem contexto, ela falharia com `TenantContextMissing`. Adaptação em um ponto:

- `tenancy/testing.py` com `TenantTestMixin`: em `setUpClass` cria (ou obtém) o campus padrão de teste e abre `tenant_context` que dura a classe; `self.client` recebe `HTTP_HOST='salinas.testserver'`; `ALLOWED_HOSTS` de teste inclui `.testserver`.
- As classes base de teste do projeto (`TestCase` usados hoje, `IsolatedCasesMixin`) passam a incluir o mixin.
- Helpers que criam usuário (`user_with`, `role_with`) passam a criar também o vínculo com o campus padrão.
- Os 700 testes existentes funcionam como **regressão** do comportamento de um campus.

## 3. Ferramentas de teste novas

| Helper | Função |
|---|---|
| `two_tenants()` | Cria Salinas e Montes Claros com dados equivalentes e **nomes iguais** (espaço "Lab 1", docente "Ana", semestre `2027/1`) para detectar vazamento por nome |
| `member(user, tenant, role=None, admin=False, active=True)` | Cria vínculo |
| `on(tenant)` | Atalho para `tenant_context` |
| `client_for(tenant, user)` | Cliente com `HTTP_HOST` do campus e sessão do usuário |
| `assertNoCrossTenant()` | Roda o SQL de verificação de FKs cruzadas ([migração, 8](migracao-campus-salinas.md#8-verificação-de-integridade)) |

## 4. Matriz de cenários

Coluna **Tipo**: U = unitário (model/manager), I = integração (cliente HTTP), S = segurança (negativo), R = regressão.

### 4.1 Tenant

| Cenário | Tipo | Esperado |
|---|---|---|
| Cadastro válido | U | Campus criado com configuração, perfis, administrador e vínculo |
| Edição de nome, sigla, cor | I | Alterado e auditado |
| Ativação/desativação | I | Host responde 404 quando inativo, volta quando ativo |
| Slug duplicado (inclusive caixa diferente) | U | Erro de validação; no banco, `IntegrityError` |
| Slug reservado (`admin`, `www`) e fora do formato | U | Erro de validação |
| Domínio inválido/inexistente | I | 404; host fora do domínio → 400 |
| Provisionamento idempotente | U | Segunda chamada não duplica nada |
| Falha no meio do provisionamento | U | Nada persiste (atomicidade) |

### 4.2 Filtro global

| Cenário | Tipo | Esperado |
|---|---|---|
| `all`, `filter`, `exclude`, `get`, `count`, `exists`, `first`, `values_list` em Salinas | U | Só linhas de Salinas (uma `self.case` por operação) |
| `get(pk=<id de Montes Claros>)` em Salinas | S | `DoesNotExist` |
| Gerenciador reverso (`space.bookings`, `importation.rows`) e M2M (`allocation.teachers`) | U | Só do campus |
| `prefetch_related`, `Prefetch(queryset=…)` | U | Só do campus |
| `filter(space__name='Lab 1')` com nomes iguais nos dois campi | S | Só Salinas |
| Queryset criado no carregamento do módulo (form) avaliado em campi diferentes | U | Cada avaliação usa o campus corrente |
| Subquery feita com manager | U | Filtrada |
| `aggregate`/`annotate(Count)` | U | Contagens só do campus |
| `bulk_create` sem tenant / com tenant alheio / com FK alheia | U/S | Preenche / recusa / recusa |
| `update()` em massa | U | Afeta só o campus; recusa `tenant` e FK alheia |
| `bulk_update` com objeto de outro campus | S | Recusa |
| `delete()` em massa | U | Só o campus |
| Sem contexto: leitura, escrita, `count`, `exists` | S | `TenantContextMissing` (nunca lista completa) |
| `all_tenants` fora de `platform_scope` | S | Exceção |
| Contextos aninhados e restauração após exceção | U | Contexto anterior restaurado |
| Execução assíncrona: duas tarefas `asyncio` com campi diferentes chamando o ORM por `sync_to_async` | U | Cada uma vê o seu campus |
| Check `tenancy.E001` com manager errado | U | Check falha |

### 4.3 Usuários multi-tenant

| Cenário | Tipo | Esperado |
|---|---|---|
| Usuário com um, dois e três campi | I | Acessa só os vinculados |
| Vínculo duplicado | U | `IntegrityError`/validação |
| Vínculo desativado | S | "Sem acesso" na próxima requisição |
| Permissões diferentes por campus | I | Pode em Salinas, não pode em Montes Claros |
| Administrador em um campus, comum em outro | I/S | Telas de gestão só no primeiro |
| Continuidade administrativa por campus | U | Recusa deixar o campus sem administrador; não olha outros campi |
| Associar conta existente; e-mail já vinculado; vínculo inativo reativado | I | Conforme [usuários, 6.3](usuarios-e-autorizacao.md#63-e-mails-duplicados-e-contas-existentes) |
| Editar conta compartilhada pelo administrador do campus | S | Recusado |
| Cache de permissões ao trocar de campus no mesmo objeto `User` | U | Não reaproveita |

### 4.4 Troca de instituição

| Cenário | Tipo | Esperado |
|---|---|---|
| Troca bem-sucedida | I | 303 para o host do destino; auditoria |
| Destino sem vínculo / vínculo inativo / campus inativo | S | 403 |
| Seletor com um vínculo | I | Oculto; redireciona direto |
| Contexto após a troca | I | Consultas do destino |
| `next` para host externo | S | Ignorado |
| Formulário de Salinas enviado depois de abrir Montes Claros em outra aba | I | Grava em Salinas |

### 4.5 Administração

| Cenário | Tipo | Esperado |
|---|---|---|
| Administrador da plataforma no painel | I | Acessa |
| Administrador da plataforma num campus sem vínculo | S | Sem acesso implícito |
| Administrador do campus no painel global | S | 404 no host do campus, 403 em `admin.` |
| Usuário comum no painel global | S | 403 |
| Administrador do campus tentando vínculo de outro campus (ID na URL) | S | 404 |
| Matriz de rotas da plataforma | R | Toda rota classificada (como `test_route_protection.py`) |

### 4.6 Segurança (transversais)

Um teste parametrizado percorre **todas as rotas com `<int:pk>`** do URLConf de campus, cria o objeto em Montes Claros e faz GET/POST como administrador de Salinas: o resultado deve ser 404 em todas. É o teste que mais protege contra regressão, porque cobre rotas futuras automaticamente.

Além dele: cenários S-01 a S-30 de [segurança](seguranca-e-isolamento.md#2-cenários), agrupados por tema; workers (outbox e importação com itens de dois campi no mesmo lote); WebSocket (conexão recusada sem vínculo, grupo por campus, com `channels.testing.WebsocketCommunicator`); cache público com dois campi; revogação de vínculo com sessão aberta; concorrência (duas requisições simultâneas em campi diferentes via `asyncio.gather` sobre a aplicação ASGI).

### 4.7 Migração

| Cenário | Tipo | Esperado |
|---|---|---|
| Migrations sobre uma base com dados do estado atual | R | Contagens iguais, nenhum `tenant_id` nulo, vínculos corretos |
| Reverso das migrations 1–6 | R | Volta ao estado anterior sem perda |

Feito com `django.db.migrations.executor.MigrationExecutor` num teste marcado como lento, ou como roteiro manual na homologação, para não pesar na suíte.

## 5. Critério de aceite

- Suíte completa verde, ≤ 800 métodos.
- Matriz de rotas com `pk` sem nenhuma exceção não justificada.
- Testes de varredura de código verdes.
- Roteiro de homologação com dois campi reais executado (seção 6).

## 6. Homologação manual

Num ambiente com domínio de teste (ex.: `*.homolog.ifagenda.com.br` ou `*.localhost`):

1. Criar Salinas (migrado) e "Campus Teste".
2. Usuário A só em Salinas; B em ambos, administrador só no Teste; C administrador da plataforma.
3. Para cada usuário, percorrer menu, listas, detalhe por URL copiada do outro campus, calendário público, ICS, notificações em tempo real, importação, e-mails.
4. Conferir auditoria dos dois campi e da plataforma.

### 6.1 Resultado (F11, 17/12/2026)

Feito no ensaio local de produção ([implantação na Railway](../operacao/railway.md#ensaio-local-de-produção)), com HTTPS e coringa em `*.ifagenda.test`, sobre uma cópia da base de desenvolvimento (Salinas com 3.000 aulas, 85 salas e 131 contas). Januária foi cadastrada pelo provisionamento. A é um docente só de Salinas; B, docente em Salinas e administradora de Januária; C, administrador da plataforma. As requisições foram feitas por linha de comando, com as sessões dos três.

| Item | Resultado |
|---|---|
| Cópia e restauração da base (`pg_dump`/`pg_restore`) | 1 s cada, 380 KB; migrations em dia depois |
| Páginas públicas e ICS | Cada campus no seu endereço; o ICS de uma sala de Salinas não existe em Januária; slug inexistente dá 404 |
| A | Usa Salinas; não tem administração; em Januária recebe 403 e não consegue trocar; notificações só em Salinas |
| B | Administra Januária (usuários, perfis, envio do ensalamento); em Salinas é docente, sem administração; curso de Salinas pela URL em Januária dá 404; troca nos dois sentidos, e o campus que deixou de ser o ativo pede a troca |
| C | Painel da plataforma, campi, contas e auditoria; A e B recebem 403 no painel; em Salinas administra, mas perfil de Januária pela URL dá 404 e, sem vínculo, não entra em Januária |
| Importação | B importou o ensalamento em Januária (prévia e confirmação pelo `import_worker`): 1.498 aulas e 85 salas em Januária, Salinas intacto |
| E-mail | A redefinição de senha pedida em Januária entrou na fila do campus e monta o link em `https://januaria.…`. O envio em si ficou retido, como esperado, por não haver servidor SMTP no ensaio |
| Auditoria | Troca de campus, importação, pedido de senha e acessos registrados no campus em que ocorreram; eventos da plataforma sem campus |

Foram 42 conferências automáticas mais as de importação, e-mail e auditoria, sem falha de isolamento. Uma correção saiu da rodada: a página pública não dizia de qual campus era, e as de Salinas e Januária ficavam iguais; o cabeçalho passou a mostrar o nome do campus.

Ficam para a conferência visual no navegador, com senha definida pelo próprio usuário: o menu e o texto de cada perfil, a troca pelo menu do usuário, os modais da plataforma e o sino de notificações recebendo um aviso em tempo real.
