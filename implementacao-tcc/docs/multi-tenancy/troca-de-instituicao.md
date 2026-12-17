# Troca de instituição

## 1. Requisitos

- Quem tem vínculo ativo com mais de um campus escolhe em qual quer trabalhar.
- A lista mostra **só** os campi com vínculo ativo (e campus ativo).
- Com um vínculo só, a escolha é automática e a opção some.
- A escolha nunca é confiada ao navegador: o backend valida o vínculo em toda requisição.

## 2. Abordagens

### Abordagem A: subdomínio por campus

O campus é o host (`salinas.ifagenda.com.br`). Trocar de campus é ir para outro host.

| Vantagens | Desvantagens |
|---|---|
| O campus está na URL: links, favoritos, e-mails e o ICS público identificam o campus sem estado | Exige DNS e certificado wildcard (feito uma vez) |
| Duas abas em campi diferentes funcionam ao mesmo tempo, sem interferência | Login compartilhado entre campi exige cookie no domínio-pai ou um passo de troca de sessão |
| Cache, WebSocket e auditoria recebem o campus do host, sem ler sessão | Domínio próprio de um campus no futuro não compartilha cookie com os demais |
| Uma sessão adulterada não muda o campus: o host manda | — |
| Calendário público de cada campus tem endereço próprio, sem login | — |
| Cookies host-only (CSRF) isolam formulários entre campi | — |

### Abordagem B: domínio central e campus na sessão

Tudo em `app.ifagenda.com.br`; o campus ativo fica em `request.session['tenant_id']`.

| Vantagens | Desvantagens |
|---|---|
| Sem wildcard; um certificado | O campus não está na URL: um link copiado de Salinas abre no campus ativo de quem clica (ID de outro campus → 404 confuso; ou, pior, nome igual em outro campus) |
| Login único trivial | Duas abas compartilham a sessão: trocar o campus numa aba muda a outra no meio de um formulário, com risco de gravar no campus errado |
| — | Calendário público e ICS precisam do campus em parâmetro; e-mails idem |
| — | A sessão vira autoridade de isolamento: qualquer falha na troca (ou fixação de sessão) muda o campus de todas as requisições |
| — | Cache e WebSocket precisam ler a sessão para saber o campus |

### Recomendação: Abordagem A

O problema das duas abas na Abordagem B é um risco de **gravação no campus errado** difícil de evitar, e o pedido já prevê subdomínios. Na Abordagem A o host é a única fonte do campus, e a sessão só guarda a identidade do usuário (ADR-05).

## 3. Sessão entre subdomínios

Para que uma conta só baste para todos os campi sem novo login, propõe-se:

| Configuração | Valor | Motivo |
|---|---|---|
| `SESSION_COOKIE_DOMAIN` | `.ifagenda.com.br` | A mesma sessão vale em todos os subdomínios da plataforma |
| `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_HTTPONLY` | `True` (já é o padrão do projeto em produção) | — |
| `SESSION_COOKIE_SAMESITE` | `Lax` (padrão) | Subdomínios do mesmo domínio registrável são "same-site" |
| `CSRF_COOKIE_DOMAIN` | **não definido** (host-only) | O token CSRF de um campus não vale em outro. A documentação do Django avisa que compartilhar o cookie de CSRF não protege contra ataques entre subdomínios |
| `CSRF_TRUSTED_ORIGINS` | `https://*.ifagenda.com.br` | Necessário para HTTPS com `Origin` de subdomínio |

O que a sessão guarda: só o que já guarda hoje (usuário, hash de autenticação com `session_epoch`, mensagens) e, opcionalmente, `last_tenant_slug` para o redirecionamento depois do login no apex. **O campus da requisição nunca é lido da sessão.**

Riscos do cookie compartilhado e controles:

| Risco | Controle |
|---|---|
| Um subdomínio comprometido lê/define o cookie de sessão dos outros | Todos os subdomínios são servidos pela mesma aplicação; nenhum outro serviço pode ser publicado sob `*.ifagenda.com.br` (regra de operação). Slugs reservados impedem `mail.`, `www.` etc. virarem campus |
| Sessão de administrador da plataforma válida nos campi | A sessão vale, mas o administrador da plataforma não tem poder implícito nos campi ([usuários](usuarios-e-autorizacao.md#3-papéis-e-privilégios)). O painel global exige login recente (reautenticação há menos de 15 min) para ações sensíveis |
| Fixação de sessão | O allauth/Django já trocam a chave da sessão no login (`cycle_key`) |
| Mudar `SESSION_COOKIE_DOMAIN` em produção | A documentação do Django avisa que cookies antigos continuam no domínio anterior; na implantação, invalidar as sessões (limpar a tabela de sessões) e comunicar novo login |

Alternativa registrada (ADR-05) para quando houver domínio próprio de campus: cookie host-only em cada domínio e **token de troca** de uso único (assinado, válido por 60 s, ligado ao usuário e ao campus de destino, guardado no cache para não ser reutilizado), trocado por uma sessão nova no domínio de destino.

## 4. Fluxo

```text
1. Usuário autenticado em qualquer host.
2. O sistema lê Membership.of_user(user).active() com tenant ativo.
3. 0 vínculos  → página "Sem acesso a nenhum campus".
   1 vínculo   → redireciona para https://<slug>.<base>/ (ou fica, se já estiver nele).
   2+ vínculos → seletor (apex) ou menu "Trocar campus" (no campus).
4. O usuário escolhe um campus (POST /trocar-campus/ com o slug).
5. O backend recarrega o vínculo (user, tenant do slug) ativo e com tenant ativo; senão 403.
6. Registra AuditLog TROCA_CAMPUS (de → para).
7. Redireciona (303) para https://<slug>.<base>/ ou para o caminho seguro informado (só caminhos relativos, validados por url_has_allowed_host_and_scheme).
8. Na nova requisição, o TenantMiddleware resolve o campus pelo host.
9. O MembershipMiddleware valida de novo o vínculo (o passo 5 não é confiado).
10. Todas as consultas seguem o tenant do host.
```

Notas:

- O passo 9 é o que garante a segurança; os passos 4–7 são conveniência. Digitar `montesclaros.ifagenda.com.br` diretamente produz o mesmo resultado que a troca pelo menu: com vínculo, entra; sem vínculo, página "sem acesso".
- A troca **não** carrega o caminho atual para o outro campus por padrão (o objeto da página atual não existe no outro campus); vai para a página inicial do destino.
- O POST de troca é protegido por CSRF no host de origem; o redirecionamento é para um host montado pelo servidor a partir do slug validado, nunca para uma URL vinda do formulário.
- Menu: o seletor aparece no cabeçalho (componente de `ui/`) só quando há 2+ vínculos ativos; mostra o campus atual destacado.
- Implementado na F6: o menu do usuário e a página do domínio base levam à confirmação no endereço do campus de destino (seção 5.1), em vez de um POST no campus de origem.

## 5. Persistência do campus ativo

| Onde | Guarda | É autoridade? |
|---|---|---|
| Host da requisição | Campus da requisição | **Sim** (único) |
| `ContextVar` | Campus durante a requisição | Derivado do host |
| `request.membership` | Vínculo carregado | Derivado do host + usuário |
| `User.active_tenant` | Campus que a conta opera agora, em todos os aparelhos | Não escolhe o campus da requisição; só bloqueia a requisição de outro campus até a troca |
| Sessão (`last_tenant_slug`) | Último campus usado | Não; só sugere o destino depois do login no apex |
| Cookie/parâmetro/`tenant_id` em formulário | — | Não aceitos |

### 5.1 Um campus por vez (decidido em 16/12/2026, antes da F4)

A conta opera um campus por vez, para que a mesma pessoa não trabalhe em Salinas numa aba e em outro campus em outra. O campus ativo fica na conta (`User.active_tenant`), e não na sessão, para valer em todos os aparelhos.

- O `ActiveTenantMiddleware`, depois da autenticação e antes do `PermissionMiddleware`, compara o campus ativo com o do host. Na divergência, a requisição não chega à view: vai para a confirmação `/campus/trocar/`, com a página pedida em `next` (no GET) ou a página atual do htmx (`HX-Redirect`). O POST da outra aba também é desviado, sem efeito.
- A troca só acontece no POST da confirmação, que registra `TROCAR_CAMPUS` na auditoria (de → para) e volta à página pedida, se ela for do mesmo endereço. A confirmação oferece também o link de volta ao campus ativo.
- Na primeira requisição sem campus ativo, o campus do host vira o ativo. Entrar pelo login de um campus também o torna o ativo: entrar é escolher o campus.
- Passam sem a troca a própria confirmação, a saída e o calendário público.
- Até a F4, a troca aceita qualquer campus ativo; a F4 passa a exigir o vínculo com o campus de destino antes de mostrar a confirmação (sem vínculo, "sem acesso").
- A conexão WebSocket das notificações não passa pelo middleware: desde a F5, o consumidor confere o vínculo e o campus ativo no handshake, e a troca de campus encerra a conexão do campus anterior.

## 6. Casos de borda

| Caso | Comportamento |
|---|---|
| Vínculo desativado enquanto o usuário está no campus | A próxima requisição cai na página "sem acesso"; o WebSocket do campus é fechado (`close_connections` por tenant) |
| Campus desativado | Host responde 404 para todos, inclusive vínculos ativos; administradores da plataforma veem o campus no painel global |
| Usuário sem vínculo acessa o host do campus | Calendário público e login funcionam; o restante mostra "sem acesso" |
| Formulário aberto em Salinas enviado depois de trocar para Montes Claros em outra aba | O POST vai para `salinas.`; o campus é Salinas; não há mistura |
| Link de e-mail de Montes Claros aberto por quem está logado só em Salinas | Abre `montesclaros.`; sem vínculo, "sem acesso" |
| `next=` apontando para outro campus | Aceito só se o host pertencer à plataforma (`url_has_allowed_host_and_scheme` com os hosts do usuário); caso contrário, página inicial |
