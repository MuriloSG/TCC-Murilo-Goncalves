from django.contrib.auth.decorators import login_required
from django.urls import path

from tenancy import views

urlpatterns = [
    path('campus/trocar/', login_required(views.TenantSwitchView.as_view()), name='tenant_switch'),
]
