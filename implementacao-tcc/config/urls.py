from django.urls import include, path

urlpatterns = [
    path('', include('accounts.urls')),
    path('', include('audit.urls')),
    path('', include('notices.urls')),
    path('', include('schedule.urls')),
    path('', include('bookings.urls')),
    path('', include('panel.urls')),
    path('', include('reports.urls')),
    path('', include('system_settings.urls')),
    path('', include('tutorials.urls')),
    path('', include('tenancy.urls')),
    path('', include('config.account_urls')),
]
