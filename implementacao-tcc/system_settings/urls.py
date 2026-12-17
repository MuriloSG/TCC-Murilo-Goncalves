from django.contrib.auth.decorators import login_required
from django.urls import path

from system_settings import views

urlpatterns = [
    path(
        'configuracoes/gerais/',
        login_required(views.GeneralSettingsView.as_view()),
        name='settings_general',
    ),
]
