"""Formulários do painel da plataforma; as regras ficam nas operações dos models e no provisionamento."""

from django import forms

from tenancy.models import Tenant

PLATFORM_EVENTS = 'plataforma'


class TenantCreateForm(forms.Form):
    name = forms.CharField(label='Nome', max_length=150, help_text='Como "IFNMG Campus Salinas".')
    short_name = forms.CharField(label='Nome curto', max_length=30, help_text='Aparece no menu, como "Salinas".')
    slug = forms.CharField(
        label='Endereço', max_length=40,
        help_text='Subdomínio do campus: letras minúsculas, números e hífen, como "salinas".',
    )
    admin_email = forms.EmailField(label='E-mail do administrador do campus')
    admin_name = forms.CharField(
        label='Nome do administrador', max_length=150, required=False,
        help_text='Só para quem ainda não tem conta; a conta nova recebe o e-mail para definir a senha.',
    )


class TenantEditForm(forms.ModelForm):
    class Meta:
        model = Tenant
        fields = ['name', 'short_name', 'sender_name']
        labels = {'short_name': 'Nome curto'}


class TenantAdminForm(forms.Form):
    email = forms.EmailField(label='E-mail')
    name = forms.CharField(
        label='Nome', max_length=150, required=False,
        help_text='Só para quem ainda não tem conta.',
    )


class AccountSearchForm(forms.Form):
    busca = forms.CharField(
        label='Nome ou e-mail', required=False,
        widget=forms.TextInput(attrs={'type': 'search', 'class': 'input', 'placeholder': 'Buscar conta'}),
    )

    def term(self):
        return self.cleaned_data.get('busca', '').strip() if self.is_valid() else ''


class PlatformAuditFilterForm(forms.Form):
    campus = forms.ChoiceField(label='Campus', required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['campus'].choices = [
            ('', 'Todos'), (PLATFORM_EVENTS, 'Só a plataforma'),
            *Tenant.objects.order_by('name').values_list('slug', 'name'),
        ]

    def selected_campus(self):
        return self.cleaned_data.get('campus', '') if self.is_valid() else ''


class ReauthenticateForm(forms.Form):
    password = forms.CharField(label='Senha', widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_password(self):
        password = self.cleaned_data['password']
        if not self.user.check_password(password):
            raise forms.ValidationError('Senha incorreta.', code='invalid')
        return password
