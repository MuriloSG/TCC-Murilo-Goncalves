"""Rotas do domínio base, sem campus: a página institucional e o login central."""

from django.urls import include, path

from tenancy.views import ApexHomeView

urlpatterns = [
    path('', ApexHomeView.as_view(), name='home'),
    path('', include('config.account_urls')),
]
