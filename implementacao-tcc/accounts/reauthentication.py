"""Login recente, exigido nas ações de escrita do painel da plataforma."""

import time

AUTHENTICATED_AT = 'autenticado_em'
RECENT_LOGIN_SECONDS = 15 * 60


def mark_authenticated(request):
    """Guarda na sessão a hora em que a conta confirmou a senha, no login ou na reautenticação."""
    request.session[AUTHENTICATED_AT] = int(time.time())


def recently_authenticated(request):
    """Diz se a senha foi confirmada nos últimos `RECENT_LOGIN_SECONDS` segundos."""
    return time.time() - request.session.get(AUTHENTICATED_AT, 0) <= RECENT_LOGIN_SECONDS
