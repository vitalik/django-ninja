from typing import Any

import django
from django.db import connections

__all__ = ["get_databases"]


def get_databases() -> dict[str, dict[str, Any]]:
    # django < 3.2 has no ConnectionHandler.settings
    if django.VERSION < (3, 2):
        return connections.databases
    return connections.settings
