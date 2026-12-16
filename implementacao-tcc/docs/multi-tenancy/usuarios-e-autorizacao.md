# Usuários multi-tenant e autorização

## 1. Ponto de partida (encontrado no código)

- Conta única por e-mail (`User.email unique`, `user_email_unique_ci`), login só por e-mail via allauth. **Uma conta para vários campi já é possível sem mudar a autenticação.**
- Perfil (`Role`) é do usuário, e só um (`user_role_one_per_user`, `accounts/models.py:745`).
- `is_superadmin` é do usuário e libera tudo (`accounts/models.py:423-428`); `PERFIL.*` e `CONFIGURACAO.EDITAR` são reservadas a ele (`accounts/permissions.py:90-97`).
- Continuidade administrativa calculada sobre todos os usuários ativos (`accounts/models.py:154-187`).

Tudo o que hoje é "do usuário" e depende do campus passa para o vínculo.

## 2. Model `Membership` (`UsuarioTenant`)

O nome de classe proposto é `Membership` (em `tenancy/models.py`), seguindo o padrão em inglês dos models do projeto; `verbose_name = 'vínculo com o campus'`. Na documentação e na interface, "vínculo".

```python
class Membership(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='memberships')
    tenant = models.ForeignKey('tenancy.Tenant', on_delete=models.PROTECT, related_name='memberships')
    role = models.ForeignKey('accounts.Role', on_delete=models.PROTECT, null=True, blank=True, related_name='memberships')
    is_tenant_admin = models.BooleanField('administrador do campus', default=False)
    is_active = models.BooleanField('ativo', default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name='+')
    deactivated_at = models.DateTimeField(null=True, blank=True)

    objects = MembershipManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'tenant'], name='membership_user_tenant_unique'),
            models.CheckConstraint(condition=Q(role__isnull=False) | Q(is_tenant_admin=True),
                                   name='membership_role_or_admin'),
        ]
        indexes = [models.Index(fields=['tenant', 'is_active'], name='membership_tenant_active_idx')]
```

Decisões:

| Item | Decisão | Motivo |
|---|---|---|
| `user` `CASCADE` | Mantido do pedido | Vínculo não existe sem a conta. Na prática usuários não são apagados (`delete_users` só no banco local) |
| `tenant` `PROTECT` | Diferente do pedido (`CASCADE`) | Apagar um campus não pode apagar em silêncio os vínculos; campus é desativado, não apagado |
| `role` no vínculo | Substitui `UserRole` | "Papéis específicos do vínculo". O perfil é do campus (ADR-06), e o `save()` recusa perfil de outro campus |
| `role` nulo só para administrador | `membership_role_or_admin` | Como o superadmin atual, que não precisa de perfil |
| `is_tenant_admin` no vínculo | Requisito | Ser administrador em Salinas não dá nada em Montes Claros |
| Permissões avulsas por vínculo | **Não** na primeira versão | O RBAC atual é só por perfil (ADR 3 do projeto); um campus que precise de exceções cria um perfil |
| Histórico | `AuditLog` com `resource='VINCULO'` e `old_values/new_values` | Mesmo padrão do resto do sistema; não cria tabela de histórico paralela |
| Não herda `TenantAwareModel` | Consultado pelos dois lados | O usuário precisa listar **os próprios** vínculos em qualquer host (troca de campus); o administrador lista os do campus. O `MembershipManager` oferece `of_current_tenant()` (exige contexto) e `of_user(user)`; não há `Membership.objects.all()` sem um dos dois em código de tela |

O banco impede vínculo duplicado (`membership_user_tenant_unique`). Reativar um vínculo é `is_active=True` na mesma linha, não um segundo vínculo.

## 3. Papéis e privilégios

| Papel | Onde é definido | O que pode |
|---|---|---|
| Administrador da plataforma | `User.is_superadmin` (renomear para `is_platform_admin` é opcional; o comando `set_superadmin` continua) | Só o painel global (`admin.`). **Nenhum poder implícito nos campi** |
| Administrador do campus | `Membership.is_tenant_admin=True` e `is_active=True` | No campus do vínculo, tudo o que o superadmin pode hoje: todas as permissões, inclusive `PERFIL.*` e `CONFIGURACAO.EDITAR` (só a parte do campus) |
| Usuário do campus | `Membership.role` | As permissões do perfil, naquele campus |
| Sem vínculo | — | Rotas públicas do campus; página "sem acesso" nas demais |

Exemplo do pedido, que o modelo atende linha a linha:

| Usuário | Campus | `is_tenant_admin` | Efeito |
|---|---|---|---|
| João | Salinas | sim | Administra Salinas |
| João | Montes Claros | não | Perfil comum em Montes Claros |
| João | Almenara | não | Perfil comum em Almenara |
| Maria | Salinas | não | Perfil comum em Salinas |
| Maria | Montes Claros | sim | Administra Montes Claros |

### 3.1 Permissões reservadas

| Grupo | Hoje | Proposta |
|---|---|---|
| `PERFIL.*`, `CONFIGURACAO.EDITAR` | Reservadas ao superadmin | Reservadas ao **administrador do campus** (não concedíveis por perfil, como hoje) |
| `PLATAFORMA.*` (novo: `CAMPUS.CRIAR`, `CAMPUS.EDITAR`, `CAMPUS.DESATIVAR`, `PLATAFORMA.AUDITORIA`…) | — | Só o administrador da plataforma; não aparecem no catálogo de perfis dos campi |
| Promover/rebaixar administrador do campus | — | Só administrador do campus ou da plataforma |

## 4. Nova regra de `has_perm`

```text
has_perm(user, perm):
    se não user.is_active: False
    tenant = current_tenant()
    se tenant é None:                       # host da plataforma ou apex
        return user.is_superadmin and perm in PLATFORM_PERMISSIONS
    m = vínculo ativo de user com tenant     # carregado uma vez por requisição em request.membership
    se m é None: False
    se m.is_tenant_admin: perm não está em PLATFORM_PERMISSIONS
    senão: perm em permissões do m.role, menos as reservadas
```

- `effective_permissions()` passa a ser cacheado **por (usuário, tenant)**: o cache atual na instância (`_effective_permissions_cache`) vira um dicionário por `tenant_id`, para que nunca sobreviva a uma troca de contexto.
- `has_module_perms`, `covers`, `granted_permissions` seguem a mesma regra.
- O `PermissionMiddleware` não muda: continua chamando `request.user.has_perm(permission)`.
- `User.role` (propriedade) passa a devolver o perfil do vínculo corrente.

## 5. Regras que passam a considerar o vínculo

| Regra atual | Local | Nova forma |
|---|---|---|
| Continuidade administrativa | `accounts/models.py:154-187` | Por campus: cada campus ativo precisa de ao menos um vínculo ativo com `is_tenant_admin` ou com todas as permissões de `ADMINISTRATIVE_CAPABILITY`. `lock_active_users()` vira `lock_tenant_memberships(tenant)` |
| `check_role_assignable`, `check_account_manageable` | `:93`, `:123` | Comparam as permissões do executor **no campus corrente**; administrador do campus equivale ao superadmin de hoje |
| `UserQuerySet.with_permission` | `:225` | `in_tenant(tenant).with_permission(code)`: usuários com vínculo ativo cujo perfil tem a permissão, ou administradores do campus |
| `register` | `:254` | Cria `User` (se não existir) + `Membership` com perfil + docente do `username` no campus corrente |
| `change_role` | `:448` | Altera `Membership.role` |
| `deactivate`/`reactivate` | `:506`, `:515` | Na tela do campus, alteram `Membership.is_active`. `User.is_active` (bloqueio total da conta) só no painel global |
| `update_details` (nome, e-mail, username) | `:468` | Ver 6.2 |
| `end_sessions_if_changed_by_another` | `:400` | Mantido para e-mail/senha/bloqueio global. Para mudança de vínculo ou perfil, **não** é preciso derrubar a sessão: o vínculo é lido a cada requisição |
| Destinatários de notificações | `notices/models.py:57`, `bookings/notifications.py:44` | Usuários com vínculo ativo no campus |
| Docente ↔ usuário | `schedule/models.py:1764`, `:1320` | Sem mudança na regra (por `username`); o `Teacher` buscado já é do campus corrente |

## 6. Administração dos vínculos pelo campus

### 6.1 Operações

| Operação | Quem | Efeito |
|---|---|---|
| Consultar usuários do campus | `USUARIO.VISUALIZAR` no campus | Lista `Membership.of_current_tenant()` com dados do usuário |
| Cadastrar usuário (e-mail novo) | `USUARIO.CRIAR` | Cria `User` sem senha + vínculo + e-mail de definição de senha com link do campus |
| Associar usuário existente | `USUARIO.CRIAR` | Cria só o vínculo; avisa o usuário por e-mail ("você recebeu acesso ao Campus X") |
| Reativar vínculo existente e inativo | `USUARIO.ALTERAR_SITUACAO` | `is_active=True` na mesma linha |
| Desativar vínculo | `USUARIO.ALTERAR_SITUACAO` | `is_active=False`; acesso ao campus termina na próxima requisição; fecha o WebSocket do grupo do campus |
| Trocar perfil | `USUARIO.ALTERAR_PERFIL` | `Membership.role` (perfil do mesmo campus) |
| Promover/rebaixar administrador do campus | Administrador do campus | `is_tenant_admin`; sujeito à continuidade administrativa |
| Importar usuários por planilha (`accounts/imports.py`) | `USUARIO.IMPORTAR` | Mesmo fluxo: cria ou associa |

Nenhuma dessas operações recebe `tenant` do formulário: o campus é sempre `current_tenant()`. Um administrador de Salinas não alcança vínculos de outro campus porque `Membership.of_current_tenant()` só devolve os de Salinas e o `get_object_or_404` do vínculo usa esse recorte.

### 6.2 Dados globais da conta

Nome, e-mail, `username`, senha e bloqueio total são da **conta**, compartilhada entre campi. Regra proposta:

- o administrador do campus pode alterar nome, e-mail e `username` **somente** se o usuário não tiver vínculo com outro campus e não for administrador da plataforma;
- caso contrário, a tela mostra os dados como somente leitura, com a orientação de pedir a alteração ao administrador da plataforma;
- o próprio usuário altera nome e senha no perfil, como hoje.

Motivo: trocar o e-mail ou o `username` de uma conta compartilhada muda o login e o vínculo de docente em **todos** os campi.

### 6.3 E-mails duplicados e contas existentes

- O e-mail continua único na plataforma (`user_email_unique_ci`). Ao cadastrar, o formulário procura a conta pelo e-mail normalizado:
  - não existe → cadastro;
  - existe sem vínculo com o campus → "associar ao campus" (a tela mostra o nome da conta para conferência);
  - existe com vínculo inativo → "reativar vínculo";
  - existe com vínculo ativo → erro de validação.
- Isso revela ao administrador do campus que o e-mail tem conta na plataforma. Como todas as contas são institucionais (`@ifnmg.edu.br`) e o administrador já é servidor do IFNMG, o risco é aceito e registrado (ADR-08). Se não for aceitável, a alternativa é sempre enviar convite e criar o vínculo só quando o usuário aceitar.
- `username` continua único na plataforma (`user_username_unique_ci`). Ao associar uma conta com `username`, o docente correspondente é criado no campus se não existir (`NamedManager.resolve`, já filtrado pelo campus).

## 7. Autenticação

- O login (allauth) funciona em qualquer host. Depois dele:
  - num host de campus com vínculo ativo → segue para a página pedida;
  - num host de campus sem vínculo → página "Você não tem acesso a este campus", com os campi disponíveis;
  - no apex → seletor de campus ([troca de instituição](troca-de-instituicao.md)).
- Recuperação de senha: a conta é global; o link do e-mail aponta para o host em que o pedido foi feito (o `OutboxEntry` grava o tenant; sem tenant, o apex).
- `AccountAdapter.authenticate` (`accounts/adapters.py:28`) continua recusando conta inativa; vínculo inativo não impede o login, só o acesso ao campus.

## 8. Riscos

| Risco | Controle |
|---|---|
| Cache de permissões sobrevivendo à troca de campus | Cache por `tenant_id` (seção 4) |
| Administrador da plataforma usado como "superusuário de dados" | Sem poder implícito; acesso de suporte por vínculo temporário criado e auditado no painel global |
| Campus sem administrador | Continuidade administrativa por campus; o painel global pode nomear administrador |
| Perfil de outro campus atribuído a um vínculo | `save()` do `Membership` e formulário com `Role.objects` (filtrado) |
| Alteração de conta compartilhada por um campus | Regra 6.2 |
