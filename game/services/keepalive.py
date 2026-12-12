"""Pure helpers for the fixed eight-hour keep-alive window."""
from datetime import datetime, timedelta

MAX_DURATION = timedelta(hours=8)


def keepalive_deadline(history, *, now, initiated, finished):
    if not initiated or finished:
        return None
    event = next((event for event in history if event.get('kind') == 'initiate'), None)
    if not event or not event.get('initiated_at'):
        # Legacy games have no trustworthy starting time. Never extend them.
        return None
    try:
        started = datetime.fromisoformat(event['initiated_at'])
        if started.tzinfo is None or started > now:
            return None
        deadline = started + MAX_DURATION
        return deadline if now < deadline else None
    except (TypeError, ValueError, OverflowError):
        return None
