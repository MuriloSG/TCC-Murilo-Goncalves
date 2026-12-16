# Domínios e infraestrutura

Fontes consultadas em 16/12/2026: documentação da Railway ([working with domains](https://docs.railway.com/networking/domains/working-with-domains), [specs and limits](https://docs.railway.com/networking/public-networking/specs-and-limits), [backups](https://docs.railway.com/reference/backups), [PostgreSQL](https://docs.railway.com/guides/postgresql)) e do Django 5.2 ([settings](https://docs.djangoproject.com/en/5.2/ref/settings/)). O estudo da Railway já feito no projeto está em [`../operacao/requisitos-de-deploy.md`](../operacao/requisitos-de-deploy.md).

## 1. Ideia central

A infraestrutura é configurada **uma vez** com um domínio wildcard. Cadastrar um campus é só inserir uma linha em `Tenant`: o DNS e o certificado de `*.ifagenda.com.br` já cobrem `<slug>.ifagenda.com.br`.

| Configurado uma vez (operação) | Automatizado pelo Django a cada campus |
|---|---|
| Registro do domínio `ifagenda.com.br` | Validação e reserva do slug |
| DNS do apex e do wildcard | Linha `Tenant` e configurações iniciais |
| Domínios customizados na Railway (apex + wildcard) | Resolução host → campus no `TenantMiddleware` |
| Certificados (emitidos e renovados pela Railway) | URL do campus nos e-mails |
| Variáveis de ambiente | Cache e grupos de tempo real por campus |

## 2. DNS

| Registro | Nome | Valor | Observação |
|---|---|---|---|
| CNAME (ou ALIAS/flattening) | `ifagenda.com.br` (apex) | valor dado pela Railway (`xxxx.up.railway.app`) | Apex exige provedor com CNAME flattening ou ALIAS dinâmico; a Railway indica a Cloudflare quando o provedor não oferece |
| TXT | indicado pela Railway | token de verificação | Obrigatório; sem ele o domínio responde 404 |
| CNAME | `*.ifagenda.com.br` | valor dado pela Railway | Cobre `admin.`, `www.` e todos os campi |
| CNAME | `_acme-challenge.ifagenda.com.br` | valor dado pela Railway | Necessário para a Railway emitir o certificado wildcard |
| TXT | indicado pela Railway | token do wildcard | Obrigatório |

Com Cloudflare:

- `_acme-challenge` e o CNAME de verificação **sem proxy** (nuvem cinza);
- modo SSL/TLS **Full** (a Railway informa que "Full (Strict)" não funciona como esperado);
- Universal SSL ativo;
- com proxy ligado, só subdomínios de primeiro nível funcionam, que é o caso (`salinas.ifagenda.com.br`).

A propagação pode levar até 72 h; a emissão do certificado costuma sair em até 1 h.

## 3. Railway

- **Domínios do serviço `web`**: `ifagenda.com.br` e `*.ifagenda.com.br`. São dois domínios customizados, dentro do limite do plano Hobby (2 por serviço). O Pro permite 20. Como o plano Pro já é necessário para SMTP ([requisitos](../operacao/requisitos-de-deploy.md)), recomenda-se o Pro.
- **Certificado**: Let's Encrypt, emitido e renovado pela Railway (RSA-2048, 90 dias, renovado com 30 dias de antecedência). Não aceita certificado externo.
- **Restrição**: um subdomínio explícito não pode coexistir com o wildcard em outro serviço. Todos os hosts ficam no mesmo serviço `web`, o que é o desenho proposto.
- **Workers** (`worker`, `import_worker`) não têm domínio público.
- **Proxy**: HTTPS sempre (HTTP é redirecionado), SNI obrigatório. Cabeçalhos enviados à aplicação: `X-Forwarded-Proto` (sempre `https`), `X-Forwarded-Host`, `X-Real-IP`, `X-Railway-Request-Id`, entre outros. A documentação não lista `X-Forwarded-For` e não diz se o `Host` original é preservado.

**A confirmar em homologação** (teste de 5 minutos): pedir `https://teste.ifagenda.com.br/` e registrar `request.META['HTTP_HOST']` e `HTTP_X_FORWARDED_HOST`. Se `Host` já vier com o nome público, nada muda. Se vier o nome interno, ligar `USE_X_FORWARDED_HOST = True`, o que só é seguro porque a Railway é o único caminho até a aplicação e sobrescreve o cabeçalho.

## 4. Django

| Setting | Hoje | Proposta | Motivo |
|---|---|---|---|
| `ALLOWED_HOSTS` | lista exata (`DJANGO_ALLOWED_HOSTS`) | `['.ifagenda.com.br']` (o ponto inicial casa com o apex e qualquer subdomínio) | Documentado no Django. A validação de host continua, e o `TenantMiddleware` faz a segunda checagem (slug existente e ativo) |
| `DJANGO_TENANT_BASE_DOMAIN` (novo) | — | `ifagenda.com.br` | Base para extrair o slug e montar URLs |
| `DJANGO_PLATFORM_ADMIN_SUBDOMAIN` (novo) | — | `admin` | Host do painel global |
| `CSRF_TRUSTED_ORIGINS` | lista | `['https://*.ifagenda.com.br', 'https://ifagenda.com.br']` | O Django aceita curinga com esquema |
| `SESSION_COOKIE_DOMAIN` | não definido | `.ifagenda.com.br` | Ver [troca de instituição, seção 3](troca-de-instituicao.md#3-sessão-entre-subdomínios) |
| `CSRF_COOKIE_DOMAIN` | não definido | **continua não definido** | Token CSRF por host |
| `SECURE_PROXY_SSL_HEADER` | por variável | `HTTP_X_FORWARDED_PROTO` (já documentado no projeto) | — |
| `USE_X_FORWARDED_HOST` | não definido | só se o teste da seção 3 exigir | — |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS` | por variável | `1` depois de todos os subdomínios estarem em HTTPS | O wildcard garante isso |
| `SITE_URL` | uma URL | substituído por `tenant_url(tenant, path)`; `DJANGO_SITE_URL` fica como URL do apex | Links de e-mail por campus |
| `ALLAUTH_TRUSTED_PROXY_COUNT` / `ALLAUTH_TRUSTED_CLIENT_IP_HEADER` | por variável | `X-Real-IP` como cabeçalho do IP do cliente, já que a Railway não documenta `X-Forwarded-For` | Limites de tentativa e auditoria usam o IP |
| Channels `AllowedHostsOriginValidator` | usa `ALLOWED_HOSTS` | sem mudança | Já aceita `.ifagenda.com.br` |

### 4.1 Identificação do subdomínio

```text
host = request.get_host() sem porta, em minúsculas
se host == base ou host == 'www.' + base → público
se host termina com '.' + base:
    rótulo = parte à esquerda; se tiver '.', → 404 (sem subdomínio aninhado)
    se rótulo == admin → plataforma
    senão → Tenant ativo com slug == rótulo, ou 404
se host == algum Tenant.custom_domain ativo → esse campus (futuro)
senão → 404
```

`get_host()` já valida contra `ALLOWED_HOSTS` e levanta `DisallowedHost` (400) para hosts fora da lista, antes de qualquer consulta. A busca do tenant por slug usa cache de 60 s, invalidado quando o campus é editado ou desativado.

### 4.2 Desenvolvimento local

- `*.localhost` resolve para 127.0.0.1 nos navegadores modernos: `salinas.localhost:8000`, `admin.localhost:8000`. Base local: `DJANGO_TENANT_BASE_DOMAIN=localhost`.
- `ALLOWED_HOSTS = ['.localhost']`. O alvo `dev-network` do `Makefile` (acesso pelo IP da rede) não tem subdomínio; para ele, uma variável `DJANGO_DEFAULT_TENANT=salinas` faz o IP cair no campus padrão **somente com `DEBUG=1`**.

## 5. Variáveis de ambiente novas

| Variável | Exemplo (produção) | Obrigatória |
|---|---|---|
| `DJANGO_TENANT_BASE_DOMAIN` | `ifagenda.com.br` | sim |
| `DJANGO_PLATFORM_ADMIN_SUBDOMAIN` | `admin` | não (padrão `admin`) |
| `DJANGO_SESSION_COOKIE_DOMAIN` | `.ifagenda.com.br` | sim em produção |
| `DJANGO_ALLOWED_HOSTS` | `.ifagenda.com.br` | sim |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://ifagenda.com.br,https://*.ifagenda.com.br` | sim |
| `DJANGO_USE_X_FORWARDED_HOST` | vazio ou `1` | conforme teste |
| `DJANGO_DEFAULT_TENANT` | — | só desenvolvimento |

Um check de deploy (como os que o projeto já tem em `system_settings/checks.py`) recusa `SESSION_COOKIE_DOMAIN` que não termine com `DJANGO_TENANT_BASE_DOMAIN` e `DJANGO_DEFAULT_TENANT` com `DEBUG` desligado.

## 6. Redis

Sem mudança de infraestrutura. As chaves do cache público e os grupos do Channels passam a incluir o `tenant_id` ([filtro, seção 8](filtro-global-e-tenant-context.md#8-cache-e-tempo-real)). O limite de 64 MB com `allkeys-lru` continua; com vários campi, o cache público tende a ocupar mais espaço, e a política LRU descarta as chaves mais antigas. Acompanhar o uso de memória depois do terceiro campus.

## 7. Arquivos

O projeto não guarda arquivos hoje. O logotipo por campus é o primeiro. Na Railway o sistema de arquivos do container é efêmero; as opções são um volume montado no `web` (simples, um só serviço pode montar) ou armazenamento de objetos compatível com S3 (exige `django-storages`). Recomendação: armazenamento de objetos, com caminho `tenants/<tenant_id>/…` e nomes gerados pelo servidor. Até lá, o logotipo pode ficar como arquivo estático versionado por campus.

## 8. Domínios personalizados no futuro

Ex.: `agenda.salinas.ifnmg.edu.br`.

- Na Railway: um domínio customizado a mais por campus, com CNAME e TXT no DNS do IFNMG; conta no limite do plano (20 no Pro, ampliável pelo suporte).
- No Django: `Tenant.custom_domain`, incluído em `ALLOWED_HOSTS` e `CSRF_TRUSTED_ORIGINS` por variável ou por um validador de host próprio.
- Sessão: o cookie de `.ifagenda.com.br` não vale em `ifnmg.edu.br`; usar o token de troca descrito na [troca de instituição](troca-de-instituicao.md#3-sessão-entre-subdomínios).
- Este passo **não** é automático: cada domínio próprio exige ação no DNS e na Railway.

## 9. Proxy reverso e réplicas

Hospedagem definida em 16/12/2026: **Railway**. Não há nginx nem outro proxy próprio na frente da aplicação (ADR-14).

- A borda da Railway faz TLS (inclusive o wildcard), redirecionamento HTTPS, WebSocket e repasse do host. Um nginx a mais seria outro serviço e outro salto, e precisaria preservar `Host`, os cabeçalhos de WebSocket e a cadeia de IPs confiáveis (`DJANGO_TRUSTED_PROXY_COUNT`), justamente o que identifica o campus.
- Para escalar, usam-se **réplicas do serviço `web`**, balanceadas pela própria Railway. Condições, já atendidas pelo projeto ou listadas aqui:
  - sessões no banco (padrão do Django), sem sticky session;
  - **Redis obrigatório** com mais de uma réplica: o `InMemoryChannelLayer` só alcança conexões do mesmo processo, e o cache público precisa ser compartilhado;
  - workers (`worker`, `import_worker`) já são seguros com várias instâncias (`select_for_update(skip_locked=True)`);
  - o cache host → campus (60 s por processo) faz uma desativação de campus levar até 60 s para valer em todas as réplicas. Para efeito imediato, a chave do cache leva uma geração guardada no Redis (`tenancy:hosts:generation`), incrementada ao editar ou desativar um campus, no mesmo padrão de `schedule/public_cache.py`.
- Limitação de taxa: a Railway não oferece regra de rate limit por rota. Os limites do allauth (login, recuperação de senha) continuam na aplicação, com o IP lido de `X-Real-IP`.

Se a hospedagem mudar para VPS ou servidor do campus, o nginx passa a ser necessário (TLS com certificado wildcard por desafio DNS-01, `server_name .ifagenda.com.br`, `proxy_set_header Host $host`, `Upgrade`/`Connection` para WebSocket, sobrescrita de `X-Forwarded-For`/`X-Forwarded-Proto`, rate limit) e este documento precisa ser revisto.

## 10. Riscos

| Risco | Controle |
|---|---|
| Wildcard atende qualquer rótulo (`qualquercoisa.ifagenda.com.br`) | 404 para slug inexistente; resposta igual para "não existe" e "desativado" |
| Subdomain takeover (rótulo apontado para serviço de terceiros) | Nenhum registro DNS além do wildcard e do apex; nenhum serviço de terceiros sob o domínio |
| Certificado wildcard não emitido por proxy da Cloudflare | `_acme-challenge` sem proxy (seção 2) |
| `Host` reescrito pelo proxy | Teste da seção 3 antes de ir para produção |
| Esquecer `SESSION_COOKIE_DOMAIN` | Check de deploy |
