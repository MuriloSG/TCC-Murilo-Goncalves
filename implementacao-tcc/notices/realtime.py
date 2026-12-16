"""Aviso de mudança disparado no on_commit, ao grupo da conta no campus; falha do canal só vai ao log."""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from notices.consumers import CHANGED, CLOSED, group_name
from tenancy.context import require_tenant

logger = logging.getLogger(__name__)


def announce_change(recipients):
    """Agenda o aviso dos destinatários no campus corrente para depois da confirmação da transação."""
    user_ids = sorted({getattr(person, 'pk', person) for person in recipients})
    if user_ids:
        tenant_id = require_tenant().pk
        transaction.on_commit(lambda: send_change(tenant_id, user_ids))


def send_change(tenant_id, user_ids):
    try:
        layer = get_channel_layer()
        if layer is None:
            return
        for user_id in user_ids:
            async_to_sync(layer.group_send)(group_name(tenant_id, user_id), {'type': CHANGED})
    except Exception:
        logger.exception('Falha ao avisar as notificações dos usuários %s.', user_ids)


def close_connections(user_id, tenant_id=None):
    """Agenda o fechamento das conexões da conta no campus, o corrente se nenhum for dado, após a transação."""
    if tenant_id is None:
        tenant_id = require_tenant().pk
    transaction.on_commit(lambda: send_close(tenant_id, user_id))


def send_close(tenant_id, user_id):
    try:
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(group_name(tenant_id, user_id), {'type': CLOSED})
    except Exception:
        logger.exception('Falha ao encerrar as conexões do usuário %s.', user_id)
