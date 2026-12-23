import inspect
from datetime import datetime
from http import HTTPStatus
from unittest import mock

import django
import pytest
from django.utils import timezone

from ninja import NinjaAPI, Router
from ninja.schema import Schema
from ninja.testing import TestAsyncClient, TestClient

router = Router()


@router.get("/request/build_absolute_uri")
def request_build_absolute_uri(request):
    return request.build_absolute_uri()


@router.get("/request/build_absolute_uri/location")
def request_build_absolute_uri_location(request):
    return request.build_absolute_uri("location")


@router.get("/request/get-preferred-type")
def request_get_preferred_type(request):
    return request.get_preferred_type(["application/json", "text/plain"])


@router.get("/test")
def simple_get(request):
    return "test"


@router.get("/test-headers")
def get_headers(request):
    return dict(request.headers)


@router.get("/test-cookies")
def get_cookies(request):
    return dict(request.COOKIES)


@router.post("/check-body-type")
def check_body_type(request):
    return {"is_bytes": isinstance(request.body, bytes)}


@router.get("/check-session")
def check_session(request):
    return {"has_session": isinstance(request.session, dict)}


@router.get("/check-resolver-match/{item_id}")
def check_resolver_match(request, item_id: int):
    return {
        "has_resolver_match": request.resolver_match is not None,
        "item_id": item_id,
    }


client = TestClient(router)


@pytest.mark.parametrize(
    "path,expected_status,expected_response",
    [
        ("/request/build_absolute_uri", HTTPStatus.OK, "http://testlocation/"),
        (
            "/request/build_absolute_uri/location",
            HTTPStatus.OK,
            "http://testlocation/location",
        ),
    ],
)
def test_sync_build_absolute_uri(path, expected_status, expected_response):
    response = client.get(path)

    assert response.status_code == expected_status
    assert response.json() == expected_response


@pytest.mark.skipif(
    django.VERSION < (5, 2),
    reason="HttpRequest.get_preferred_type() requires Django 5.2+",
)
def test_get_preferred_type():
    response = client.get(
        "/request/get-preferred-type",
        headers={"Accept": "text/html,application/json;q=0.8"},
    )

    assert response.status_code == 200
    assert response.json() == "application/json"


class ClientTestSchema(Schema):
    time: datetime


def test_schema_as_data():
    schema_instance = ClientTestSchema(time=timezone.now().replace(microsecond=0))

    with mock.patch.object(client, "_call") as call:
        client.post("/test", json=schema_instance)
        request = call.call_args[0][1]
        assert (
            ClientTestSchema.model_validate_json(request.body).model_dump_json()
            == schema_instance.model_dump_json()
        )


def test_json_as_body():
    schema_instance = ClientTestSchema(time=timezone.now().replace(microsecond=0))

    with mock.patch.object(client, "_call") as call:
        client.post(
            "/test",
            data=schema_instance.model_dump_json(),
            content_type="application/json",
        )
        request = call.call_args[0][1]
        assert (
            ClientTestSchema.model_validate_json(request.body).model_dump_json()
            == schema_instance.model_dump_json()
        )


headered_client = TestClient(router, headers={"A": "a", "B": "b"})


def test_client_request_only_header():
    r = client.get("/test-headers", headers={"A": "na"})
    assert r.json() == {"A": "na"}


def test_headered_client_request_with_default_headers():
    r = headered_client.get("/test-headers")
    assert r.json() == {"A": "a", "B": "b"}


def test_headered_client_request_with_overwritten_and_additional_headers():
    r = headered_client.get("/test-headers", headers={"A": "na", "C": "nc"})
    assert r.json() == {"A": "na", "B": "b", "C": "nc"}


cookied_client = TestClient(router, COOKIES={"A": "a", "B": "b"})


def test_client_request_only_cookies():
    r = client.get("/test-cookies", COOKIES={"A": "na"})
    assert r.json() == {"A": "na"}


def test_headered_client_request_with_default_cookies():
    r = cookied_client.get("/test-cookies")
    assert r.json() == {"A": "a", "B": "b"}


def test_headered_client_request_with_overwritten_and_additional_cookies():
    r = cookied_client.get("/test-cookies", COOKIES={"A": "na", "C": "nc"})
    assert r.json() == {"A": "na", "B": "b", "C": "nc"}


def test_body_is_bytes_with_json():
    response = client.post("/check-body-type", json={"key": "value"})
    assert response.json() == {"is_bytes": True}


def test_body_is_bytes_empty():
    response = client.post("/check-body-type")
    assert response.json() == {"is_bytes": True}


def test_session_exists():
    response = client.get("/check-session")
    assert response.json() == {"has_session": True}


@pytest.mark.asyncio
async def test_auser():
    api = NinjaAPI()

    @api.get("/check-auser")
    async def check_auser(request):
        user = await request.auser()
        return {"has_user": user is not None}

    async_client = TestAsyncClient(api)
    response = await async_client.get("/check-auser")
    assert response.status_code == 200
    assert response.json() == {"has_user": True}


@pytest.mark.asyncio
async def test_async_client_patch_and_delete():
    api = NinjaAPI()

    @api.patch("/item")
    async def patch_item(request):
        return {"method": "PATCH"}

    @api.delete("/item")
    async def delete_item(request):
        return {"method": "DELETE"}

    async_client = TestAsyncClient(api)

    response = await async_client.patch("/item")
    assert response.json() == {"method": "PATCH"}

    response = await async_client.delete("/item")
    assert response.json() == {"method": "DELETE"}


def test_resolver_match():
    response = client.get("/check-resolver-match/42")
    assert response.json() == {"has_resolver_match": True, "item_id": 42}


def test_async_client_methods_are_coroutines():
    api = NinjaAPI()

    @api.get("/dummy")
    async def dummy(request):
        return "ok"

    async_client = TestAsyncClient(api)
    assert inspect.iscoroutinefunction(async_client.get)
    assert inspect.iscoroutinefunction(async_client.post)
    assert inspect.iscoroutinefunction(async_client.put)
    assert inspect.iscoroutinefunction(async_client.patch)
    assert inspect.iscoroutinefunction(async_client.delete)
    assert inspect.iscoroutinefunction(async_client.request)


def test_client_does_not_mutate_passed_meta():
    api = NinjaAPI()

    @api.get("/header")
    def header(request):
        return {"x_token": request.headers.get("X-Token")}

    meta = {"REMOTE_ADDR": "10.0.0.1"}
    response = TestClient(api).get("/header", META=meta, headers={"X-Token": "abc"})

    assert response.json() == {"x_token": "abc"}
    assert meta == {"REMOTE_ADDR": "10.0.0.1"}
