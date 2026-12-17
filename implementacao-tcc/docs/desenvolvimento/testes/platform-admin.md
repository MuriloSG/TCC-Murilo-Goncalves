# Testes do app `platform_admin`

Painel da plataforma em `admin.<domínio>`. Comportamento descrito em [administração global](../../multi-tenancy/administracao-global.md). Regras para escrever testes em [testes](../testes.md#regras-para-escrever-testes).

## Auxiliares

- `base.py`: `PlatformTestCase`, com um superadmin sem vínculo com campus logado no host do painel (`admin.testserver`) e com login recente; `platform_url` monta as rotas do URLConf do painel e `platform_audit` lê a auditoria de todos os campi.

## Módulos

### `test_platform.py`

| Classe | O que garante |
|---|---|
| `PlatformAccessTests` | Toda rota do painel é só do superadmin ativo e fora dos campi; as ações de escrita pedem a senha de novo depois de 15 minutos |
| `ProvisioningTests` | O cadastro deixa o campus pronto para o primeiro acesso, com os perfis iniciais e o administrador; as recusas aparecem no campo; o comando `create_tenant` usa o mesmo serviço |
| `TenantManagementTests` | Edita, desativa e nomeia administradores de campus; desativar a conta vale em todos os campi; a auditoria filtra por campus |

O servidor de e-mail do painel é testado em [`system_settings`](system-settings.md).
