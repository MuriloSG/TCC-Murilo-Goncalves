"""Canal de tempo real das notificações, por campus e conta; o evento só avisa a mudança, e a interface busca o conteúdo."""

from asgiref.sync import async_to_sync
from channels.generic.websocket import JsonWebsocketConsumer

from tenancy.context import tenant_context

CHANGED = 'notifications.changed'
CLOSED = 'notifications.closed'


def group_name(tenant_id, user_id):
    return f'notificacoes-{tenant_id}-{user_id}'


class NotificationsConsumer(JsonWebsocketConsumer):
    group = None

    def connect(self):
        """Aceita só a conta com vínculo ativo com o campus do host, e com ele como o campus ativo da conta."""
        user = self.scope.get('user')
        tenant = self.scope.get('tenant')
        if tenant is None or user is None or not user.is_authenticated or not user.is_active:
            self.close()
            return
        with tenant_context(tenant):
            membership = user.active_membership()
        if membership is None or user.active_tenant_id != tenant.pk:
            self.close()
            return
        self.group = group_name(tenant.pk, user.pk)
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        self.accept()

    def disconnect(self, code):
        if self.group:
            async_to_sync(self.channel_layer.group_discard)(self.group, self.channel_name)

    def notifications_changed(self, event):
        self.send_json({'evento': 'notificacoes'})

    def notifications_closed(self, event):
        """Encerra a conexão da conta desativada no campus, ou que trocou de campus, até recarregar a página."""
        self.close()
