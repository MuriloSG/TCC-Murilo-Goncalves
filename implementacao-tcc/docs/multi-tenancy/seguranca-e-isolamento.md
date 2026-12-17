# Segurança e isolamento de dados

## 1. Modelo de ameaça

| Ator | Objetivo | Capacidades |
|---|---|---|
| Usuário de um campus | Ver ou alterar dados de outro campus | Sessão válida; manipula URL, corpo, cabeçalhos, cookies |
| Usuário sem vínculo ou com vínculo desativado | Acessar um campus | Conta válida na plataforma |
| Administrador de um campus | Agir em outro campus ou na plataforma | Permissões totais no seu campus |
| Visitante anônimo | Enumerar campi, dados não públicos | Requisições sem sessão; qualquer `Host` |
| Bug do próprio sistema | Vazamento por consulta sem filtro, cache, fila | — |

Princípio: **o campus vem do host, a autorização vem do vínculo, os dados vêm do manager filtrado e a escrita é conferida no model**. Nenhuma camada depende de a anterior estar correta.

## 2. Cenários

| # | Cenário | Controle | Teste |
|---|---|---|---|
| 1 | Usuário de Salinas acessa `montesclaros.…` | `MembershipMiddleware`: sem vínculo → "sem acesso" (403) | S-01 |
| 2 | Usuário sem vínculo acessa um campus | Idem; rotas públicas continuam | S-02 |
| 3 | Vínculo desativado | Vínculo lido a cada requisição; WebSocket do campus fechado | S-03 |
| 4 | Troca de ID na URL (`/espacos/57/editar/` com 57 de outro campus) | `get_object_or_404` pelo manager filtrado → 404 (não 403, para não confirmar existência) | S-04 |
| 5 | `tenant_id` no corpo do POST | Campo `editable=False`, ausente dos forms; `save()` usa o contexto e recusa divergência | S-05 |
| 6 | Reserva com espaço de outro campus (`space=<id alheio>` no POST) | `ModelChoiceField` com queryset filtrado → "escolha inválida"; e `save()` recusa FK cruzada (`CrossTenantReference`) | S-06 |
| 7 | Ver reservas de outro campus | Listas, detalhes, ICS, painel e relatórios usam manager filtrado | S-07 |
| 8 | Arquivos de outro campus | Hoje não há arquivos. Logotipo: caminho `tenants/<id>/` gerado pelo servidor; servido por URL pública (logotipo é público). Arquivos privados futuros: só por view que confere o tenant, nunca por URL direta do storage | S-08 |
| 9 | Acesso por API | Não há API. Uma API futura passa pelos mesmos middlewares e managers; token de API ligado a um vínculo, não ao usuário | — |
| 10 | Relacionamentos do ORM (`booking.space`, `select_related`) | Integridade de escrita + FKs compostas no banco ([filtro, 7.1](filtro-global-e-tenant-context.md#7-defesa-em-profundidade-no-postgresql-fase-de-endurecimento)) | S-10 |
| 11 | Administrador local tenta outro campus | Mesmo que cenário 1: `is_tenant_admin` é do vínculo | S-11 |
| 12 | Administrador em um campus, comum em outro | `has_perm` usa o vínculo do host; cache de permissões por tenant | S-12 |
| 13 | Campus desativado | 404 no host para todos | S-13 |
| 14 | Domínio inexistente (`xyz.ifagenda.com.br`) | 404 idêntico ao do campus desativado | S-14 |
| 15 | `Host` forjado fora do domínio | `ALLOWED_HOSTS` → 400 (`DisallowedHost`) antes do middleware de tenant | S-15 |
| 16 | Troca indevida de campus (POST com slug sem vínculo) | Validação do vínculo no POST e de novo no destino | S-16 |
| 17 | Manipulação de sessão (colocar `tenant_id` na sessão) | A sessão não é lida para decidir o campus; sessão assinada e no servidor | S-17 |
| 18 | Consulta fora de contexto (comando, worker, código novo) | `TenantContextMissing`; nunca "todos os registros" | S-18 |
| 19 | Operação global da plataforma | Só no host `admin.`, `is_superadmin`, `platform_scope(reason)` auditado | S-19 |
| 20 | Administrador de campus no painel global | 404 no host do campus; 403 em `admin.` | S-20 |
| 21 | Cache público servindo outro campus | Chave e geração com `tenant_id` | S-21 |
| 22 | Notificação em tempo real no campus errado | Grupo `notificacoes-{tenant}-{user}`; conexão recusada sem vínculo | S-22 |
| 23 | E-mail com link do campus errado | `OutboxEntry.tenant` e `tenant_url()` | S-23 |
| 24 | Importação executada no campus errado | Worker abre `tenant_context(import.tenant)` | S-24 |
| 25 | Concorrência entre requisições de campi diferentes | `ContextVar` por tarefa; teste com duas requisições simultâneas | S-25 |
| 26 | CSRF entre subdomínios | Cookie CSRF host-only; `CSRF_TRUSTED_ORIGINS` só do domínio | S-26 |
| 27 | Enumeração de campi | Resposta 404 igual para inexistente e desativado; lista pública de campi só no apex, se desejado | S-14 |
| 28 | Escalada pelo perfil: administrador cria perfil com permissão de plataforma | `PLATAFORMA.*` fora do catálogo concedível; `has_perm` só aceita essas permissões sem tenant e com `is_superadmin` | S-28 |
| 29 | Administrador do campus altera e-mail de conta compartilhada para tomar a conta | Regra 6.2 de [usuários](usuarios-e-autorizacao.md#62-dados-globais-da-conta) | S-29 |
| 30 | Calendário público de um campus lista dados de outro | Manager filtrado; teste com nomes de espaço iguais nos dois campi | S-30 |

## 3. Limitações conhecidas do ORM

Repetidas aqui por serem riscos de segurança (detalhes em [filtro global, seção 6](filtro-global-e-tenant-context.md#6-o-que-escapa-do-filtro)):

1. `_base_manager` não filtra: FK direta, `select_related` e cascatas confiam na integridade de escrita.
2. `JOIN`s em `filter`/`annotate` não filtram as tabelas unidas.
3. `raw()`, `cursor()`, `RawSQL`, `extra()` ignoram o filtro.
4. `Model.all_tenants` ignora o filtro por definição.
5. Models globais (`User`) não têm filtro; listar pessoas sempre a partir de `Membership`.

Controles complementares: FKs compostas no banco; teste de varredura de código (seção 5); check `tenancy.E001`; revisão de código com lista de verificação (seção 6).

## 4. Auditoria

- Todo `AuditLog` grava `tenant` (nulo para eventos da plataforma).
- Eventos novos: `TROCA_CAMPUS`, `VINCULO_CRIADO/ALTERADO/DESATIVADO`, `ADMIN_CAMPUS_CONCEDIDO/RETIRADO`, `CAMPUS_CRIADO/ALTERADO/DESATIVADO`, `ACESSO_PLATAFORMA` (cada abertura de `platform_scope` em requisição, com o motivo), `ACESSO_NEGADO_CAMPUS` (tentativa de acesso sem vínculo, com limitação de volume).
- A configuração "auditoria ligada" (`GeneralSettings.audit_enabled`) é do campus, mas os eventos de segurança acima são gravados sempre.

## 5. Testes de varredura do código

Testes estáticos, no estilo de `ui/tests/files.py`, que falham quando:

- aparecem `.raw(`, `RawSQL`, `.extra(` ou `connection.cursor` fora de uma lista permitida (`imports/worker.py`, `accounts/utils.py`, comandos destrutivos, `tenancy/`);
- aparece `all_tenants` fora de `platform_admin/`, `tenancy/`, `outbox/worker.py`, `imports/worker.py` e comandos de gestão;
- um model de app de campus não herda `TenantAwareModel` e não está na lista de exceções (`AuditLog`, `OutboxEntry`, `SystemSetting`, globais);
- uma chave de cache é montada sem `tenant_cache_key`.

## 6. Lista de verificação de revisão

- O código novo consulta model de campus? Está sob contexto (requisição, `tenant_context`)?
- Usa `all_tenants`? Está em `platform_scope` com motivo? É mesmo necessário?
- Lista usuários? Parte de `Membership`?
- Cria chave de cache, grupo de canal, item de fila ou URL? Inclui o campus?
- Aceita identificador de outro objeto vindo do usuário? Usa queryset filtrado no form?
- Cria `StreamingHttpResponse`, thread ou tarefa assíncrona? Propaga o contexto explicitamente?

## 7. Riscos residuais

| Risco | Probabilidade | Impacto | Mitigação |
|---|---|---|---|
| Código futuro usa `raw()` sem filtro | baixa (projeto não usa SQL cru) | alto | Teste de varredura; RLS se a medição justificar |
| FK cruzada gravada por caminho não previsto (`QuerySet.update(space_id=…)`) | baixa | alto | Override de `update()` recusa FK alheia; FKs compostas no banco |
| Cookie de sessão compartilhado exposto por serviço publicado em subdomínio | baixa | alto | Regra de operação: nada além da aplicação sob o domínio |
| Administrador do campus com poder demais (equivale ao superadmin atual) | média | médio (restrito ao campus) | Auditoria; continuidade administrativa; plataforma pode retirar |
| Vazamento por mensagem de erro (ex.: "slug já existe") | baixa | baixo | Erros genéricos em rotas públicas |

## 8. Cobertura dos cenários (F9)

| Cenários | Testes |
|---|---|
| S-01, S-02, S-03, S-11, S-16 | `tenancy/tests/test_active_tenant.py`, `tenancy/tests/test_apex.py`, `accounts/tests/test_campus_memberships.py` |
| S-04, S-06, S-07 | `tenancy/tests/test_hardening.py` (matriz de todas as rotas com identificador) |
| S-05, S-10, S-18, S-25 | `tenancy/tests/test_isolation.py`; S-10 também no banco, em `test_hardening.py` |
| S-08, S-17, S-26, S-28 | `tenancy/tests/test_hardening.py` |
| S-12 | `accounts/tests/test_campus_memberships.py` |
| S-13, S-14, S-15, S-27 | `tenancy/tests/test_middleware.py` |
| S-19, S-20 | `platform_admin/tests/test_platform.py` |
| S-21, S-22, S-23, S-24 | `tenancy/tests/test_cross_cutting.py`, `tenancy/tests/test_campus_data.py` |
| S-29 | `accounts/tests/test_campus_memberships.py` |
| S-30 | `tenancy/tests/test_isolation.py` (nomes iguais nos dois campi) e `tenancy/tests/test_cross_cutting.py` (cache público por campus) |

Os testes de varredura da seção 5 estão em `tenancy/tests/test_hardening.py`. O cenário 9 (API) não tem teste porque não há API.
