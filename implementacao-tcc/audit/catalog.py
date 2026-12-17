"""Catálogo de ações, módulos e origens; `resource` aparece como "módulo" porque "recurso" designa o espaço."""

LOGIN = 'LOGIN'
LOGIN_REFUSED = 'LOGIN_RECUSADO'
LOGOUT = 'SAIDA'
PASSWORD_REQUESTED = 'SENHA_SOLICITADA'
PASSWORD_RESET = 'SENHA_REDEFINIDA'
PASSWORD_CHANGED = 'SENHA_ALTERADA'
ACCESS = 'ACESSO'
CREATE = 'CRIAR'
UPDATE = 'ALTERAR'
DELETE = 'EXCLUIR'
ACTIVATE = 'ATIVAR'
DEACTIVATE = 'DESATIVAR'
IMPORT = 'IMPORTAR'
DISCARD = 'DESCARTAR'
EXPORT = 'EXPORTAR'
PUBLISH = 'PUBLICAR'
SEND = 'ENVIAR'
FAIL = 'FALHAR'
IMPORT_FAIL = 'FALHAR_PROCESSAMENTO'
APPROVE = 'APROVAR'
REJECT = 'REJEITAR'
SUGGEST = 'SUGERIR'
ACCEPT = 'ACEITAR'
DECLINE = 'RECUSAR'
CANCEL = 'CANCELAR'
WITHDRAW = 'DESISTIR'
SWITCH_TENANT = 'TROCAR_CAMPUS'

ACTION_LABELS = {
    LOGIN: 'Entrada',
    LOGIN_REFUSED: 'Entrada recusada',
    LOGOUT: 'Saída',
    PASSWORD_REQUESTED: 'Recuperação de senha solicitada',
    PASSWORD_RESET: 'Senha redefinida',
    PASSWORD_CHANGED: 'Senha alterada',
    ACCESS: 'Acesso',
    CREATE: 'Cadastro',
    UPDATE: 'Alteração',
    DELETE: 'Exclusão',
    ACTIVATE: 'Reativação',
    DEACTIVATE: 'Desativação',
    IMPORT: 'Importação',
    DISCARD: 'Descarte',
    EXPORT: 'Exportação',
    PUBLISH: 'Publicação',
    SEND: 'Envio',
    FAIL: 'Falha no envio',
    IMPORT_FAIL: 'Falha no processamento',
    APPROVE: 'Aprovação',
    REJECT: 'Rejeição',
    SUGGEST: 'Sugestão de alternativa',
    ACCEPT: 'Aceite da alternativa',
    DECLINE: 'Recusa da alternativa',
    CANCEL: 'Cancelamento',
    WITHDRAW: 'Desistência',
    SWITCH_TENANT: 'Troca de campus',
}

AUTHENTICATION = 'AUTENTICACAO'
USER = 'USUARIO'
ROLE = 'PERFIL'
USER_IMPORT = 'IMPORTACAO_USUARIO'
SPACE_ALLOCATION_IMPORT = 'IMPORTACAO_ENSALAMENTO'
EMAIL = 'EMAIL'
AUDIT = 'AUDITORIA'
NOTICE = 'NOTIFICACAO'
SPACE = 'ESPACO'
BOOKING_REQUEST = 'SOLICITACAO_AGENDAMENTO'
BOOKING = 'AGENDAMENTO'
SPACE_ALLOCATION_EXCEPTION = 'EXCECAO_ENSALAMENTO'
SPACE_ALLOCATION = 'ENSALAMENTO'
SEMESTER = 'SEMESTRE'
COURSE = 'CURSO'
SUBJECT = 'DISCIPLINA'
CLASS_GROUP = 'TURMA'
SETTINGS = 'CONFIGURACAO'
TENANT = 'CAMPUS'

RESOURCE_LABELS = {
    AUTHENTICATION: 'Autenticação',
    USER: 'Usuários',
    ROLE: 'Perfis',
    USER_IMPORT: 'Importações de usuários',
    SPACE_ALLOCATION_IMPORT: 'Importações de ensalamento',
    EMAIL: 'E-mails',
    AUDIT: 'Auditoria',
    NOTICE: 'Notificações',
    SPACE: 'Espaços',
    BOOKING_REQUEST: 'Solicitações de agendamento',
    BOOKING: 'Agendamentos',
    SPACE_ALLOCATION_EXCEPTION: 'Exceções do ensalamento',
    SPACE_ALLOCATION: 'Ensalamento',
    SEMESTER: 'Semestres',
    COURSE: 'Cursos',
    SUBJECT: 'Disciplinas',
    CLASS_GROUP: 'Turmas',
    SETTINGS: 'Configurações',
    TENANT: 'Campus',
}

INTERFACE = 'INTERFACE'
SYSTEM = 'SISTEMA'
IMPORTED = 'IMPORTACAO'
PLATFORM = 'PLATAFORMA'

ORIGIN_LABELS = {
    INTERFACE: 'Interface',
    PLATFORM: 'Painel da plataforma',
    SYSTEM: 'Sistema',
    IMPORTED: 'Importação',
}

FIELD_LABELS = {
    'name': 'Nome',
    'campus': 'Campus',
    'email': 'E-mail',
    'role': 'Perfil',
    'code': 'Código',
    'description': 'Descrição',
    'permissions': 'Permissões',
    'superadmin': 'Superadmin',
    'initial_access': 'Acesso inicial',
    'arquivo': 'Arquivo',
    'linhas': 'Linhas',
    'situacao': 'Situação',
    'cadastrados': 'Cadastrados',
    'atualizados': 'Atualizados',
    'sem_alteracao': 'Sem alteração',
    'com_erro': 'Linhas com erro',
    'semestre': 'Semestre',
    'inicio': 'Início do semestre',
    'fim': 'Fim do semestre',
    'inicio_anterior': 'Início anterior',
    'fim_anterior': 'Fim anterior',
    'rota': 'Rota',
    'caminho': 'Caminho',
    'tipo': 'Tipo',
    'referencia': 'Referência',
    'titulo': 'Título',
    'destino': 'Destino',
    'destinatarios': 'Destinatários',
    'outros_nomes': 'Outros nomes',
    'origem': 'Origem',
    'importacao': 'Importação',
    'decidido_por': 'Decidido por',
    'nome_encontrado': 'Nome encontrado',
    'decisao': 'Decisão',
    'espaco': 'Espaço',
    'espacos_cadastrados': 'Espaços cadastrados',
    'outros_nomes_associados': 'Outros nomes associados',
    'espacos_reativados': 'Espaços reativados',
    'data': 'Data',
    'horario': 'Horário',
    'motivo': 'Motivo',
    'espaco_sugerido': 'Espaço sugerido',
    'data_sugerida': 'Data sugerida',
    'horario_sugerido': 'Horário sugerido',
    'mensagem': 'Mensagem',
    'solicitacao': 'Solicitação',
    'alocacao': 'Alocação',
    'disciplina': 'Disciplina',
    'turma': 'Turma',
    'docentes': 'Docentes',
    'dia': 'Dia da semana',
    'vigente_desde': 'Vigente desde',
    'vigente_ate': 'Vigente até',
    'a_partir_de': 'A partir de',
    'nova_alocacao': 'Nova alocação',
    'excecoes_transferidas': 'Exceções transferidas',
    'outras_alocacoes': 'Outras alocações da aula',
    'aulas_encerradas': 'Aulas encerradas',
    'curso': 'Curso',
    'etapa': 'Etapa de ensino',
    'rotulo': 'Rótulo',
    'servidor': 'Servidor',
    'porta': 'Porta',
    'seguranca': 'Segurança',
    'usuario': 'Usuário',
    'remetente': 'Remetente',
    'credencial': 'Senha do servidor',
}


def choices(labels):
    """Pares de código e rótulo, na ordem do catálogo, para os filtros da consulta."""
    return list(labels.items())


def label(labels, code):
    return labels.get(code, code)
