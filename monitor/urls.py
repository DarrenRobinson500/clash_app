from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("latest.json", views.latest, name="latest"),
    path("commands/", views.command_create, name="command_create"),
    path("commands/<int:command_id>/cancel/", views.command_cancel, name="command_cancel"),
    path("heroes.json", views.heroes, name="heroes"),
    path("heroes/", views.hero_save, name="hero_save"),
    path("settings/", views.setting_save, name="setting_save"),
    # Bot API (token auth)
    path("api/status/", views.api_status, name="api_status"),
    path("api/settings/", views.api_settings, name="api_settings"),
    path("api/commands/claim/", views.api_claim, name="api_claim"),
    path("api/commands/<int:command_id>/result/", views.api_result, name="api_result"),
]
