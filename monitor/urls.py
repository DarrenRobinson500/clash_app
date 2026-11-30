from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("latest.json", views.latest, name="latest"),
    path("api/status/", views.api_status, name="api_status"),
]
