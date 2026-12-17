# Testes do app `tenancy`

Campus, filtro por campus, middlewares, troca de campus, domínio base, administração do campus e defesas contra o acesso a outro campus. Comportamento descrito no [conjunto do multi-campus](../../multi-tenancy/README.md), em especial na [estratégia de testes](../../multi-tenancy/estrategia-de-testes.md) e em [segurança e isolamento](../../multi-tenancy/seguranca-e-isolamento.md). Regras para escrever testes em [testes](../testes.md#regras-para-escrever-testes).

## Auxiliares

- `models.py`: `Building` e `Room`, models de campus só dos testes (`managed = False`, tabelas criadas e desfeitas na transação da classe), para exercitar o filtro e as gravações sem depender dos apps do projeto.
- O runner (`config/test_runner.py`) roda a suíte dentro do contexto de Salinas; os hosts dos testes são `<slug>.testserver`, e o do painel, `admin.testserver`.

## Módulos

### `test_isolation.py`

| Classe | O que garante |
|---|---|
| `ReadIsolationTests` | Lê só o campus corrente; um queryset montado fora da função segue o campus de quando é avaliado; sem campus, a consulta é recusada em vez de listar tudo; `all_tenants` só dentro de `platform_scope` |
| `ContextTests` | Os blocos de campus se aninham e devolvem o valor anterior |
| `SaveTests` | `save()` pega o campus do contexto e recusa gravar em outro campus ou com referência a outro campus |
| `BulkWriteTests` | `bulk_create` aplica as regras do `save()`; `update()` e `bulk_update` recusam trocar o campus e apontar para linhas de outro campus |

### `test_middleware.py`

| Classe | O que garante |
|---|---|
| `TenantMiddlewareTests` | O campus vem do subdomínio; host sem campus ativo responde 404, igual para inexistente e desativado; atrás do proxy, o `X-Forwarded-Host` só vale se ligado e os links saem em HTTPS; o campus padrão só vale com `DEBUG`; o cache do host esquece o campus alterado |
| `DeploymentSettingsTests` | O `check --deploy` recusa domínio de desenvolvimento, hosts sem os subdomínios, cookie de sessão vazio ou fora do domínio, cookie CSRF com domínio, origens sem os campi e links sem HTTPS ou fora do domínio, e avisa o campus padrão e o cabeçalho do proxy vazio |

### `test_tenant.py`

| Classe | O que garante |
|---|---|
| `TenantSlugTests` | O endereço do campus é um rótulo de subdomínio válido e fora dos reservados |
| `ManagerCheckTests` | Os models do projeto passam na checagem dos managers, e um manager que não filtra pelo campus é recusado |

### `test_active_tenant.py`

`ActiveTenantTests`: a primeira requisição adota o campus do endereço; outro campus pede a troca antes de qualquer ação; a confirmação muda o campus da conta em todas as abas; o login escolhe o campus do endereço; campus sem vínculo ativo responde "sem acesso".

### `test_apex.py`

| Classe | O que garante |
|---|---|
| `ApexTests` | O visitante vê os campi ativos e o login central; depois do login, a página leva aos campi da conta |
| `CampusChoiceTests` | O menu oferece só os outros campi da conta; a troca pelo menu e a página sem acesso |

### `test_campus_admin.py`

| Classe | O que garante |
|---|---|
| `TenantIdentityTests` | O administrador muda só o campus do endereço; o logotipo é validado, servido e trocado; o nome do remetente do campus assina os e-mails dele |
| `CampusAdminAccessTests` | Só o administrador do campus chega às configurações do campus; ele promove e retira administradores dentro do campus |

### `test_campus_data.py`

`CampusDataTests`: nomes se repetem entre campi, mas não dentro de um; os docentes de uma aula vêm do campus dela; as configurações gerais são por campus e o SMTP é da plataforma; a auditoria é lida por campus; os workers executam cada item no campus dele.

### `test_cross_cutting.py`

| Classe | O que garante |
|---|---|
| `PublicCacheTests` | As entradas e a invalidação do cache público são de cada campus |
| `QueueAndEmailTests` | As filas de um campus desativado esperam a reativação; o link e o texto do e-mail são do campus da entrada; as telas nomeiam o campus do host |
| `RealtimeTests` | A conexão das notificações segue o campus ativo (`async`) |

### `test_hardening.py`

`HardeningTests`, da fase F9:

- toda rota de campus com identificador recebe um registro de Januária e responde 404 (ou 405 no método que não aceita), sem alterar nada; rota nova sem registro na tabela do teste o faz falhar;
- o banco tem todas as chaves compostas por campus e recusa, até em SQL cru, uma referência a outro campus;
- a varredura do código mantém SQL cru, `all_tenants` e chamadas de cache só nos módulos conferidos, e todo model fora da base de campus na lista dos globais;
- os cenários S-08, S-17, S-26 e S-28 de [segurança e isolamento](../../multi-tenancy/seguranca-e-isolamento.md#8-cobertura-dos-cenários-f9).
