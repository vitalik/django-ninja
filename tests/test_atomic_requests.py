from collections.abc import Generator
from contextlib import contextmanager

import pytest
from django.contrib.auth.models import User
from django.db import connections
from django.http import Http404
from django.test import Client, override_settings
from django.urls import path

from ninja import NinjaAPI
from ninja.errors import HttpError
from ninja.security import HttpBearer


class _HandledBusinessError(Exception):
    pass


class _FailingBearer(HttpBearer):
    def authenticate(self, request, token):
        User.objects.create(username="atomic_auth_fail")
        return None


api = NinjaAPI(urls_namespace="atomic_requests_tests")


@api.exception_handler(_HandledBusinessError)
def on_business_error(request, exc):
    seen_before_rollback = User.objects.filter(username="atomic_custom_handler").count()
    return api.create_response(
        request,
        {"detail": "business_error", "seen_inside_handler": seen_before_rollback},
        status=422,
    )


@api.post("/ok")
def create_ok(request):
    User.objects.create(username="atomic_ok")
    return {"created": True}


@api.post("/http-error")
def create_then_http_error(request):
    User.objects.create(username="atomic_http_error")
    raise HttpError(409, "conflict")


@api.post("/http-404")
def create_then_404(request):
    User.objects.create(username="atomic_404")
    raise Http404("missing")


@api.post("/unhandled")
def create_then_runtime_error(request):
    User.objects.create(username="atomic_runtime_error")
    raise RuntimeError("boom")


@api.post("/custom-error")
def create_then_custom_error(request):
    User.objects.create(username="atomic_custom_handler")
    raise _HandledBusinessError("custom")


@api.post("/auth-fail", auth=_FailingBearer())
def auth_fail_endpoint(request):
    return {"ok": True}


urlpatterns = [path("atomic/", api.urls)]


@contextmanager
def _enable_atomic_requests() -> Generator[None, None, None]:
    prev_settings = connections.settings["default"].get("ATOMIC_REQUESTS", False)
    prev_conn = connections["default"].settings_dict.get("ATOMIC_REQUESTS", False)
    connections.settings["default"]["ATOMIC_REQUESTS"] = True
    connections["default"].settings_dict["ATOMIC_REQUESTS"] = True
    try:
        yield
    finally:
        connections.settings["default"]["ATOMIC_REQUESTS"] = prev_settings
        connections["default"].settings_dict["ATOMIC_REQUESTS"] = prev_conn


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["*"])
def test_atomic_requests_commit_on_success() -> None:
    with _enable_atomic_requests():
        resp = Client().post("/atomic/ok")
    assert resp.status_code == 200
    assert User.objects.filter(username="atomic_ok").count() == 1


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["*"])
@pytest.mark.parametrize(
    "endpoint,username,expected_status",
    [
        ("/atomic/http-error", "atomic_http_error", 409),
        ("/atomic/http-404", "atomic_404", 404),
    ],
)
def test_atomic_requests_rollback_on_ninja_exceptions(
    endpoint: str, username: str, expected_status: int
) -> None:
    with _enable_atomic_requests():
        resp = Client().post(endpoint)
    assert resp.status_code == expected_status
    assert User.objects.filter(username=username).count() == 0


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["*"], DEBUG=True)
def test_atomic_requests_rollback_on_debug_unhandled_exception() -> None:
    with _enable_atomic_requests():
        resp = Client().post("/atomic/unhandled")
    assert resp.status_code == 500
    assert User.objects.filter(username="atomic_runtime_error").count() == 0


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["*"], DEBUG=False)
def test_atomic_requests_rollback_on_non_debug_unhandled_exception() -> None:
    with _enable_atomic_requests(), pytest.raises(RuntimeError, match="boom"):
        Client().post("/atomic/unhandled")
    assert User.objects.filter(username="atomic_runtime_error").count() == 0


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["*"])
def test_atomic_requests_custom_handler_runs_before_rollback() -> None:
    with _enable_atomic_requests():
        resp = Client().post("/atomic/custom-error")
    assert resp.status_code == 422
    assert resp.json() == {"detail": "business_error", "seen_inside_handler": 1}
    assert User.objects.filter(username="atomic_custom_handler").count() == 0


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["*"])
def test_atomic_requests_rollback_on_auth_error() -> None:
    with _enable_atomic_requests():
        resp = Client().post("/atomic/auth-fail", headers={"Authorization": "Bearer x"})
    assert resp.status_code == 401
    assert User.objects.filter(username="atomic_auth_fail").count() == 0
