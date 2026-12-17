# Migração do Campus Salinas

Objetivo: transformar a base atual (só Salinas, sem coluna de campus) na base multi-tenant, com Salinas como primeiro campus, **sem perder dados, sem trocar IDs e sem quebrar relacionamentos**.

## 0. Situação da base

**Decidido na F0 (16/12/2026): não há base de Salinas com dados reais**, só bases de desenvolvimento, como registra `docs/operacao/deploy.md`.

Consequências:

- as migrations foram **aditivas** (seções 1 a 4) enquanto as bases de desenvolvimento precisavam migrar sem serem recriadas. Antes da primeira implantação, elas foram consolidadas numa `0001_initial` por app, já com o campus, e as bases de desenvolvimento foram recriadas. As seções 1 a 4 ficam como registro de como a migração foi feita;
- a janela, o backup externo e o rollback (seções 5, 7 e 9) ficam **opcionais** e servem de roteiro para o primeiro ambiente com dados reais, se ele surgir antes desta mudança;
- a verificação de integridade (seção 8) continua obrigatória: o mesmo script valida as bases de desenvolvimento e, depois, cada campus novo;
- a primeira implantação na Railway (F12) já nasce multi-tenant, com Salinas criado pela migration `tenancy.0001_initial`.

## 1. Princípios

- Só **acrescentar** colunas e tabelas; nenhuma tabela de dados é recriada. IDs, sequências e FKs permanecem.
- Preenchimento por `UPDATE … SET tenant_id = <Salinas>` em cada tabela (uma instrução por tabela).
- Nas funções `RunPython`, os models históricos usam o `Manager` comum (nenhum manager do projeto tem `use_in_migrations`), então o filtro de tenant e a proteção do `AuditLogQuerySet` **não** atuam dentro das migrations. Isso é necessário para preencher `AuditLog`, e precisa continuar assim: `TenantManager` **não** deve declarar `use_in_migrations = True`.
- Toda migration de dados tem função reversa.

## 2. Ordem das migrations

| # | App | Migration | Conteúdo |
|---|---|---|---|
| 1 | `tenancy` | `0001_initial` | Cria `Tenant` e `Membership` |
| 2 | `tenancy` | `0002_salinas` | Cria o campus Salinas (`slug` de `DJANGO_INITIAL_TENANT_SLUG`, padrão `salinas`; nome "IFNMG – Campus Salinas") |
| 3 | `accounts`, `schedule`, `bookings`, `imports`, `notices`, `audit`, `outbox`, `system_settings` | `00xx_tenant_add` | `AddField tenant` **nulo** em cada model da [classificação](tenant-e-heranca-de-models.md#3-classificação-dos-models); `AllocationTeacher` (abaixo) |
| 4 | mesmos apps | `00xx_tenant_fill` | `RunPython`: `update(tenant_id=salinas.id)` onde `tenant_id IS NULL`, nas tabelas com tenant obrigatório; `SystemSetting`: `geral` → Salinas, `smtp` → nulo; `AuditLog` e `OutboxEntry` → Salinas |
| 5 | `tenancy` | `0003_memberships` | `RunPython`: um vínculo por usuário (seção 3) |
| 6 | mesmos apps | `00xx_tenant_required` | `AlterField tenant` para `NOT NULL` (onde obrigatório); `RemoveConstraint`/`AddConstraint` das unicidades por campus; índices com `tenant` |
| 7 | `accounts` | `00xx_remove_userrole` | Remove `UserRole` e `User.roles` (só depois que o código novo estiver em produção; ver seção 6) |

Dependências declaradas: 3 depende de 2; 4 de 3; 5 de 4 (`accounts`); 6 de 4 e 5.

### 2.1 Through explícito de `Allocation.teachers`

A tabela automática `schedule_allocation_teachers` (`id`, `allocation_id`, `teacher_id`) vira o model `AllocationTeacher` sem recriar a tabela:

1. `SeparateDatabaseAndState`: no estado, cria `AllocationTeacher` com `db_table='schedule_allocation_teachers'` e muda `Allocation.teachers` para `through='AllocationTeacher'`; no banco, nada.
2. `AddField tenant` nulo; preencher; `NOT NULL`.
3. `UniqueConstraint(allocation, teacher)` com o nome da restrição já existente na tabela automática (conferir o nome com `\d schedule_allocation_teachers` antes de escrever a migration).

## 3. Vínculos dos usuários existentes

| Usuário hoje | Vínculo com Salinas | Observação |
|---|---|---|
| Com perfil (`UserRole`) | `role` = mesmo perfil (agora de Salinas), `is_tenant_admin=False`, `is_active = user.is_active` | Preserva exatamente as permissões |
| `is_superadmin=True` | `is_tenant_admin=True`, `role` nulo, `is_active = user.is_active` | O superadmin perde o acesso implícito aos campi; o vínculo preserva o acesso a Salinas. Continua administrador da plataforma |
| Sem perfil e sem superadmin | nenhum vínculo | Não deveria existir (o cadastro exige perfil); a migration lista esses casos no log |

`User.is_active` continua como está. Quem estava desativado fica com conta bloqueada **e** vínculo inativo; a reativação em Salinas passa a mexer no vínculo, e o desbloqueio da conta, no painel global (decisão registrada no ADR-08).

Depois do passo 5, a continuidade administrativa de Salinas é conferida pela própria migration: se nenhum vínculo ativo de Salinas tiver capacidade administrativa, a migration falha (não deve acontecer, porque a regra atual já garantia isso globalmente).

## 4. Unicidades por campus

Feitas no passo 6, na mesma transação (o PostgreSQL executa DDL dentro de transação): remove a restrição global e cria a restrição por campus com o mesmo nome quando possível. Com uma única linha de tenant, as novas restrições nunca falham na criação, porque as antigas eram mais fortes.

| Antes | Depois |
|---|---|
| `schedule_semester.code UNIQUE` | `semester_code_unique_per_tenant (tenant_id, code)` |
| `space_name_unique_ci`, `space_alias_unique_ci`, `teacher_name_unique_ci`, `course_name_unique_ci`, `subject_name_unique_ci` | `(tenant_id, lower(name))`, mesmos nomes |
| `accounts_role.code UNIQUE`, `role_name_unique_ci` | `(tenant_id, code)`, `(tenant_id, lower(name))` |
| `system_settings_systemsetting.kind UNIQUE` | `(tenant_id, kind) NULLS NOT DISTINCT` + `CheckConstraint` de coerência |

## 5. Estratégia de implantação

### 5.1 Recomendada: janela curta

O volume é o de um campus (milhares de linhas, não milhões). As instruções `ALTER TABLE … ADD COLUMN` (nula, sem padrão) e `UPDATE` são rápidas nessa escala, e `SET NOT NULL` faz uma varredura por tabela.

1. Avisar os usuários; escolher horário sem uso (noite ou fim de semana).
2. Parar `worker` e `import_worker`; colocar o `web` em manutenção (página estática ou réplica 0).
3. Backup (seção 7).
4. Registrar as contagens por tabela (seção 8).
5. Implantar a versão nova: o pre-deploy roda `migrate` (passos 1 a 6).
6. Rodar as verificações (seção 8).
7. Liberar `web`, depois os workers.
8. Testes de fumaça em `salinas.ifagenda.com.br`.

Tempo estimado de indisponibilidade: 15 a 30 minutos, dominado por backup e verificação.

### 5.2 Alternativa progressiva (sem janela)

Se a indisponibilidade não for aceitável:

| Versão | Código | Migrations |
|---|---|---|
| N+1 (expandir) | Atual + `TenantMiddleware` em modo "só Salinas" que define o contexto mas não exige vínculo; models gravam `tenant` quando houver contexto | Passos 1 a 5 (colunas nulas, preenchimento, vínculos) |
| N+2 (ativar) | Filtro global e autorização por vínculo | Repete o preenchimento (idempotente, pega linhas criadas entre N+1 e N+2) e aplica o passo 6 |
| N+3 (contrair) | Sem referências a `UserRole` | Passo 7 |

Mais trabalho (código de transição) e mais risco de inconsistência durante a convivência; só vale se a janela for impossível.

## 6. Remoção de `UserRole`

Fica numa migration separada (passo 7) e numa versão posterior, para que o rollback da versão principal ainda encontre os perfis originais. Até lá, `UserRole` não é mais lida nem escrita pelo código novo.

## 7. Backup

- **Antes de tudo**: `pg_dump -Fc` do banco para um arquivo fora da Railway (máquina da operação ou armazenamento do campus), além de um **backup manual** na aba Backups do volume na Railway.
- Conferir que o arquivo restaura numa base vazia (`pg_restore` em ambiente local) **antes** da janela.
- Guardar o backup por pelo menos 90 dias.

Limitações da Railway a considerar: backup manual limitado a 50% do tamanho do volume; restauração só no mesmo projeto e ambiente; limpar o volume apaga os backups ([backups](https://docs.railway.com/reference/backups)). Por isso o `pg_dump` externo é obrigatório.

## 8. Verificação de integridade

Antes e depois, por tabela:

```sql
SELECT 'schedule_space' AS t, count(*) FROM schedule_space
UNION ALL SELECT 'bookings_booking', count(*) FROM bookings_booking
-- … uma linha por tabela de dados
;
```

Depois:

| Verificação | Critério |
|---|---|
| Contagens iguais às de antes | Obrigatório |
| `SELECT count(*) FROM <tabela> WHERE tenant_id IS NULL` nas tabelas de tenant obrigatório | 0 |
| `SELECT max(id)` e `last_value` das sequências | iguais aos de antes |
| Todo usuário com perfil ou superadmin tem vínculo com Salinas | `SELECT count(*) FROM accounts_user u LEFT JOIN tenancy_membership m ON … WHERE m.id IS NULL AND (u.is_superadmin OR EXISTS (SELECT 1 FROM accounts_userrole r WHERE r.user_id = u.id))` = 0 |
| Perfil do vínculo = perfil antigo | `JOIN` entre `accounts_userrole` e `tenancy_membership` sem divergências |
| Nenhuma FK cruzada (trivial com um campus, mas o script é o mesmo que será usado depois) | Para cada relação, `JOIN` com `a.tenant_id <> b.tenant_id` = 0 |
| `python manage.py check --deploy` e `migrate --check` | Sem erros |
| Suíte de testes no CI | Verde |
| Fumaça: login de um docente, de um administrador e do superadmin; grade do semestre; agenda; calendário público; envio de um e-mail de teste | OK |

O script SQL de verificação fica versionado (proposta: `tenancy/sql/verify_tenant_integrity.sql`) e é reaproveitado depois do cadastro de cada novo campus.

## 9. Rollback

| Momento da falha | Ação |
|---|---|
| Durante `migrate` | Cada migration é atômica; a que falhou é desfeita sozinha. Corrigir e repetir, ou voltar a imagem anterior e rodar `migrate` reverso até o estado anterior (todas as migrations têm reversa) |
| Depois do `migrate`, antes de liberar o acesso | `migrate <app> <migration anterior>` para cada app (reverso), voltar a imagem anterior |
| Depois de liberar o acesso, nas primeiras horas | Preferir correção para frente. Se for preciso voltar: reverso das migrations (os dados criados entretanto têm `tenant_id` de Salinas, que a remoção da coluna descarta sem perda) e imagem anterior |
| Corrupção ou perda de dados | Restaurar o `pg_dump`; dados criados depois do backup são perdidos, por isso a janela é curta e o "vai/não vai" é decidido nela |

A migration 7 (remoção de `UserRole`) não tem rollback sem backup; por isso ela só roda numa versão posterior, depois de estabilizada.

## 10. Itens fora do banco

- Cache público: a chave muda de formato; o cache antigo expira sozinho (TTL de 10 a 60 minutos). Opcional: `FLUSHDB` do Redis na janela.
- Sessões: com a mudança de `SESSION_COOKIE_DOMAIN`, todos precisam entrar de novo; limpar `django_session` na janela.
- Endereço: o endereço antigo (o domínio usado antes, se houver) passa a redirecionar (301) para `salinas.ifagenda.com.br`, por regra no `TenantMiddleware` mantida por alguns meses (links de e-mails antigos e ICS assinados).
