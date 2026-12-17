# Implantação na Railway

Passo a passo da fase F10 ([plano](../multi-tenancy/plano-de-implementacao.md#f10-infraestrutura-railway-e-domínio)). O desenho está em [domínios e infraestrutura](../multi-tenancy/dominios-e-infraestrutura.md); aqui ficam só os passos e os valores. `<domínio>` é o domínio base escolhido, sem `www` e sem campus (por exemplo, `ifagenda.com.br`).

O que depende do código já está pronto e foi ensaiado localmente com HTTPS e coringa (seção 8). Falta só o que exige o domínio e a conta: os passos 1 a 5 e as conferências do passo 6.

## 1. Antes de começar

- Domínio registrado num provedor de DNS com CNAME no apex (CNAME flattening ou ALIAS), como a Cloudflare. Sem isso, o domínio base não aponta para a Railway.
- Plano Pro da Railway: o Hobby aceita 2 domínios por serviço, e o domínio base mais o coringa já ocupam os dois. O Pro também é o que libera a saída SMTP ([requisitos](requisitos-de-deploy.md)).

## 2. Serviços

Um projeto com cinco serviços, todos na mesma rede privada:

| Serviço | Origem | Comando | Domínio público |
|---|---|---|---|
| `web` | este repositório (Dockerfile) | o padrão da imagem (Daphne) | `<domínio>` e `*.<domínio>` |
| `worker` | mesma imagem | `python manage.py process_outbox` | nenhum |
| `import_worker` | mesma imagem | `python manage.py process_imports` | nenhum |
| PostgreSQL | modelo da Railway, versão 15 ou superior | — | nenhum |
| Redis | modelo da Railway | — | nenhum |

Como fazer na Railway:

1. **New Project > Deploy from GitHub repo**, com este repositório; o serviço criado é o `web`. Em **Settings > Source > Root Directory**, `/implementacao-tcc`; o start command fica vazio (vale o `CMD` da imagem).
2. **+ New > Database > PostgreSQL** e **+ New > Database > Redis**, com os nomes `Postgres` e `Redis`, que aparecem nas referências `${{Postgres.PGHOST}}` e `${{Redis.REDIS_URL}}` das variáveis.
3. `worker` e `import_worker`: **+ New > GitHub Repo**, o mesmo repositório e o mesmo Root Directory, com o **Custom Start Command** da tabela, **Restart Policy** em **Always** e sem domínio público.
4. No `web`, **Settings > Deploy > Pre-deploy Command**: `python manage.py migrate`. Só no `web`, para não haver duas migrações ao mesmo tempo; se ele falhar, a versão anterior continua no ar.
5. Em **Settings > Source > Watch Paths** de cada serviço, `/implementacao-tcc/**` e `!/implementacao-tcc/docs/**`, para uma mudança só na documentação não reconstruir nada.

## 3. Variáveis

Iguais nos três serviços da aplicação (use uma variável compartilhada do projeto):

| Variável | Valor |
|---|---|
| `DJANGO_SECRET_KEY`, `DJANGO_CREDENTIALS_KEY` | gerados uma vez (`python -c "import secrets; print(secrets.token_urlsafe(50))"`); a segunda nunca muda, ou a senha SMTP gravada se perde |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | referências às variáveis do serviço PostgreSQL (`PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGHOST`, `PGPORT`) |
| `DJANGO_REDIS_URL` | referência à `REDIS_URL` do serviço Redis (já com senha, na rede privada) |
| `DJANGO_TENANT_BASE_DOMAIN` | `<domínio>` |
| `DJANGO_ALLOWED_HOSTS` | `.<domínio>` |
| `DJANGO_SESSION_COOKIE_DOMAIN` | `.<domínio>` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://<domínio>,https://*.<domínio>` |
| `DJANGO_SITE_URL` | `https://<domínio>` |
| `DJANGO_TRUSTED_PROXY_SSL_HEADER` | `HTTP_X_FORWARDED_PROTO` |
| `DJANGO_TRUSTED_CLIENT_IP_HEADER` | `X-Real-IP` |
| `DJANGO_EMAIL_BACKEND` | `django.core.mail.backends.smtp.EmailBackend` |

Cole as variáveis em **Variables > Raw Editor** de cada serviço. Também valem `DJANGO_LOG_LEVEL=INFO` e `DJANGO_CACHE_KEY_PREFIX=ifagenda`. O projeto lê o banco pelas variáveis separadas, e não por `DATABASE_URL`.

Ficam sem valor: `DJANGO_DEBUG`, `DJANGO_DEFAULT_TENANT`, `DJANGO_ENVIRONMENT`, `DJANGO_LOCAL_DATABASE` e `DJANGO_USE_X_FORWARDED_HOST` (este, até a conferência do passo 6). HSTS só no passo 7.

O `check --deploy` recusa a combinação errada dessas variáveis: domínio de desenvolvimento (`tenancy.E003`), hosts sem os subdomínios (`tenancy.E005`), cookie de sessão vazio ou fora do domínio (`tenancy.E004`, `tenancy.E006`), cookie CSRF com domínio (`tenancy.E007`), origens do CSRF sem o domínio base e os campi em HTTPS (`tenancy.E008`) e links dos e-mails fora do domínio ou sem HTTPS (`tenancy.E009`); avisa o cabeçalho do proxy vazio (`tenancy.W002`). Para rodá-lo antes da primeira implantação, com as variáveis num arquivo local:

```bash
docker build -t ifagenda . && docker run --rm --env-file producao.env ifagenda python manage.py check --deploy
```

Os únicos avisos esperados são `security.W004` (HSTS) e `security.W008` (o redirecionamento para HTTPS é da Railway).

## 4. Domínios na Railway

No serviço `web`, em *Settings > Networking > Custom Domain*, adicionar `<domínio>` e depois `*.<domínio>`. Para cada um, a Railway mostra os registros a criar no DNS. Nenhum campus precisa de domínio próprio: o coringa cobre `admin.` e todos os slugs, inclusive os cadastrados depois.

## 5. DNS

| Tipo | Nome | Valor | Proxy da Cloudflare |
|---|---|---|---|
| CNAME (flattening) | `@` | o alvo `….up.railway.app` mostrado para `<domínio>` | pode ficar ligado |
| CNAME | `*` | o alvo mostrado para `*.<domínio>` | pode ficar ligado |
| CNAME | `_acme-challenge` | o alvo mostrado para o coringa | **desligado** |
| TXT | os nomes indicados pela Railway | os tokens de verificação | — |

Com a Cloudflare, SSL/TLS no modo **Full** (não *Full (Strict)*). Não criar registro `www`: o `www.<domínio>` responde 404 de propósito. A propagação leva até 72 h; o certificado sai, em geral, em até 1 h depois dela.

## 6. Conferências depois de subir

1. **Certificado:** `https://<domínio>/`, `https://admin.<domínio>/` e `https://salinas.<domínio>/` abrem sem aviso no navegador.
2. **Host:** `https://salinas.<domínio>/` mostra os horários de Salinas. Se der 400 (*Bad Request*), a Railway entregou o nome interno no `Host`: ligar `DJANGO_USE_X_FORWARDED_HOST=1` e repetir. Esse é o único ponto que a documentação da Railway não esclarece; o comportamento do código nos dois casos está testado em `tenancy/tests/test_middleware.py`.
3. **Primeiro acesso:** `python manage.py create_superadmin` pelo terminal do serviço `web` (`railway link` e `railway ssh`, com o [Railway CLI](https://docs.railway.com/guides/cli)), entrar em `https://admin.<domínio>/`, cadastrar o SMTP e o Campus Salinas (ou rodar a [migração de Salinas](../multi-tenancy/migracao-campus-salinas.md)).
4. **Sessão entre campi:** com dois campi e um usuário vinculado aos dois, entrar em um, trocar para o outro pelo menu e conferir que não pede login de novo.
5. **Tempo real:** o sino de notificações conecta (o WebSocket passa pelo proxy da Railway sem configuração).
6. **E-mail:** pedir a redefinição de senha e conferir que o link leva a `https://salinas.<domínio>/…`.

## 7. Depois de tudo em HTTPS

`DJANGO_SECURE_HSTS_SECONDS=31536000` e `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS=1`. Comece com um valor curto (300) por uma semana: depois de ligado, o navegador não aceita HTTP no domínio até o prazo vencer.

## 8. Backup e restauração

- **Agendado:** no serviço PostgreSQL, *Backups*, com cópias diária e semanal (recurso do plano Pro).
- **Antes de cada migração de dados ou atualização grande:** uma cópia lógica, que também serve para levar o banco a outro lugar:

```bash
pg_dump "$DATABASE_PUBLIC_URL" --format=custom --file=ifagenda-$(date +%Y%m%d).dump
```

- **Restauração:** parar `web`, `worker` e `import_worker` e restaurar numa transação só, que desfaz tudo se algo falhar:

```bash
pg_restore --dbname="$DATABASE_PUBLIC_URL" --clean --if-exists --no-owner --single-transaction ifagenda-AAAAMMDD.dump
```

O backup é da base inteira, com todos os campi; restaurar um campus isolado exige script próprio ([ADR-01](../multi-tenancy/decisoes-arquiteturais.md#adr-01-banco-e-esquema-compartilhados-com-tenant_id)).

## Ensaio local de produção

`make homolog-up` sobe, num projeto Docker separado do desenvolvimento (outro banco, outros volumes e segredos gerados em `homolog/.env`), a imagem real com `DEBUG` desligado e o Daphne, atrás de um Caddy que faz o papel da Railway: HTTPS com certificado coringa próprio em `*.ifagenda.test`, porta 8443, e os mesmos cabeçalhos `X-Forwarded-*`. Uma vez, é preciso apontar os nomes para a máquina no `/etc/hosts`:

```text
127.0.0.1 ifagenda.test admin.ifagenda.test salinas.ifagenda.test januaria.ifagenda.test
```

e confiar no certificado raiz que `make homolog-ca` copia para `homolog/raiz-caddy.crt` (ou aceitar o aviso do navegador). Os demais alvos: `homolog-manage`, `homolog-check`, `homolog-logs`, `homolog-backup`, `homolog-restore` e `homolog-down`.

Conferido em 16/12/2026 no ensaio:

- o `check --deploy` passa só com os avisos esperados;
- domínio base, Salinas e Januária respondem em HTTPS com o certificado válido; o painel redireciona para o login, e `www.` e slug inexistente dão 404;
- a mesma sessão vale nos dois campi (cookie em `.ifagenda.test`), a troca de campus funciona pelo formulário, e o token CSRF de um campus é recusado no outro (403);
- os links gerados saem em `https://` com a porta do proxy, e o WebSocket abre pelo proxy (101);
- a cópia com `pg_dump` e a restauração com `pg_restore` devolvem o banco ao estado da cópia (o campus criado depois some) com as migrations em dia.
