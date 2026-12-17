# Administração do campus

## 1. Princípio

O sistema atual **já é** a administração de um campus: usuários, perfis, configurações, espaços, ensalamento, agenda, notificações, painel, relatórios e auditoria existem e estão protegidos por permissão. A proposta não cria um segundo painel. Ela faz essas telas funcionarem dentro do campus do host e acrescenta o que falta (vínculos, identidade visual).

Assim não há regra duplicada: as operações de model (`User.change_role`, `SpaceManager.register`, `BookingRequest.approve`, etc.) continuam sendo o único lugar das regras (ADR 1 do projeto).

## 2. Endereço

- As telas mantêm os caminhos atuais: `salinas.ifagenda.com.br/usuarios/`, `/perfis/`, `/configuracoes/gerais/`, `/auditoria/`, `/espacos/`, etc.
- Proposta de conveniência: `/admin/` passa a ser uma página-índice "Administração do campus", que reúne os atalhos das telas de gestão às quais o usuário tem permissão. Ela não tem regras próprias.
- `/admin/` não colide com o Django Admin, que não está instalado.

## 3. Quem acessa

| Condição | Verificada em |
|---|---|
| Autenticado | `login_required` no `urls.py` (como hoje) |
| Vínculo ativo com o campus do host | `MembershipMiddleware` |
| Permissão da tela no vínculo (ou `is_tenant_admin`) | `PermissionMiddleware` → `has_perm` pelo vínculo |
| Ações reservadas (perfis, configurações, promover administrador) | `is_tenant_admin` do vínculo |

As três camadas valem para GET, POST, htmx e qualquer endpoint interno, porque estão no middleware e não no template.

## 4. Funcionalidades e reaproveitamento

### 4.1 Gestão de usuários

| Funcionalidade | Tela existente | Mudança |
|---|---|---|
| Listar usuários | `user_list` (`accounts/urls.py:11`) | Lista vínculos do campus (`Membership.of_current_tenant()`); coluna "administrador do campus" |
| Cadastrar | `user_create` | Cria ou associa conta ([usuários, 6.3](usuarios-e-autorizacao.md#63-e-mails-duplicados-e-contas-existentes)) |
| Editar | `user_update` | Dados da conta só editáveis se ela for exclusiva do campus ([6.2](usuarios-e-autorizacao.md#62-dados-globais-da-conta)) |
| Ativar/desativar | `user_deactivate`, `user_reactivate` | Agem sobre o vínculo |
| Trocar perfil | `user_change_role` | Agem sobre `Membership.role` |
| Promover/rebaixar administrador | — (nova) | `membership_admin` (POST), só administrador do campus |
| Importar usuários | `user_import_*` | Importação cria ou associa contas no campus |

### 4.2 Perfis e permissões

| Funcionalidade | Tela existente | Mudança |
|---|---|---|
| Perfis do campus | `role_list`, `role_create`, `role_detail`, `role_update`, `role_permissions`, `role_delete` | `Role` passa a ser do campus (filtrado). Permissões reservadas continuam fora do catálogo concedível |

### 4.3 Gestão institucional

| Funcionalidade | Situação | Proposta |
|---|---|---|
| Informações do campus (nome exibido, sigla) | Fixas no código | Nova tela `/admin/campus/`, editando campos do `Tenant` permitidos ao campus (nome exibido, cor, logotipo, nome do remetente). Slug e situação só pela plataforma |
| Logotipo | `ui/static/ui/img/logo-horizontal-negativo.png` fixo | Upload validado (PNG/SVG sanitizado, ≤ 512 KB, dimensões máximas) guardado em armazenamento de objetos ou volume, sob `tenants/<tenant_id>/logo.<ext>`; sem logotipo, usa o padrão do IFNMG. Exige `Pillow` e configuração de `MEDIA`/storage, que o projeto ainda não tem |
| Identidade visual | Tailwind compilado no build | Só a cor de destaque, aplicada por variável CSS no `<style>` do layout; validada como `#RRGGBB` |
| Configurações gerais | `configuracoes/gerais/` (`system_settings`) | Mantida; passa a gravar a configuração do campus |
| Servidor SMTP | `configuracoes/email/` | **Sai** do campus e vai para a plataforma; o campus só define o nome do remetente |

### 4.4 Gestão operacional

Sem mudança funcional, porque o filtro global faz a parte de isolamento:

- espaços (`schedule`), semestres, faixas, ensalamento e importação da planilha;
- cursos, disciplinas, turmas;
- agenda (solicitações, análise, agendamentos);
- notificações publicadas (`notices`), com "todos os usuários" = usuários do campus;
- painel (`panel`), mapa de calor e relatório de solicitações (`reports`);
- auditoria (`audit`), mostrando só os registros do campus.

### 4.5 Implementação (F7)

Implementado em 16/12/2026: `/admin/` como índice, `/admin/campus/` com nome, sigla, nome do remetente e logotipo (PNG guardado no banco), e a promoção do administrador pela tela de usuários. A cor de destaque ficou de fora, e a tela do SMTP só sai do campus na F8. Detalhes no [plano](plano-de-implementacao.md#f7-administração-do-campus).

## 5. O que o administrador do campus não faz

- Ver ou alterar outro campus (o host define o campus; não há seletor de escopo).
- Criar, renomear, ativar ou desativar campi.
- Bloquear a conta global de um usuário (só desativa o vínculo).
- Alterar e-mail, nome ou `username` de conta compartilhada com outro campus.
- Configurar o SMTP da plataforma.
- Tornar alguém administrador da plataforma.

## 6. Textos e marca

Os pontos com "IFNMG Campus Salinas" fixo ([diagnóstico, seção 8](diagnostico-atual.md#8-identidade-do-campus-salinas-fixa-no-código)) passam a usar um context processor `tenancy.context_processors.tenant`, que expõe `tenant.name`, `tenant.short_name` e a URL do logotipo. No apex e no host `admin.` os textos são da plataforma ("IFAgenda – IFNMG"). `ui/text_rules.py` (`PROPER_NOUNS`) ganha os nomes dos campi por regra, não por lista fixa.
