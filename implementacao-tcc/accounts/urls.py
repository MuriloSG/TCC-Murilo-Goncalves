from django.contrib.auth.decorators import login_required
from django.urls import path

from accounts import views

urlpatterns = [
    path('inicio/', login_required(views.HomeView.as_view()), name='home'),
    path('perfil/', login_required(views.ProfileView.as_view()), name='profile'),
    path('perfil/nome/', login_required(views.ProfileNameView.as_view()), name='profile_name'),
    path('perfil/senha/', login_required(views.ProfilePasswordView.as_view()), name='profile_password'),
    path('usuarios/', login_required(views.UserListView.as_view()), name='user_list'),
    path('usuarios/novo/', login_required(views.UserCreateView.as_view()), name='user_create'),
    path('usuarios/<int:pk>/editar/', login_required(views.UserUpdateView.as_view()), name='user_update'),
    path('usuarios/<int:pk>/perfil/', login_required(views.UserRoleView.as_view()), name='user_change_role'),
    path('usuarios/<int:pk>/desativar/', login_required(views.UserDeactivateView.as_view()), name='user_deactivate'),
    path('usuarios/<int:pk>/reativar/', login_required(views.UserReactivateView.as_view()), name='user_reactivate'),
    path(
        'usuarios/<int:pk>/administrador/conceder/',
        login_required(views.UserTenantAdminView.as_view()),
        name='user_grant_tenant_admin',
    ),
    path(
        'usuarios/<int:pk>/administrador/retirar/',
        login_required(views.UserRevokeTenantAdminView.as_view()),
        name='user_revoke_tenant_admin',
    ),
    path('usuarios/importacoes/', login_required(views.UserImportListView.as_view()), name='user_import_list'),
    path('usuarios/importacoes/nova/', login_required(views.UserImportUploadView.as_view()), name='user_import_upload'),
    path(
        'usuarios/importacoes/modelo/',
        login_required(views.UserImportTemplateView.as_view()),
        name='user_import_template',
    ),
    path(
        'usuarios/importacoes/<int:pk>/',
        login_required(views.UserImportDetailView.as_view()),
        name='user_import_detail',
    ),
    path(
        'usuarios/importacoes/<int:pk>/andamento/',
        login_required(views.UserImportStatusView.as_view()),
        name='user_import_status',
    ),
    path(
        'usuarios/importacoes/<int:pk>/confirmar/',
        login_required(views.UserImportConfirmView.as_view()),
        name='user_import_confirm',
    ),
    path(
        'usuarios/importacoes/<int:pk>/descartar/',
        login_required(views.UserImportDiscardView.as_view()),
        name='user_import_discard',
    ),
    path(
        'usuarios/importacoes/<int:pk>/excluir/',
        login_required(views.UserImportDeleteView.as_view()),
        name='user_import_delete',
    ),
    path('perfis/', login_required(views.RoleListView.as_view()), name='role_list'),
    path('perfis/novo/', login_required(views.RoleCreateView.as_view()), name='role_create'),
    path('perfis/<int:pk>/', login_required(views.RoleDetailView.as_view()), name='role_detail'),
    path('perfis/<int:pk>/editar/', login_required(views.RoleUpdateView.as_view()), name='role_update'),
    path('perfis/<int:pk>/permissoes/', login_required(views.RolePermissionsView.as_view()), name='role_permissions'),
    path('perfis/<int:pk>/excluir/', login_required(views.RoleDeleteView.as_view()), name='role_delete'),
]
