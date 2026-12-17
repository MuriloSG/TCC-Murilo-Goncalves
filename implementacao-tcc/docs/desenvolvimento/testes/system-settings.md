# Testes do app `system_settings`

Configuração do servidor SMTP no banco e checagens de deploy. Comportamento descrito em [e-mails e servidor SMTP](../../funcionalidades/emails.md) e em [configuração](../../operacao/configuracao.md). Regras para escrever testes em [testes](../testes.md#regras-para-escrever-testes).

## Auxiliares

- `base.py`: `configure_smtp` grava a configuração SMTP direto no banco, sem auditoria. É usado também pelos testes que enviam e-mail.

## Módulos

### `test_models.py`

| Classe | O que garante |
|---|---|
| `SaveSmtpTests` | Cria e atualiza a configuração; dados inválidos e senha sem usuário recusados; relay sem credenciais aceito; senha em branco mantém a gravada para o mesmo destino e é recusada para destino novo; remover o usuário apaga a senha; a auditoria não tem a senha |
| `EncryptionTests` | A senha fica cifrada no banco; outra chave torna a configuração inválida; o `repr` esconde a senha |
| `SchemaTests` | Campo desconhecido recusado |
| `ClearSmtpTests` | Limpar é auditado sem a senha |

### `test_views.py`

| Classe | O que garante |
|---|---|
| `GeneralSettingsViewTests` | As configurações gerais do campus pela tela |
| `PlatformSmtpViewTests` | O servidor de e-mail é da plataforma, configurado só pelo superadmin no painel: cadastro, edição e limpeza pelas telas; recusas no campo; a senha nunca chega à tela |

### `test_checks.py`

`DeploymentCheckTests`: valores de produção passam; padrões de desenvolvimento são recusados; Redis sem senha gera aviso; sem Redis, nada é dito sobre ele.
