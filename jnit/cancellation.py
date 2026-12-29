"""Cooperative cancellation scoped to one server worker thread."""
from threading import local

_worker = local()


class RunStopped(Exception):
    pass


def bind_stop_event(event):
    _worker.stop = event


def check_stop():
    event = getattr(_worker, "stop", None)
    if event is not None and event.is_set():
        raise RunStopped()
