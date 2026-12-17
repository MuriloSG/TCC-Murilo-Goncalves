"""Rotas do host do painel da plataforma, `admin.<domínio base>`; nenhuma delas existe nos campi."""

from django.urls import include, path

from platform_admin import views

urlpatterns = [
    path('', views.HomeView.as_view(), name='home'),
    path('campi/', views.TenantListView.as_view(), name='platform_tenant_list'),
    path('campi/novo/', views.TenantCreateView.as_view(), name='platform_tenant_create'),
    path('campi/<slug:slug>/', views.TenantDetailView.as_view(), name='platform_tenant_detail'),
    path('campi/<slug:slug>/editar/', views.TenantEditView.as_view(), name='platform_tenant_edit'),
    path('campi/<slug:slug>/situacao/', views.TenantStatusView.as_view(), name='platform_tenant_status'),
    path('campi/<slug:slug>/administradores/novo/', views.TenantAdminAddView.as_view(), name='platform_tenant_admin_add'),
    path(
        'campi/<slug:slug>/administradores/<int:pk>/retirar/',
        views.TenantAdminRevokeView.as_view(),
        name='platform_tenant_admin_revoke',
    ),
    path('contas/', views.AccountListView.as_view(), name='platform_account_list'),
    path('contas/<int:pk>/', views.AccountDetailView.as_view(), name='platform_account_detail'),
    path('contas/<int:pk>/situacao/', views.AccountStatusView.as_view(), name='platform_account_status'),
    path('auditoria/', views.AuditView.as_view(), name='platform_audit'),
    path('configuracoes/email/', views.SmtpDetailView.as_view(), name='settings_email'),
    path('configuracoes/email/editar/', views.SmtpUpdateView.as_view(), name='settings_email_update'),
    path('configuracoes/email/excluir/', views.SmtpClearView.as_view(), name='settings_email_clear'),
    path('confirmar-senha/', views.ReauthenticateView.as_view(), name='platform_reauthenticate'),
    path('', include('config.account_urls')),
]
