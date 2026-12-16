from django import forms

from system_settings.models import CANCEL_DEADLINE_MAX_HOURS, Security


class SmtpForm(forms.Form):
    """Dados do servidor de e-mail; a senha nunca volta para a tela."""

    host = forms.CharField(label='Servidor', max_length=255, error_messages={'required': 'Informe o servidor de e-mail.'})
    port = forms.IntegerField(
        label='Porta',
        min_value=1,
        max_value=65535,
        error_messages={
            'required': 'Informe uma porta entre 1 e 65535.',
            'invalid': 'Informe uma porta entre 1 e 65535.',
            'min_value': 'Informe uma porta entre 1 e 65535.',
            'max_value': 'Informe uma porta entre 1 e 65535.',
        },
    )
    security = forms.ChoiceField(
        label='Segurança',
        choices=Security.choices,
        error_messages={'required': 'Escolha a segurança da conexão.', 'invalid_choice': 'Escolha a segurança da conexão.'},
    )
    username = forms.CharField(label='Usuário', max_length=255, required=False)
    password = forms.CharField(
        label='Senha',
        max_length=255,
        required=False,
        strip=False,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}),
    )
    from_email = forms.CharField(
        label='Remetente',
        max_length=255,
        help_text='Nome e e-mail, como IFAgenda <agenda@ifnmg.edu.br>.',
        error_messages={'required': 'Informe o remetente com um e-mail válido, como IFAgenda <agenda@ifnmg.edu.br>.'},
    )

    def __init__(self, *args, has_password=False, **kwargs):
        super().__init__(*args, **kwargs)
        password = self.fields['password']
        password.conditional = True
        if has_password:
            password.help_text = 'Deixe em branco para manter a senha gravada. Ao mudar servidor, porta, segurança ou usuário, informe a senha de novo.'
        else:
            password.help_text = 'Exigida quando há usuário.'


class SwitchField(forms.BooleanField):
    """Liga e desliga: o rótulo de cada estado aparece ao lado da chave."""

    def __init__(self, *, on_label='Ligado', off_label='Desligado', **kwargs):
        kwargs.setdefault('required', False)
        kwargs.setdefault('widget', forms.CheckboxInput(attrs={'role': 'switch'}))
        super().__init__(**kwargs)
        self.on_label, self.off_label = on_label, off_label


class GeneralSettingsForm(forms.Form):
    """Configurações gerais; cada regra nova entra como um campo aqui."""

    manual_approval = SwitchField(
        label='Aprovação manual das solicitações',
        on_label='Manual',
        off_label='Automática',
        help_text='Desligada, a solicitação com horário disponível é aprovada no envio, sem análise.',
    )
    cancel_deadline_hours = forms.IntegerField(
        label='Prazo para cancelar o agendamento',
        min_value=0,
        max_value=CANCEL_DEADLINE_MAX_HOURS,
        help_text='Horas antes do início até quando o agendamento aprovado pode ser cancelado. Com 0, vale até o início.',
        widget=forms.NumberInput(attrs={'class': 'input setting-number', 'inputmode': 'numeric'}),
        error_messages={
            'required': f'Informe um prazo entre 0 e {CANCEL_DEADLINE_MAX_HOURS} horas.',
            'invalid': f'Informe um prazo entre 0 e {CANCEL_DEADLINE_MAX_HOURS} horas.',
            'min_value': f'Informe um prazo entre 0 e {CANCEL_DEADLINE_MAX_HOURS} horas.',
            'max_value': f'Informe um prazo entre 0 e {CANCEL_DEADLINE_MAX_HOURS} horas.',
        },
    )
    audit_enabled = SwitchField(
        label='Registro de auditoria',
        on_label='Ativo',
        off_label='Desativado',
        help_text='Desativado, nenhuma ação do sistema é registrada na auditoria.',
    )
