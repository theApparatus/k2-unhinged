"""Poll for metadata and deliver idle notifications independently of staging."""

import time

from .feed import ReleaseUnavailable
from .notifications import UpdateNotifications
from .state import transaction


class Watcher:
    def __init__(self, client):
        self.client = client
        self.offer = None
        with transaction(client.state) as state:
            self.schedule = UpdateNotifications(time.monotonic(), state['seen_id'])

    def _withdraw(self):
        self.offer = None
        self.schedule.checked(time.monotonic(), None)

    def poll(self, *, manual=False):
        if self.schedule.due(time.monotonic(), manual):
            try:
                self.offer = self.client.check()
            except (ReleaseUnavailable, FileNotFoundError):
                self._withdraw()
                raise
            except (OSError, ValueError):
                self.offer = None
                self.schedule.failed(time.monotonic())
                raise
            self.schedule.checked(time.monotonic(), self.offer.release_id if self.offer else None)
        return self.offer

    def notify(self, idle, display):
        release_id = self.schedule.notice(idle)
        if not release_id:
            return
        with transaction(self.client.state) as state:
            try:
                available = self.client.still_available(self.offer, state)
            except ValueError:
                # A delayed offer can expire or become incompatible while the printer is busy.
                self._withdraw()
                raise
            if not available:
                self._withdraw()
                return
            if release_id != state['seen_id'] and display(self.offer.summary()) is True:
                state['seen_id'] = release_id
        if release_id == state['seen_id']:
            self.schedule.mark_seen(release_id)
