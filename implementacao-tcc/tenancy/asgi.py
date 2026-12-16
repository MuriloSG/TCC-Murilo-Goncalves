"""Campus da conexão WebSocket, pelo host do handshake, como o `TenantMiddleware` faz no HTTP."""

from channels.db import database_sync_to_async
from channels.security.websocket import WebsocketDenier

from tenancy.hosts import resolve_tenant


def scope_host(scope):
    for name, value in scope.get('headers', []):
        if name == b'host':
            return value.decode('latin1')
    return ''


class TenantScopeMiddleware:
    """Grava o campus do host em `scope['tenant']`; host sem campus ativo tem o handshake recusado.

    O campus vem sempre do host, como no HTTP; o consumidor abre o `tenant_context` dele.
    """

    def __init__(self, application):
        self.application = application

    async def __call__(self, scope, receive, send):
        host = scope_host(scope)
        tenant = await database_sync_to_async(resolve_tenant)(host) if host else None
        if tenant is None:
            return await WebsocketDenier()(scope, receive, send)
        return await self.application(dict(scope, tenant=tenant), receive, send)
