from django.db import models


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
