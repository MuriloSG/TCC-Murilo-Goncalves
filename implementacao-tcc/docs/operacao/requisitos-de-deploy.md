# Requisitos de deploy e de envio de e-mails

O que uma hospedagem precisa oferecer para rodar o IFAgenda, o que é preciso para os e-mails saírem e o passo a passo no Railway. A imagem e os processos estão em [deploy](deploy.md); as variáveis, em [configuração](configuracao.md); o funcionamento do envio, em [e-mails](../funcionalidades/emails.md).

## Requisitos da hospedagem

| # | Requisito | Por quê |
|---|---|---|
| 1 | Build de imagem pelo `Dockerfile` | A imagem sai completa, com o CSS e os estáticos |
| 2 | Processo `web` (Daphne, porta 8000) | HTTP e WebSocket na mesma porta |
| 3 | WebSocket repassado pelo proxy | Notificações em tempo real no sino |
| 4 | Processo `worker` sempre ligado (`python manage.py process_outbox`) | Sem ele, nenhum e-mail sai |
| 5 | Processo `import_worker` sempre ligado (`python manage.py process_imports`) | Sem ele, as importações ficam em processamento |
| 6 | PostgreSQL 15 ou superior | Usa `nulls_distinct` |
| 7 | Extensão `btree_gist` | Criada pela primeira migration de `bookings` (restrição de conflito de horários) |
| 8 | Redis com senha, em rede privada | Cache público, limites de tentativa e notificações do `import_worker`. Sem ele, o sistema roda sem essas funções (`notices.W001`) |
| 9 | Rede privada entre aplicação, banco e Redis | Banco e Redis não ficam expostos |
| 10 | HTTPS com proxy reverso | O proxy termina o TLS e envia `X-Forwarded-For` e `X-Forwarded-Proto` |
| 11 | Variáveis de ambiente com segredos | `DJANGO_SECRET_KEY`, `DJANGO_CREDENTIALS_KEY`, senhas do banco e do Redis |
| 12 | `migrate` a cada atualização | Cria o catálogo de permissões e os perfis iniciais |
| 13 | Shell interativo | `create_superadmin` pede a senha no terminal; `check --deploy` |
| 14 | Processos 24h, sem hibernar | Os workers consultam as filas continuamente |
| 15 | Coleta dos logs do `stdout` | Todos os logs vão para o `stdout` |
| 16 | Backup do PostgreSQL | O banco é o único estado do sistema |
| 17 | Saída de rede para o servidor SMTP | Ver [requisitos dos e-mails](#requisitos-dos-e-mails) |

Não é preciso armazenamento de arquivos: o sistema não grava mídia.

## Requisitos dos e-mails

O sistema envia dois e-mails: o link para definir a senha de um usuário novo e o link de recuperação de senha. Sem eles, um usuário cadastrado sem senha provisória não consegue entrar.

| # | Requisito | Onde |
|---|---|---|
| 1 | Conta num servidor SMTP (e-mail institucional, Gmail, Brevo, Amazon SES etc.) | Externo |
| 2 | Saída liberada para a porta do servidor (587 com STARTTLS ou 465 com SSL) | Hospedagem |
| 3 | `DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` | Variável de ambiente. O padrão é o console, que só escreve nos logs |
| 4 | `DJANGO_SITE_URL` em HTTPS no domínio da plataforma | Variável de ambiente. Dá o esquema e a porta dos links; o endereço é o do campus do envio |
| 5 | `DJANGO_CREDENTIALS_KEY` estável | Variável de ambiente. Cifra a senha SMTP; trocá-la exige informar a senha de novo |
| 6 | Servidor, porta, segurança, usuário, senha e remetente cadastrados | Painel da plataforma, **E-mail** (`admin.<domínio>/configuracoes/email/`), pelo superadmin. Cada campus define só o nome do remetente |
| 7 | Processo `worker` rodando | Hospedagem. Os e-mails ficam na fila até ele enviar |

Sem o item 6, nenhum e-mail sai, nem para o console: os envios ficam `A_ENVIAR` sem gastar tentativas e saem quando o servidor for cadastrado.

### Escolha do servidor SMTP

| Servidor | Configuração | Observação |
|---|---|---|
| Gmail ou Google Workspace | `smtp.gmail.com`, 587, STARTTLS | Exige verificação em duas etapas e uma senha de app no lugar da senha da conta. Limite diário de envios da conta |
| E-mail institucional | Dados fornecidos pela TI do campus | Remetente com o domínio `ifnmg.edu.br`, menor chance de cair no spam |
| Serviço transacional (Brevo, Amazon SES, Mailgun) | Host e credenciais SMTP do serviço | Exige verificar o domínio ou o remetente no serviço |

- O remetente pode ter nome: `IFAgenda <agenda@ifnmg.edu.br>`.
- O domínio do remetente precisa autorizar o servidor de envio (SPF e DKIM). Sem isso, os e-mails tendem a cair no spam.

## Railway

Conferido em 22/10/2026 na [documentação do Railway](https://docs.railway.com) e, no caso do PostgreSQL, rodando a imagem do template (`ghcr.io/railwayapp-templates/postgres-ssl:17`): PostgreSQL 17.11, `btree_gist` 1.7 disponível, usuário `postgres` superusuário e `CREATE EXTENSION btree_gist` executado sem erro.

### Atendimento dos requisitos

| Requisito | Railway | Como |
|---|---|---|
| Build pelo `Dockerfile` | Sim | Usa o `Dockerfile` sempre que encontra um no diretório raiz do serviço |
| `web`, `worker`, `import_worker` | Sim | Três serviços do mesmo repositório, cada um com o seu start command |
| WebSocket | Sim | HTTP/1.1, sem limite de inatividade para conexões WebSocket |
| PostgreSQL 15+ | Sim | Template oficial, PostgreSQL 17, sobre a imagem oficial do Docker Hub |
| `btree_gist` | Sim | Incluída na imagem; o usuário do template é superusuário |
| Redis com senha | Sim | Template oficial; expõe `REDIS_URL` com a senha |
| Rede privada | Sim | Bancos são privados por padrão; acesso pelos nomes `*.railway.internal` |
| HTTPS e proxy | Sim | Domínio próprio com coringa (`*.<domínio>`), exigido pelos subdomínios dos campi, com certificado emitido pela Railway |
| Variáveis e segredos | Sim | Com referência entre serviços (`${{Postgres.PGHOST}}`) |
| `migrate` a cada deploy | Sim | Pre-deploy command, executado entre o build e o deploy, com as variáveis e a rede privada |
| Shell interativo | Sim | `railway ssh` |
| Processos 24h | Sim | Cobrança por uso |
| Logs | Sim | Painel por serviço |
| Backup do PostgreSQL | Sim | Aba **Backups** do volume: diário (mantido 6 dias), semanal (27 dias) ou mensal (89 dias), e backup manual |
| Saída SMTP | Só no plano Pro | Nos planos Free, Trial e Hobby o SMTP é bloqueado ([outbound networking](https://docs.railway.com/reference/outbound-networking)) |

Plano para homologação com e-mails: **Pro**. No Hobby, todo o resto funciona e os e-mails aparecem nos logs do `worker` com o backend de console.

### Passo a passo

Os passos, as variáveis, o DNS do domínio coringa, as conferências, o backup e as atualizações estão em [implantação na Railway](railway.md). O domínio gerado pela Railway (`<app>.up.railway.app`) não serve: os campi são subdomínios, e a Railway só aceita o coringa em domínio próprio.
