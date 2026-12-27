"""Schedule metadata checks and defer component notices until idle."""

import re

STARTUP_DELAY = 30
CHECK_INTERVAL = 12 * 60 * 60
RETRY_INTERVAL = 5 * 60


def _validate_id(release_id):
    if not isinstance(release_id, str) or not re.fullmatch(r'[0-9a-f]{64}', release_id):
        raise ValueError('Invalid component release ID')


class UpdateNotifications:
    """Use monotonic seconds and serialize checks in the caller's polling loop.

    Only pass verified offers to checked(). Persist the ID of a displayed
    notice in caller preferences and supply it as seen_id on the next start.
    """

    def __init__(self, now: float, seen_id: str | None = None):
        if seen_id is not None:
            _validate_id(seen_id)
        self.next_check = now + STARTUP_DELAY
        self._seen_id = seen_id
        self._offer = None

    def due(self, now: float, manual: bool = False) -> bool:
        return manual is True or now >= self.next_check

    def checked(self, now: float, release_id: str | None) -> None:
        """Record the verified release ID, or None when already up to date."""
        if release_id is not None:
            try:
                _validate_id(release_id)
            except ValueError:
                self.failed(now)
                raise
        self._offer = release_id
        self.next_check = now + CHECK_INTERVAL

    def failed(self, now: float) -> None:
        self._offer = None
        self.next_check = now + RETRY_INTERVAL

    def notice(self, idle: bool) -> str | None:
        """Leave the notice pending until the caller acknowledges its display."""
        if idle is True and self._offer != self._seen_id:
            return self._offer
        return None

    def mark_seen(self, release_id: str) -> bool:
        """Ignore late acknowledgements for a superseded offer."""
        _validate_id(release_id)
        if release_id != self._offer or release_id == self._seen_id:
            return False
        self._seen_id = release_id
        return True
