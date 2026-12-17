COMPOSE = docker compose
MANAGE = $(COMPOSE) run --rm web python manage.py
HOMOLOG = docker compose -p ifagenda-homolog --env-file homolog/.env -f compose.yaml -f compose.homolog.yaml

.DEFAULT_GOAL := help

LOCAL_IP = $(shell ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || hostname -I 2>/dev/null | awk '{print $$1}')

.PHONY: help up dev-network down logs migrate makemigrations test coverage shell manage css npm psql reset-db mark-local-db clear-data delete-users set-passwords er-diagram er-images space-template homolog-up homolog-down homolog-logs homolog-manage homolog-check homolog-ca homolog-backup homolog-restore

help: ## Lista os comandos disponíveis
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  %-16s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

up: ## Sobe o ambiente em segundo plano, reconstruindo as imagens e reinstalando as dependências de Node.js se necessário
	$(COMPOSE) up -d --build --renew-anon-volumes

dev-network: ## Sobe o ambiente aceitando acessos de outros aparelhos da rede local (ex.: o celular no mesmo Wi-Fi)
	@test -n "$(LOCAL_IP)" || { echo "Não foi possível descobrir o IPv4 da rede local. Informe-o: make dev-network LOCAL_IP=192.168.0.10"; exit 1; }
	DJANGO_ALLOWED_HOSTS=".localhost,127.0.0.1,$(LOCAL_IP)" DJANGO_SITE_URL="http://$(LOCAL_IP):8000" DJANGO_DEFAULT_TENANT=salinas $(COMPOSE) up -d --build --renew-anon-volumes
	@echo
	@echo "Aplicação disponível na rede local na porta 8000:"
	@echo "  neste computador: http://salinas.localhost:8000/"
	@echo "  no celular:       http://$(LOCAL_IP):8000/ (Campus Salinas)"
	@echo
	@echo "Acompanhe os logs com make logs e pare o ambiente com make down."

down: ## Para e remove os containers (os dados do banco são mantidos)
	$(COMPOSE) down

logs: ## Acompanha os logs dos containers
	$(COMPOSE) logs -f

migrate: ## Aplica as migrations pendentes
	$(MANAGE) migrate

makemigrations: ## Gera migrations a partir das alterações nos models
	$(MANAGE) makemigrations

test: ## Executa a suíte de testes
	$(MANAGE) test

coverage: ## Executa a suíte de testes medindo a cobertura de comandos e desvios
	$(COMPOSE) run --rm web sh -c "pip install -q --disable-pip-version-check --no-warn-script-location coverage && python -m coverage run --branch --source=. --omit='*/migrations/*,*/tests/*,manage.py' manage.py test && python -m coverage report"

shell: ## Abre o shell do Django
	$(MANAGE) shell

manage: ## Executa um comando do manage.py (ex.: make manage cmd="showmigrations")
	$(MANAGE) $(cmd)

css: ## Gera o CSS minificado da interface em ui/static/ui/css/app.css
	$(COMPOSE) run --rm tailwind npx @tailwindcss/cli -i ui/styles/app.css -o ui/static/ui/css/app.css --minify

er-diagram: ## Gera os DERs conceitual e físico (.dot) e as restrições em docs/diagramas
	$(MANAGE) export_er_diagram

er-images: ## Exporta os DERs (.dot) de docs/diagramas para SVG, PNG e PDF
	$(COMPOSE) run --rm --build diagrams sh -c 'for f in docs/diagramas/*.dot; do dot -Tsvg "$$f" -o "$${f%.dot}.svg" && dot -Tpng -Gdpi=150 "$$f" -o "$${f%.dot}.png" && dot -Tpdf "$$f" -o "$${f%.dot}.pdf" || exit 1; done'

space-template: ## Gera o modelo em branco da planilha de ensalamento em schedule/files a partir da planilha sugerida
	$(MANAGE) build_space_allocation_template

npm: ## Executa um comando do npm no container tailwind (ex.: make npm cmd="install --save-exact pacote@1.0.0")
	$(COMPOSE) run --rm tailwind npm $(cmd)

psql: ## Abre o psql no banco de dados do container db
	$(COMPOSE) up -d --wait db
	$(COMPOSE) exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

reset-db: ## ATENÇÃO: para os containers e apaga todos os dados do banco
	$(COMPOSE) down -v

mark-local-db: ## Marca o banco do container db como banco local, condição dos comandos destrutivos
	$(COMPOSE) up -d --wait db
	$(COMPOSE) exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "ALTER DATABASE \"$$POSTGRES_DB\" SET ifagenda.environment = '"'"'local'"'"'"'

clear-data: ## ATENÇÃO: apaga todos os dados do banco, mantendo apenas os usuários, perfis e permissões
	$(MANAGE) clear_data

delete-users: ## ATENÇÃO: exclui os usuários que não são superadmin e os vínculos deles, mantendo perfis e superadmins
	$(MANAGE) delete_users

set-passwords: ## Define a senha padrão de desenvolvimento para todos os usuários
	$(MANAGE) set_passwords

homolog/.env:
	@printf '%s\n' \
		"POSTGRES_PASSWORD=$$(openssl rand -hex 24)" \
		"REDIS_PASSWORD=$$(openssl rand -hex 24)" \
		"DJANGO_SECRET_KEY=$$(openssl rand -hex 40)" \
		"DJANGO_CREDENTIALS_KEY=$$(openssl rand -hex 40)" \
		"DJANGO_DEBUG=0" \
		"DJANGO_ALLOWED_HOSTS=.ifagenda.test" \
		"DJANGO_TENANT_BASE_DOMAIN=ifagenda.test" \
		"DJANGO_SESSION_COOKIE_DOMAIN=.ifagenda.test" \
		"DJANGO_SITE_URL=https://salinas.ifagenda.test:8443" > $@
	@echo "Segredos do ensaio gerados em $@."

homolog-up: homolog/.env ## Sobe o ensaio local de produção (HTTPS e coringa em *.ifagenda.test:8443), separado do desenvolvimento
	$(HOMOLOG) build web
	$(HOMOLOG) up -d --wait db redis
	$(HOMOLOG) run --rm web python manage.py migrate
	$(HOMOLOG) up -d --no-build web worker import_worker caddy
	@echo
	@echo "Ensaio no ar. Uma vez, adicione ao /etc/hosts (precisa de sudo):"
	@echo "  127.0.0.1 ifagenda.test admin.ifagenda.test salinas.ifagenda.test januaria.ifagenda.test"
	@echo "Endereços: https://ifagenda.test:8443/, https://salinas.ifagenda.test:8443/ e https://admin.ifagenda.test:8443/"
	@echo "Primeiro acesso: make homolog-manage cmd=create_superadmin. Certificado: make homolog-ca."

homolog-down: ## Para o ensaio local de produção (os dados dele são mantidos)
	$(HOMOLOG) down

homolog-logs: ## Acompanha os logs do ensaio local de produção
	$(HOMOLOG) logs -f

homolog-manage: ## Executa um comando do manage.py no ensaio (ex.: make homolog-manage cmd="create_tenant --help")
	$(HOMOLOG) run --rm web python manage.py $(cmd)

homolog-check: ## Roda o check --deploy com a configuração do ensaio
	$(HOMOLOG) run --rm web python manage.py check --deploy

homolog-backup: ## Gera em homolog/backups/ a cópia do banco do ensaio no formato do pg_dump, como na produção
	@mkdir -p homolog/backups
	$(HOMOLOG) exec -T db sh -c 'pg_dump -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --format=custom' > homolog/backups/ifagenda-$$(date +%Y%m%d-%H%M%S).dump
	@ls -t homolog/backups/*.dump | head -1

homolog-restore: ## Restaura no banco do ensaio uma cópia (ex.: make homolog-restore arq=homolog/backups/ifagenda-20261216-120000.dump)
	@test -f "$(arq)" || { echo "Informe a cópia: make homolog-restore arq=homolog/backups/<arquivo>.dump"; exit 1; }
	$(HOMOLOG) stop web worker import_worker
	$(HOMOLOG) exec -T db sh -c 'pg_restore -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --clean --if-exists --no-owner --single-transaction' < $(arq)
	$(HOMOLOG) start web worker import_worker

homolog-ca: ## Copia para homolog/raiz-caddy.crt o certificado raiz do ensaio, para confiar nele no navegador
	$(HOMOLOG) cp caddy:/data/caddy/pki/authorities/local/root.crt homolog/raiz-caddy.crt
	@echo "Abra homolog/raiz-caddy.crt no Acesso às Chaves e marque como confiável, ou aceite o aviso do navegador."
