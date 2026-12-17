"""Itens do menu lateral; o primeiro liberado é a página aberta depois do login."""

from dataclasses import dataclass

from django.urls import reverse


@dataclass(frozen=True)
class MenuItem:
    """Item do menu; a primeira rota liberada é o link, e uma tupla de permissões exige todas."""

    label: str
    icon: str
    prefix: str
    routes: tuple

    def url_for(self, user):
        """URL da primeira rota liberada ao usuário, ou None quando nenhuma é."""
        for permission, url_name in self.routes:
            if all(user.has_perm(code) for code in (permission if isinstance(permission, tuple) else (permission,))):
                return reverse(url_name)
        return None


@dataclass(frozen=True)
class MenuGroup:
    """Grupo do menu sem permissão própria, visível quando algum item está liberado."""

    label: str
    icon: str
    items: tuple

    def entries_for(self, user):
        """Itens liberados ao usuário, como pares (item, url)."""
        return [(item, url) for item in self.items if (url := item.url_for(user))]

    def url_for(self, user):
        entries = self.entries_for(user)
        return entries[0][1] if entries else None


MENU = (
    MenuItem('Painel', 'layout-dashboard', 'panel', (('PAINEL.VISUALIZAR', 'panel'),)),
    MenuItem('Agenda', 'calendar-clock', 'agenda_', (('AGENDA.VISUALIZAR', 'agenda_grid'),)),
    MenuGroup('Gestão acadêmica', 'table', (
        MenuItem('Ensalamento', 'calendar-check', 'space_allocation_', (
            ('ENSALAMENTO.VISUALIZAR', 'space_allocation_grid'),
            ('ENSALAMENTO.IMPORTAR', 'space_allocation_import_list'),
        )),
        MenuItem('Semestres', 'calendar', 'semesters_', (('ENSALAMENTO.VISUALIZAR', 'semesters_list'),)),
        MenuItem('Espaços', 'door-open', 'spaces_', (('ESPACO.VISUALIZAR', 'spaces_list'),)),
        MenuItem('Cursos', 'book-open', 'courses_', (('CURSO.VISUALIZAR', 'courses_list'),)),
        MenuItem('Disciplinas', 'graduation-cap', 'subjects_', (('DISCIPLINA.VISUALIZAR', 'subjects_list'),)),
        MenuItem('Turmas', 'school', 'class_groups_', (('TURMA.VISUALIZAR', 'class_groups_list'),)),
    )),
    MenuGroup('Relatórios', 'chart-column', (
        MenuItem('Mapa de calor', 'grid-3x3', 'report_heatmap', ((('RELATORIO.VISUALIZAR', 'ENSALAMENTO.VISUALIZAR'), 'report_heatmap'),)),
        MenuItem('Solicitações', 'inbox', 'report_requests', ((('RELATORIO.VISUALIZAR', 'AGENDA.ANALISAR'), 'report_requests'),)),
    )),
    MenuItem('Notificações', 'bell', 'notice_', (('NOTIFICACAO.PUBLICAR', 'notice_list'),)),
    MenuGroup('Administração', 'lock', (
        MenuItem('Usuários', 'users', 'user_', (
            ('USUARIO.VISUALIZAR', 'user_list'),
            ('USUARIO.IMPORTAR', 'user_import_list'),
        )),
        MenuItem('Perfis e permissões', 'shield-check', 'role_', (('PERFIL.VISUALIZAR', 'role_list'),)),
        MenuItem('Auditoria', 'scroll-text', 'audit_', (('AUDITORIA.VISUALIZAR', 'audit_log_list'),)),
    )),
    MenuGroup('Configurações', 'wrench', (
        MenuItem('Gerais', 'list-checks', 'settings_general', (('CONFIGURACAO.EDITAR', 'settings_general'),)),
        MenuItem('Campus', 'school', 'tenant_identity', (('CONFIGURACAO.EDITAR', 'tenant_identity'),)),
    )),
)

ADMIN_GROUPS = ('Administração', 'Configurações')


PLATFORM_MENU = (
    MenuItem('Início', 'layout-dashboard', 'home', (('PLATAFORMA.ADMINISTRAR', 'home'),)),
    MenuItem('Campi', 'school', 'platform_tenant_', (('PLATAFORMA.ADMINISTRAR', 'platform_tenant_list'),)),
    MenuItem('Contas', 'users', 'platform_account_', (('PLATAFORMA.ADMINISTRAR', 'platform_account_list'),)),
    MenuItem('Auditoria', 'scroll-text', 'platform_audit', (('PLATAFORMA.ADMINISTRAR', 'platform_audit'),)),
    MenuItem('E-mail', 'mail', 'settings_email', (('PLATAFORMA.ADMINISTRAR', 'settings_email'),)),
)
"""Menu do painel da plataforma, no host `admin.`, onde as rotas dos campi não existem."""


def menu_for(user, menu=MENU):
    """Itens liberados ao usuário, como pares (item, url), na ordem do menu."""
    entries = []
    for item in menu:
        url = item.url_for(user)
        if url:
            entries.append((item, url))
    return entries


def admin_entries_for(user):
    """Itens dos grupos de administração e de configurações liberados ao usuário, como pares (item, url)."""
    return [
        entry for group in MENU if isinstance(group, MenuGroup) and group.label in ADMIN_GROUPS
        for entry in group.entries_for(user)
    ]


def first_url_for(user):
    """URL do primeiro item do menu liberado ao usuário, ou None."""
    entries = menu_for(user)
    return entries[0][1] if entries else None
