"""Perfis com que cada campus novo nasce, os mesmos que Salinas recebeu na instalação."""

from accounts import permissions

ADMINISTRATOR = 'ADMINISTRADOR'
TEACHER = 'DOCENTE'

INITIAL_ROLES = {
    ADMINISTRATOR: (
        'Administrador',
        permissions.ALL_PERMISSIONS - permissions.SUPERADMIN_RESERVED_PERMISSIONS - permissions.ACADEMIC_SCOPE_PERMISSIONS,
    ),
    TEACHER: ('Docente', frozenset({permissions.BOOKING_VIEW, permissions.BOOKING_REQUEST})),
}


def create_initial_roles():
    """Cria no campus corrente os perfis iniciais que faltam e devolve todos eles pelo código."""
    from accounts.models import Role

    roles = {}
    for code, (name, granted) in INITIAL_ROLES.items():
        role = Role.objects.filter(code=code).first()
        roles[code] = role or Role.objects.create_role(code=code, name=name, permissions=granted)
    return roles
