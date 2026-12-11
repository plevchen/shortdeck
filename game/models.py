from django.db import models


class Session(models.Model):
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField(default=0)
    state = models.JSONField(default=dict)
    history = models.JSONField(default=list)
    last_receipt = models.JSONField(null=True, blank=True)
    # Kept when undoing a hand so its random odd-chip allocation is repeatable.
    pending_seed = models.CharField(max_length=30, blank=True, default='')
