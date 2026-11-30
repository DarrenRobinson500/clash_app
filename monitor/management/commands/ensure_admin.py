import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = ("Create (or update the password of) the superuser named by "
            "DJANGO_ADMIN_USER / DJANGO_ADMIN_PASSWORD. Does nothing if they're unset, "
            "so it's safe to run on every deploy.")

    def handle(self, *args, **options):
        username = os.environ.get("DJANGO_ADMIN_USER")
        password = os.environ.get("DJANGO_ADMIN_PASSWORD")
        if not username or not password:
            self.stdout.write("ensure_admin: DJANGO_ADMIN_USER/PASSWORD not set, skipping")
            return
        User = get_user_model()
        user, created = User.objects.get_or_create(username=username)
        user.is_staff = True
        user.is_superuser = True
        user.set_password(password)
        user.save()
        self.stdout.write(f"ensure_admin: {'created' if created else 'updated'} {username}")
