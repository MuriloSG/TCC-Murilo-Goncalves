
from allauth.account import views as allauth_views
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import DetailView, FormView, ListView, TemplateView

from audit import catalog
from audit.models import AuditLog
from imports.views import (
    ImportConfirmView,
    ImportDetailView,
    ImportDeleteView,
    ImportDiscardView,
    ImportListView,
    ImportScreens,
    ImportStatusView,
    ImportTemplateView,
    ImportUploadView,
)
from ui.navigation import first_url_for
from ui.pagination import paginate
from ui.views import ModalView

from accounts import permissions
from accounts.forms import (
    ProfileForm,
    ProfilePasswordForm,
    RoleCreateForm,
    RolePermissionsForm,
    RoleUpdateForm,
    UserCreateForm,
    UserFilterForm,
    UserRoleForm,
    UserUpdateForm,
)
from accounts.imports import UserImport, concluded_message
from accounts.models import Role, User
from accounts.utils import add_operation_error

class LogoutView(allauth_views.LogoutView):
    """Saída com a confirmação em modal quando pedida pelo htmx."""

    modal_template_name = 'account/logout_modal.html'

    def get_template_names(self):
        if self.request.htmx:
            return [self.modal_template_name]
        return super().get_template_names()


class HomeView(TemplateView):
    """Abre o primeiro módulo liberado ao usuário ou o aviso de acesso restrito."""

    template_name = 'accounts/without_modules.html'

    def get(self, request, *args, **kwargs):
        url = first_url_for(request.user)
        if url:
            return redirect(url)
        return super().get(request, *args, **kwargs)


class OperationFormView(ModalView, FormView):
    """Formulário em modal que executa uma operação do model e mostra as recusas como erros."""

    model = None
    target = None
    title = ''
    submit_label = 'Salvar'

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        if 'pk' in kwargs:
            self.target = get_object_or_404(self.get_target_queryset(), pk=kwargs['pk'])

    def get_target_queryset(self):
        """Registros entre os quais o alvo da rota é procurado; fora deles, a resposta é 404."""
        return self.model._default_manager.all()

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            title=self.title, submit_label=self.submit_label, target=self.target, **kwargs,
        )

    def form_valid(self, form):
        try:
            self.perform(form.cleaned_data)
        except ValidationError as error:
            add_operation_error(form, error)
            return self.form_invalid(form)
        return super().form_valid(form)


class ConfirmedActionView(ModalView, TemplateView):
    """Confirma no GET e executa só no POST, com as recusas como mensagens de erro."""

    model = None
    success_url = None

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.target = get_object_or_404(self.get_target_queryset(), pk=kwargs['pk'])

    def get_target_queryset(self):
        """Registros entre os quais o alvo da rota é procurado; fora deles, a resposta é 404."""
        return self.model._default_manager.all()

    def get_context_data(self, **kwargs):
        return super().get_context_data(target=self.target, **kwargs)

    def get_success_url(self):
        return self.success_url

    def get_failure_url(self):
        return self.get_success_url()

    def post(self, request, *args, **kwargs):
        try:
            self.perform()
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
            return self.redirect_to(self.get_failure_url())
        return self.redirect_to(self.get_success_url())


class ProfileView(TemplateView):
    """Informações pessoais do usuário logado; o nome e a senha mudam em modal, o resto é só leitura."""

    template_name = 'accounts/profile.html'


class ProfileNameView(OperationFormView):
    """Só o nome: e-mail e nome de usuário seguem como estão, porque o login e o ensalamento dependem deles."""

    template_name = 'accounts/profile_form.html'
    modal_template_name = 'accounts/profile_form_modal.html'
    form_class = ProfileForm
    success_url = reverse_lazy('profile')
    title = 'Editar nome'
    submit_label = 'Salvar nome'

    def get_initial(self):
        return {'name': self.request.user.name}

    def perform(self, data):
        user = self.request.user
        user.update_details(user, name=data['name'], email=user.email)
        messages.success(self.request, 'Nome atualizado.')


class ProfilePasswordView(OperationFormView):
    """Troca a senha em modal mantendo a sessão atual; as outras caem porque o hash delas usa a senha."""

    template_name = 'accounts/profile_form.html'
    modal_template_name = 'accounts/profile_form_modal.html'
    notice = 'Ao salvar, as outras sessões abertas com a sua conta são encerradas. Esta continua aberta.'
    form_class = ProfilePasswordForm
    success_url = reverse_lazy('profile')
    title = 'Alterar senha'
    submit_label = 'Salvar senha'

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'user': self.request.user}

    def perform(self, data):
        user = self.request.user
        user.set_password(data['password1'])
        user.save(update_fields=['password'])
        update_session_auth_hash(self.request, user)
        AuditLog.objects.record(catalog.PASSWORD_CHANGED, catalog.AUTHENTICATION, resource_id=user.pk)
        messages.success(self.request, 'Senha alterada. As outras sessões abertas com a sua conta foram encerradas.')


class UserListView(ListView):
    """Com htmx, responde só com a tabela e o rodapé."""

    permission_required = permissions.USER_VIEW
    audit_resource = catalog.USER
    template_name = 'accounts/user_list.html'
    table_template_name = 'accounts/partials/user_table.html'
    table_target = 'tabela-usuarios'
    context_object_name = 'users'

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.filters = UserFilterForm(request.GET)
        self.term, self.status = self.filters.criteria()

    def get_queryset(self):
        return (
            User.objects.in_tenant().with_membership_details().search(self.term, self.status).order_by('name', 'email')
        )

    def get_template_names(self):
        if self.request.htmx and self.request.htmx.target == self.table_target:
            return [self.table_template_name]
        return super().get_template_names()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(
            filters=self.filters,
            filtered=bool(self.term) or self.status != 'todos',
            total=User.objects.in_tenant().count(),
            table_target=self.table_target,
            **kwargs,
        )
        context['page'] = paginate(self.request, self.object_list)
        context['users'] = context['page'].object_list
        return context


class UserCreateView(OperationFormView):
    permission_required = permissions.USER_CREATE
    audit_resource = catalog.USER
    template_name = 'accounts/user_form.html'
    modal_template_name = 'accounts/user_form_modal.html'
    success_url = reverse_lazy('user_list')
    form_class = UserCreateForm
    title = 'Cadastrar usuário'
    submit_label = 'Cadastrar'

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'executor': self.request.user}

    def perform(self, data):
        user = User.objects.register(
            email=data['email'], name=data['name'], role=data['role'], username=data['username'],
            executor=self.request.user, password=data['password1'] or None,
        )
        if user.associated:
            messages.success(
                self.request,
                f'{user.email} já tinha conta na plataforma e passou a ter acesso a este campus com o perfil '
                f'{data["role"]}. Os dados da conta e a senha continuam os mesmos.',
            )
            return
        if user.has_usable_password():
            messages.success(self.request, f'Usuário {user.email} cadastrado com a senha provisória informada.')
            return
        messages.success(
            self.request,
            f'Usuário {user.email} cadastrado. O link para definir a senha será enviado para {user.email}.',
        )


class CampusUserMixin:
    """Procura o alvo só entre as contas com vínculo com o campus; as dos outros campi respondem 404."""

    model = User

    def get_target_queryset(self):
        return User.objects.in_tenant()


class UserUpdateView(CampusUserMixin, OperationFormView):
    permission_required = permissions.USER_EDIT
    audit_resource = catalog.USER
    template_name = 'accounts/user_form.html'
    modal_template_name = 'accounts/user_form_modal.html'
    success_url = reverse_lazy('user_list')
    form_class = UserUpdateForm
    title = 'Editar usuário'

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'target': self.target, 'executor': self.request.user}

    def perform(self, data):
        self.target.update_details(
            self.request.user, name=data['name'], email=data['email'], username=data['username'],
        )
        messages.success(self.request, f'Dados de {self.target.email} atualizados.')


class UserRoleView(CampusUserMixin, OperationFormView):
    permission_required = permissions.USER_CHANGE_ROLE
    audit_resource = catalog.USER
    template_name = 'accounts/user_form.html'
    modal_template_name = 'accounts/user_form_modal.html'
    success_url = reverse_lazy('user_list')
    form_class = UserRoleForm
    title = 'Trocar perfil'

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'target': self.target, 'executor': self.request.user}

    def perform(self, data):
        self.target.change_role(data['role'], executor=self.request.user)
        messages.success(self.request, f'Perfil de {self.target.email} alterado para {data["role"]}.')


class UserStatusView(CampusUserMixin, ConfirmedActionView):
    permission_required = permissions.USER_CHANGE_STATUS
    audit_resource = catalog.USER
    template_name = 'accounts/user_status_confirm.html'
    modal_template_name = 'accounts/user_status_modal.html'
    success_url = reverse_lazy('user_list')
    action = ''

    def get_context_data(self, **kwargs):
        return super().get_context_data(action=self.action, **kwargs)


class UserDeactivateView(UserStatusView):
    action = 'desativar'

    def perform(self):
        self.target.deactivate(executor=self.request.user)
        messages.success(self.request, f'Usuário {self.target.email} desativado.')


class UserReactivateView(UserStatusView):
    action = 'reativar'

    def perform(self):
        self.target.reactivate(executor=self.request.user)
        messages.success(self.request, f'Usuário {self.target.email} reativado.')


class UserTenantAdminView(UserStatusView):
    """Torna a conta administradora do campus, ou retira a administração, só pelo administrador do campus."""

    permission_required = permissions.USER_CHANGE_ROLE
    template_name = 'accounts/user_admin_confirm.html'
    modal_template_name = 'accounts/user_admin_modal.html'
    grant = True

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_tenant_admin:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(grant=self.grant, **kwargs)

    def perform(self):
        self.target.set_tenant_admin(self.grant, executor=self.request.user)
        if self.grant:
            messages.success(self.request, f'{self.target.email} agora é administrador do campus.')
        else:
            messages.success(self.request, f'{self.target.email} deixou de ser administrador do campus.')


class UserRevokeTenantAdminView(UserTenantAdminView):
    grant = False


class RoleListView(ListView):
    permission_required = permissions.ROLE_VIEW
    audit_resource = catalog.ROLE
    template_name = 'accounts/role_list.html'
    context_object_name = 'roles'

    def get_queryset(self):
        return Role.objects.annotate(user_count=Count('memberships')).order_by('name')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page'] = paginate(self.request, self.object_list)
        context['roles'] = context['page'].object_list
        return context


class RoleDetailView(DetailView):
    permission_required = permissions.ROLE_VIEW
    audit_resource = catalog.ROLE
    template_name = 'accounts/role_detail.html'
    context_object_name = 'role'

    def get_queryset(self):
        return Role.objects.annotate(user_count=Count('memberships'))

    def get_context_data(self, **kwargs):
        return super().get_context_data(permissions=self.object.permissions.order_by('code'), **kwargs)


class RoleFormView(OperationFormView):
    audit_resource = catalog.ROLE
    model = Role
    template_name = 'accounts/role_form.html'
    modal_template_name = 'accounts/role_form_modal.html'

    def get_success_url(self):
        return reverse('role_detail', args=[self.target.pk])

    def get_close_url(self):
        return reverse('role_detail', args=[self.target.pk]) if self.target else reverse('role_list')


class RoleCreateView(RoleFormView):
    """Primeira etapa da criação; depois vêm as permissões do perfil."""

    permission_required = permissions.ROLE_CREATE
    form_class = RoleCreateForm
    title = 'Criar perfil'
    submit_label = 'Criar perfil'
    continues_in_modal = True
    extra_context = {'step': 1}

    def get_success_url(self):
        return reverse('role_permissions', args=[self.target.pk]) + '?etapa=2'

    def perform(self, data):
        self.target = Role.objects.create_role(
            code=data['code'],
            name=data['name'],
            description=data['description'],
            permissions=data['permissions'],
        )
        messages.success(self.request, f'Perfil {self.target.code} criado.')


class RoleUpdateView(RoleFormView):
    permission_required = permissions.ROLE_EDIT
    form_class = RoleUpdateForm
    title = 'Editar perfil'

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'target': self.target}

    def perform(self, data):
        self.target.update_details(name=data['name'], description=data['description'])
        messages.success(self.request, f'Perfil {self.target.code} atualizado.')


class RolePermissionsView(RoleFormView):
    permission_required = permissions.ROLE_CHANGE_PERMISSIONS
    form_class = RolePermissionsForm
    title = 'Permissões do perfil'
    submit_label = 'Salvar permissões'

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {'target': self.target}

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            user_count=self.target.memberships.count(),
            step=2 if self.request.GET.get('etapa') == '2' else None,
            **kwargs,
        )

    def perform(self, data):
        self.target.set_permissions(data['permissions'])
        messages.success(self.request, f'Permissões do perfil {self.target.code} atualizadas.')


class RoleDeleteView(ConfirmedActionView):
    permission_required = permissions.ROLE_DELETE
    audit_resource = catalog.ROLE
    model = Role
    template_name = 'accounts/role_confirm_delete.html'
    modal_template_name = 'accounts/role_delete_modal.html'
    success_url = reverse_lazy('role_list')

    def get_failure_url(self):
        return reverse('role_detail', args=[self.target.pk])

    def get_close_url(self):
        return self.get_failure_url()

    def perform(self):
        code = self.target.code
        self.target.delete_role()
        messages.success(self.request, f'Perfil {code} excluído.')


USER_IMPORT_SCREENS = ImportScreens(
    definition=UserImport(),
    url_prefix='user_import',
    section_title='Usuários',
    section_url_name='user_list',
    section_permission=permissions.USER_VIEW,
    list_title='Importações de usuários',
    upload_title='Importar usuários',
    template_file_name='modelo-importacao-usuarios.csv',
    empty_message='Nenhuma importação de usuários.',
    concluded_message=concluded_message,
    delete_permission=permissions.USER_IMPORT_DELETE,
)


class UserImportListView(ImportListView):
    permission_required = permissions.USER_IMPORT
    audit_resource = catalog.USER_IMPORT
    screens = USER_IMPORT_SCREENS


class UserImportUploadView(ImportUploadView):
    permission_required = permissions.USER_IMPORT
    audit_resource = catalog.USER_IMPORT
    screens = USER_IMPORT_SCREENS


class UserImportTemplateView(ImportTemplateView):
    permission_required = permissions.USER_IMPORT
    screens = USER_IMPORT_SCREENS


class UserImportDetailView(ImportDetailView):
    permission_required = permissions.USER_IMPORT
    audit_resource = catalog.USER_IMPORT
    screens = USER_IMPORT_SCREENS


class UserImportStatusView(ImportStatusView):
    permission_required = permissions.USER_IMPORT
    screens = USER_IMPORT_SCREENS


class UserImportConfirmView(ImportConfirmView):
    permission_required = permissions.USER_IMPORT
    screens = USER_IMPORT_SCREENS


class UserImportDiscardView(ImportDiscardView):
    permission_required = permissions.USER_IMPORT
    audit_resource = catalog.USER_IMPORT
    screens = USER_IMPORT_SCREENS


class UserImportDeleteView(ImportDeleteView):
    permission_required = permissions.USER_IMPORT_DELETE
    audit_resource = catalog.USER_IMPORT
    screens = USER_IMPORT_SCREENS
