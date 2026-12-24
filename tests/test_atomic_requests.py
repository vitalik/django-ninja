import pytest
from django.contrib.auth.models import User
from django.db import connections
from django.test import Client, override_settings
from django.urls import path

from ninja import NinjaAPI
from ninja.errors import HttpError
from ninja.security import HttpBearer
from ninja.testing import TestClient


class CustomError(Exception):
    pass


class FailingAuth(HttpBearer):
    def authenticate(self, request, token):
        User.objects.create(username="auth-error")
        return None


api = NinjaAPI(urls_namespace="atomic_requests")


@api.exception_handler(CustomError)
def on_custom_error(request, exc):
    # handler runs before the rollback, so it still sees the view's write
    seen = User.objects.filter(username="custom-error").exists()
    return api.create_response(request, {"seen": seen}, status=422)


@api.post("/http-error")
def http_error(request):
    User.objects.create(username="http-error")
    raise HttpError(409, "conflict")


@api.post("/custom-error")
def custom_error(request):
    User.objects.create(username="custom-error")
    raise CustomError()


@api.post("/auth-error", auth=FailingAuth())
def auth_error(request):
    pass  # pragma: no cover


urlpatterns = [path("api/", api.urls)]


@pytest.fixture
def atomic_requests(monkeypatch):
    monkeypatch.setitem(connections["default"].settings_dict, "ATOMIC_REQUESTS", True)


@pytest.mark.django_db
@pytest.mark.usefixtures("atomic_requests")
@pytest.mark.parametrize(
    "url,status,json",
    [
        ("/api/http-error", 409, {"detail": "conflict"}),
        ("/api/custom-error", 422, {"seen": True}),
        ("/api/auth-error", 401, {"detail": "Unauthorized"}),
    ],
)
@override_settings(ROOT_URLCONF=__name__)
def test_handled_exception_rolls_back(url, status, json):
    response = Client().post(url, HTTP_AUTHORIZATION="Bearer x")
    assert response.status_code == status
    assert response.json() == json
    assert not User.objects.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("atomic_requests")
def test_handled_exception_outside_atomic_block():
    # ninja TestClient bypasses Django's request transaction - nothing to roll back
    response = TestClient(api).post("/http-error")
    assert response.status_code == 409
    assert User.objects.filter(username="http-error").exists()
