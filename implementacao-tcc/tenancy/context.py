"""Campus corrente e acesso de plataforma, guardados em `ContextVar`.

O `ContextVar`, e não `threading.local`, porque o Daphne atende várias requisições na mesma thread: cada
tarefa do asyncio recebe uma cópia do contexto, e o Django preserva o valor ao passar por `sync_to_async`.
Os blocos sempre restauram o valor anterior, inclusive quando o código lança exceção, para que o campus de
uma requisição ou de um item de fila nunca passe para o próximo.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar

from tenancy.exceptions import TenantContextMissing

logger = logging.getLogger(__name__)

_tenant = ContextVar('tenancy_tenant', default=None)
_platform_reason = ContextVar('tenancy_platform_reason', default=None)


def current_tenant():
    """Campus corrente, ou `None` fora de qualquer `tenant_context`."""
    return _tenant.get()


def require_tenant():
    """Campus corrente; sem campus, `TenantContextMissing`."""
    tenant = _tenant.get()
    if tenant is None:
        raise TenantContextMissing()
    return tenant


def platform_scope_reason():
    """Motivo do `platform_scope` aberto, ou `None` fora dele."""
    return _platform_reason.get()


@contextmanager
def tenant_context(tenant):
    """Executa o bloco dentro do campus; aninhável, restaura o campus anterior ao sair."""
    if tenant is None or tenant.pk is None:
        raise TenantContextMissing('tenant_context exige um campus gravado.')
    token = _tenant.set(tenant)
    try:
        yield tenant
    finally:
        _tenant.reset(token)


@contextmanager
def without_tenant():
    """Executa o bloco sem campus, como os testes que conferem a recusa fora de campus."""
    token = _tenant.set(None)
    try:
        yield
    finally:
        _tenant.reset(token)


@contextmanager
def platform_scope(reason):
    """Libera `Model.all_tenants`, o acesso sem filtro de campus, só com um motivo, registrado no log.

    O registro é de nível DEBUG porque os workers abrem o bloco a cada leitura da fila.
    """
    reason = (reason or '').strip()
    if not reason:
        raise ValueError('platform_scope exige o motivo do acesso a todos os campi.')
    logger.debug('PLATFORM SCOPE %s', reason)
    token = _platform_reason.set(reason)
    try:
        yield
    finally:
        _platform_reason.reset(token)
