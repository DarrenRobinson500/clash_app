from datetime import timedelta

from django.db import models
from django.utils import timezone


class Snapshot(models.Model):
    """One status report from the clash bot.

    The payload is stored as-is (JSON) so the bot can add fields without a
    migration; the dashboard reads the keys it knows about. Only the most
    recent KEEP snapshots are kept.
    """
    KEEP = 500

    received = models.DateTimeField(auto_now_add=True, db_index=True)
    data = models.JSONField()

    class Meta:
        ordering = ["-received"]

    def __str__(self):
        return f"Snapshot {self.received:%Y-%m-%d %H:%M:%S}"

    @classmethod
    def prune(cls):
        cutoff = cls.objects.values_list("id", flat=True)[cls.KEEP:cls.KEEP + 1]
        if cutoff:
            cls.objects.filter(id__lte=cutoff[0]).delete()


class Command(models.Model):
    """An action queued from the dashboard for the bot to run.

    Lifecycle: pending -> claimed (bot picked it up) -> done / failed.
    A pending command can be cancelled. A claimed command that never reports
    back (bot crashed or was stopped mid-action) is failed after CLAIM_TIMEOUT.
    """
    PENDING, CLAIMED, DONE, FAILED, CANCELLED = "pending", "claimed", "done", "failed", "cancelled"
    STATUS_CHOICES = [(s, s) for s in (PENDING, CLAIMED, DONE, FAILED, CANCELLED)]
    CLAIM_TIMEOUT = timedelta(hours=2)
    KEEP = 200
    MAX_PENDING = 10

    action = models.CharField(max_length=50)
    account = models.CharField(max_length=50, blank=True)
    label = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING, db_index=True)
    result = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.label or self.action} [{self.status}]"

    def as_dict(self):
        return {
            "id": self.id,
            "action": self.action,
            "account": self.account,
            "label": self.label,
            "status": self.status,
            "result": self.result,
            "created": self.created.isoformat(),
            "claimed_at": self.claimed_at.isoformat() if self.claimed_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }

    @classmethod
    def expire_stale_claims(cls):
        cutoff = timezone.now() - cls.CLAIM_TIMEOUT
        cls.objects.filter(status=cls.CLAIMED, claimed_at__lt=cutoff).update(
            status=cls.FAILED, result="No result from the bot (timed out)", finished_at=timezone.now())

    @classmethod
    def prune(cls):
        cutoff = cls.objects.values_list("id", flat=True)[cls.KEEP:cls.KEEP + 1]
        if cutoff:
            cls.objects.filter(id__lte=cutoff[0]).exclude(status__in=[cls.PENDING, cls.CLAIMED]).delete()


class Setting(models.Model):
    """A bot setting toggled on the dashboard. The bot gets them back in the
    reply to each status report (and fetches them before deciding how to wait).

    Only keys in DEFAULTS exist; a key with no row has its default value.
    """
    DEFAULTS = {
        # Instead of an idle wait, watch clan chat and donate (sinner.donate_watch)
        "donate_watch": False,
    }

    key = models.CharField(max_length=50, unique=True)
    value = models.JSONField()
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.key} = {self.value!r}"

    @classmethod
    def current(cls):
        values = dict(cls.DEFAULTS)
        for setting in cls.objects.filter(key__in=cls.DEFAULTS):
            values[setting.key] = setting.value
        return values


class HeroLevel(models.Model):
    """A hero's current and target level for one account, entered on the dashboard."""
    HEROES = [
        ("king", "King"),
        ("queen", "Queen"),
        ("minion", "Minion"),
        ("warden", "Warden"),
        ("champion", "Champ"),
        ("duke", "Duke"),
    ]
    MAX_LEVEL = 999

    account = models.CharField(max_length=50)
    hero = models.CharField(max_length=10, choices=HEROES)
    current = models.PositiveSmallIntegerField(null=True, blank=True)
    target = models.PositiveSmallIntegerField(null=True, blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["account", "hero"]
        constraints = [models.UniqueConstraint(fields=["account", "hero"], name="unique_hero_per_account")]

    def __str__(self):
        return f"{self.account} {self.get_hero_display()}: {self.current} -> {self.target}"
