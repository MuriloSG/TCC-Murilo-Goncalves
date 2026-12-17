# Documentação do IFAgenda

Sistema web de agendamento de espaços físicos dos campi do IFNMG, começando pelo Campus Salinas: ensalamento importado da planilha institucional, solicitações de uso eventual e calendário público, com um subdomínio e dados separados para cada campus. Django 5.2, PostgreSQL 17, Docker.

Os documentos descrevem o comportamento do código revisado em 17/12/2026, depois do multi-campus. Para subir o ambiente, comece pelo [`README.md`](../README.md) do projeto. O contexto do TCC está no [README do repositório](../../README.md).

## Sistema

- [Visão geral](sistema/visao-geral.md): finalidade, usuários, funcionalidades, tecnologias, entidades e limites.

## Arquitetura

- [Visão geral](arquitetura/visao-geral.md): processos, caminho da requisição, apps, extensão por registro, padrões, tempo real.
- [Estrutura do projeto](arquitetura/estrutura-do-projeto.md): diretórios, módulos de cada app, comandos de gerenciamento, `sources/`.
- [Motor de importação](arquitetura/motor-de-importacao.md): contrato, leitura, situações, transições, worker, prévia e confirmação.
- [Multi-campus](multi-tenancy/README.md): campus nos dados, filtro e contexto do campus, vínculos e autorização, troca de campus, administração do campus e da plataforma, domínios, segurança e isolamento, testes, plano por fases e ADRs.

## Funcionalidades

| Documento | Conteúdo |
|---|---|
| [Autenticação, usuários e perfis](funcionalidades/autenticacao-e-usuarios.md) | Login, troca de campus, recuperação de senha, usuários e vínculos com o campus, perfis, administradores, importação de usuários |
| [Ensalamento](funcionalidades/ensalamento.md) | Grade, cancelamento de ocorrência, recorrências, importação da planilha, espaços encontrados |
| [Espaços](funcionalidades/espacos.md) | Cadastro, nomes, situação, exclusão |
| [Cursos, disciplinas e turmas](funcionalidades/disciplinas-e-turmas.md) | Cadastros, escopo do docente e permissões de alcance, ofertas e vínculos |
| [Agenda](funcionalidades/agenda.md) | Solicitações, análise, alternativa, cancelamento, criação para outro usuário |
| [Calendário público](funcionalidades/calendario-publico.md) | Telas sem login, filtros, cache |
| [Painel e relatórios](funcionalidades/painel-e-relatorios.md) | Painel administrativo, mapa de calor, relatório de solicitações |
| [Central de ajuda](funcionalidades/central-de-ajuda.md) | Passos com capturas de cada funcionalidade, por permissão, e a geração das imagens |
| [Notificações](funcionalidades/notificacoes.md) | Sino, tempo real, publicação manual |
| [Auditoria](funcionalidades/auditoria.md) | O que é registrado, origem, consulta |
| [E-mails e servidor SMTP](funcionalidades/emails.md) | Outbox, worker, configuração do servidor |

## Regras

- [Regras de negócio](regras/regras-de-negocio.md): todas as regras confirmadas, com o local da implementação, e o que não está implementado.
- [Permissões](regras/permissoes.md): decisão por campus, catálogo, perfis iniciais, administrador do campus e da plataforma, verificações além da rota, menu.

## Desenvolvimento

- Ambiente local: [`README.md`](../README.md) do projeto (pré-requisitos, comandos, variáveis, dependências).
- [Testes](desenvolvimento/testes.md): como rodar, catálogo por app, testes transversais, regras para escrever testes.
- [Convenções](desenvolvimento/convencoes.md): idioma, documentação, controle de acesso, organização do código, testes, commits, texto e visual da interface, e os pontos a tocar em cada extensão.

## Operação

- [Configuração](operacao/configuracao.md): variáveis obrigatórias, configuração no banco, o que não está configurado.
- [Banco de dados](operacao/banco-de-dados.md): recursos do PostgreSQL usados, migrations, comandos de dados.
- [Requisitos de deploy e de e-mails](operacao/requisitos-de-deploy.md): o que a hospedagem precisa oferecer, o que é preciso para os e-mails saírem e a situação no Railway.
- [Deploy](operacao/deploy.md): o que existe, o que falta, passos depois de subir uma instância.
- [Implantação na Railway](operacao/railway.md): serviços, variáveis, domínio coringa, DNS, conferências, backup e o ensaio local de produção com HTTPS.

## Diagramas

- [Diagramas](diagramas/README.md): DER conceitual e DER físico no padrão do brModelo, com SVG e PNG, e as restrições do banco, inclusive as chaves compostas por campus.

## Decisões

- [Decisões técnicas](decisoes/README.md): as decisões que explicam a forma do sistema e o motivo registrado de cada uma.

## Outras fontes

| Fonte | Conteúdo |
|---|---|
| [Princípios do TCC](sistema/visao-geral.md#princípios-do-tcc) | Princípios e requisitos não funcionais extraídos do TCC |
| `sources/TCC_REVISADO (1).pdf` | Texto do TCC, fonte do escopo |
| [`TCC/main.tex`](../../TCC/main.tex) | Versão atual do texto do TCC, em LaTeX; o PDF é gerado na compilação e não fica no repositório |
| [README do repositório](../../README.md) | Contexto do trabalho, autoria e compilação do texto |
