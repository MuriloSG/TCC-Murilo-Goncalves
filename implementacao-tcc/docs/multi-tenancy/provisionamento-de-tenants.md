# Provisionamento de campi

> **Implementado na F8 (16/12/2026)** em `tenancy/provisioning.py` (`provision_tenant`), na tela Campi > Cadastrar campus do painel e no comando `create_tenant`. Os perfis iniciais vêm de `accounts/initial_roles.py`, com as concessões que Salinas recebeu; as migrations antigas continuam com a própria cópia, porque migration não importa código da aplicação. A conta que já existe é associada sem e-mail novo.

Provisionamento de **dados**: cadastrar um campus e deixá-lo pronto para o primeiro acesso. Não há provisionamento de **infraestrutura** por campus: o wildcard já cobre o novo subdomínio ([domínios](dominios-e-infraestrutura.md)).

## 1. Entrada

Formulário do painel global ([administração global](administracao-global.md)):

| Campo | Validação |
|---|---|
| Nome | obrigatório, até 150 caracteres |
| Sigla | obrigatória, até 30 |
| Slug | `tenant_slug_format`; único sem caixa; fora da lista de reservados; sugerido a partir da sigla |
| E-mail do administrador inicial | domínio institucional (`validate_institutional_email`, `accounts/models.py:59`) |
| Nome do administrador | obrigatório só se o e-mail não tiver conta |
| Perfis iniciais | modelo "padrão" (cópia de `ADMINISTRADOR` e `DOCENTE`) |

## 2. Serviço `provision_tenant`

Arquivo proposto: `tenancy/provisioning.py`. Segue o padrão do projeto de regra em operação de model/manager (`TenantManager.provision(...)` ou função de módulo chamada pela view e por um comando `create_tenant`).

```text
provision_tenant(name, short_name, slug, admin_email, admin_name, executor):
    validar dados (full_clean)
    with transaction.atomic():
        with platform_scope('provisionamento'):
            tenant = Tenant.objects.create(...)                       # unicidade do slug garantida no banco
            with tenant_context(tenant):
                SystemSetting.objects.save_general(defaults)           # configuração geral do campus
                roles = copiar_perfis_iniciais(tenant)                 # ADMINISTRADOR, DOCENTE + RolePermission
                user, created = conta_por_email(admin_email, admin_name)
                Membership.objects.create(user=user, tenant=tenant, role=roles['ADMINISTRADOR'],
                                          is_tenant_admin=True, created_by=executor)
                if created: OutboxEntry.enqueue(PASSWORD_LINK, user.pk)   # com tenant → link do campus
                else:       OutboxEntry.enqueue(MEMBERSHIP_ADDED, ...)   # tipo de e-mail novo
                AuditLog.record(CREATE, CAMPUS, tenant.pk, new_values=...)
    invalidar cache de hosts
    return tenant, tenant_url(tenant)
```

## 3. Garantias

| Tema | Como |
|---|---|
| Atomicidade | Tudo num `transaction.atomic()`. Falha em qualquer passo desfaz tudo: não fica campus sem administrador nem administrador sem campus |
| E-mail só depois do commit | O outbox grava a intenção na mesma transação (ADR 4 do projeto); o worker só vê o item depois do commit |
| Unicidade | `tenant_slug_unique_ci` no banco; a corrida entre dois cadastros com o mesmo slug termina em `IntegrityError` convertido em erro de formulário |
| Integridade | `Membership` com `membership_user_tenant_unique`; perfis copiados no mesmo tenant (o `save()` do vínculo recusa perfil de outro campus) |
| Idempotência | Chamar de novo com o mesmo slug **não** cria outro campus: o serviço procura `Tenant` com o slug; se existe e foi criado com os mesmos dados, devolve o existente e completa passos faltantes (configuração, perfis, vínculo) com `get_or_create`; se os dados divergem, recusa |
| Recuperação | Como é atômico, não há estado intermediário persistido. A idempotência cobre o caso de a resposta HTTP se perder depois do commit |
| Auditoria | `AuditLog` com `resource='CAMPUS'`, executor, valores criados; e um registro por vínculo e perfil criados |
| Continuidade administrativa | Satisfeita desde a criação: o campus nasce com um administrador ativo |

## 4. Perfis iniciais

Hoje os perfis `ADMINISTRADOR` e `DOCENTE` e suas concessões são criados por migration (`accounts/migrations/0001_initial.py:60-65`, `:114`; `0002_semester_permissions.py`). Com perfis por campus:

- as constantes `INITIAL_ROLES` e `INITIAL_GRANTS` passam para um módulo (`accounts/initial_roles.py`) usado pela migration de Salinas **e** pelo provisionamento;
- uma permissão nova criada por migration no futuro precisa decidir se é concedida aos perfis padrão **de todos os campi**; a migration itera sobre os campi com `platform_scope`.

## 5. Primeiro acesso

1. O administrador inicial recebe o e-mail (definição de senha, se a conta é nova; aviso de acesso, se já existia), com link para `https://<slug>.ifagenda.com.br/`.
2. Define a senha (conta nova) e entra.
3. O `MembershipMiddleware` encontra o vínculo ativo com `is_tenant_admin`.
4. O administrador configura identidade visual, configurações gerais, cadastra usuários e importa o ensalamento.

O painel global mostra o endereço do campus logo após o cadastro, para conferência.

## 6. Etapas

O provisionamento é síncrono e rápido (algumas dezenas de linhas). Não precisa de fila. Se no futuro incluir passos lentos (carga de dados de exemplo, cópia de ensalamento), eles entram como item de fila do campus **depois** do commit, com situação própria, sem tornar o cadastro do campus dependente deles.

## 7. Desativação e exclusão

- **Desativar**: `Tenant.is_active=False`, `deactivated_at`. Host passa a responder 404; workers ignoram itens do campus (o item fica na fila); dados preservados. Reversível.
- **Excluir**: não oferecida na interface. `PROTECT` nas FKs impede apagar campus com dados. Uma exclusão definitiva (LGPD, encerramento) seria um comando de gestão próprio, com backup antes, executado pela operação.

## 8. Comando de gestão

`python manage.py create_tenant --name … --short-name … --slug … --admin-email …` chama o mesmo serviço. Útil para a criação de Salinas na migração, para homologação e para recuperação.
