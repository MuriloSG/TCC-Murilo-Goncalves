"""Identidade do campus editada pelo administrador do campus."""

from django import forms

from tenancy.branding import LOGO_HELP, read_logo
from tenancy.models import Tenant


class TenantIdentityForm(forms.ModelForm):
    """Nome, sigla, remetente e logotipo; o endereço e a situação do campus não aparecem."""

    logo = forms.FileField(
        label='Logotipo', required=False, help_text=LOGO_HELP,
        widget=forms.ClearableFileInput(attrs={'accept': 'image/png'}),
    )
    remove_logo = forms.BooleanField(label='Voltar ao logotipo padrão do IFNMG', required=False)

    class Meta:
        model = Tenant
        fields = ['name', 'short_name', 'sender_name']
        labels = {'name': 'Nome do campus', 'short_name': 'Nome curto'}
        help_texts = {
            'name': 'Aparece no login, nos e-mails e na escolha do campus, como IFNMG Campus Salinas.',
            'short_name': 'Aparece no cabeçalho e no menu de troca de campus, como Salinas.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.logo_version:
            del self.fields['remove_logo']

    def clean_logo(self):
        uploaded = self.cleaned_data.get('logo')
        return read_logo(uploaded) if uploaded else None
