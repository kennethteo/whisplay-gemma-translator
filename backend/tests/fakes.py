"""Shared test doubles for calendar tests."""


class _Call:
    def __init__(self, fn):
        self._fn = fn

    def execute(self):
        return self._fn()


class FakeEventsResource:
    def __init__(self, items_by_calendar, fail=None):
        self.items_by_calendar = items_by_calendar
        self.fail = fail
        self.list_calls = []
        self.insert_calls = []

    def list(self, **kwargs):
        self.list_calls.append(kwargs)

        def run():
            if self.fail:
                raise self.fail
            return {"items": self.items_by_calendar.get(kwargs["calendarId"], [])}

        return _Call(run)

    def insert(self, calendarId, body):
        self.insert_calls.append((calendarId, body))

        def run():
            if self.fail:
                raise self.fail
            return dict(body, id="new-id", status="confirmed")

        return _Call(run)


class FakeApi:
    def __init__(self, items_by_calendar=None, fail=None):
        self.resource = FakeEventsResource(items_by_calendar or {}, fail)

    def events(self):
        return self.resource
