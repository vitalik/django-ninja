import pytest
from django.test import override_settings

from ninja import NinjaAPI
from ninja.errors import AuthenticationError
from ninja.testing import TestClient


def key_auth(request):
    key = request.headers.get("x-key")
    if key == "secret":
        return key
    raise AuthenticationError


def make_api(**kwargs):
    api = NinjaAPI(**kwargs)

    @api.get("/ep")
    def ep(request):
        return {"auth": str(request.auth)}

    return api


def test_docs_public_by_default():
    """NOT_SET keeps the current behavior: docs are public."""
    client = TestClient(make_api())
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200


def test_docs_auth_reuses_api_auth():
    client = TestClient(make_api(auth=key_auth, docs_auth=True))

    response = client.get("/openapi.json", headers={"x-key": "wrong"})
    assert response.status_code == 401

    response = client.get("/openapi.json", headers={"x-key": "secret"})
    assert response.status_code == 200

    response = client.get("/docs", headers={"x-key": "secret"})
    assert response.status_code == 200


def test_docs_auth_custom_callbacks():
    client = TestClient(make_api(docs_auth=key_auth))

    response = client.get("/openapi.json", headers={"x-key": "wrong"})
    assert response.status_code == 401

    response = client.get("/openapi.json", headers={"x-key": "secret"})
    assert response.status_code == 200


def test_operations_still_protected():
    """The api auth must keep protecting operations under docs_auth."""
    client = TestClient(make_api(auth=key_auth, docs_auth=True))

    response = client.get("/ep", headers={"x-key": "secret"})
    assert response.status_code == 200
    assert response.json() == {"auth": "secret"}

    response = client.get("/ep")
    assert response.status_code == 401
