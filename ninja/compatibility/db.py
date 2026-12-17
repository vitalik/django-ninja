import django
from django.db import connections

__all__ = ["get_atomic_requests_aliases"]


def get_atomic_requests_aliases() -> list[str]:
    "Database aliases that have ATOMIC_REQUESTS enabled"
    # django < 3.2 has no ConnectionHandler.settings
    if django.VERSION >= (3, 2):
        databases = connections.settings
    else:  # pragma: no cover
        databases = connections.databases
    return [alias for alias, db in databases.items() if db.get("ATOMIC_REQUESTS")]
