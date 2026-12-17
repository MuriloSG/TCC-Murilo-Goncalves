from django.contrib.auth.decorators import login_required
from django.urls import path

from tenancy import views

urlpatterns = [
    path('campus/trocar/', login_required(views.TenantSwitchView.as_view()), name='tenant_switch'),
    path('campus/logotipo/<int:version>.png', views.TenantLogoView.as_view(), name='tenant_logo'),
    path('admin/', login_required(views.CampusAdminView.as_view()), name='campus_admin'),
    path('admin/campus/', login_required(views.TenantIdentityView.as_view()), name='tenant_identity'),
]
