from django.contrib import admin

from .models import Command, HeroLevel, Snapshot


@admin.register(Snapshot)
class SnapshotAdmin(admin.ModelAdmin):
    list_display = ("received",)
    readonly_fields = ("received", "data")


@admin.register(Command)
class CommandAdmin(admin.ModelAdmin):
    list_display = ("created", "label", "status", "finished_at")
    list_filter = ("status",)


@admin.register(HeroLevel)
class HeroLevelAdmin(admin.ModelAdmin):
    list_display = ("account", "hero", "current", "target", "updated")
    list_filter = ("account", "hero")
