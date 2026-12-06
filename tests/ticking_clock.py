"""A clock for the tests whose readings can be told apart."""

from datetime import datetime, timedelta


class TickingClock:
    """Each reading is one minute after the one before, starting at `start`."""

    def __init__(self, start: datetime) -> None:
        self._next = start

    def __call__(self) -> datetime:
        reading = self._next
        self._next += timedelta(minutes=1)
        return reading
