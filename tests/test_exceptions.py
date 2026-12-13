import pytest
from django.http import Http404
from django.utils.asyncio import async_unsafe

from ninja import NinjaAPI, Schema
from ninja.testing import TestAsyncClient, TestClient

api = NinjaAPI()


class CustomException(Exception):
    pass


@api.exception_handler(CustomException)
def on_custom_error(request, exc):
    return api.create_response(request, {"custom": True}, status=422)


class Payload(Schema):
    test: int


@api.post("/error/{code}")
def err_thrower(request, code: str, payload: Payload = None):
    if code == "base":
        raise RuntimeError("test")
    if code == "404":
        raise Http404("test")
    if code == "custom":
        raise CustomException("test")


client = TestClient(api)


def test_default_handler(settings):
    settings.DEBUG = True

    response = client.post("/error/base")
    assert response.status_code == 500
    assert b"RuntimeError: test" in response.content

    response = client.post("/error/404")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found: test"}

    response = client.post("/error/custom", body="invalid_json")
    assert response.status_code == 400
    assert response.json() == {
        "detail": "Cannot parse request body (Expecting value: line 1 column 1 (char 0))",
    }

    settings.DEBUG = False
    with pytest.raises(RuntimeError):
        response = client.post("/error/base")

    response = client.post("/error/custom", body="invalid_json")
    assert response.status_code == 400
    assert response.json() == {"detail": "Cannot parse request body"}


@pytest.mark.parametrize(
    "route,status_code,json",
    [
        ("/error/404", 404, {"detail": "Not Found"}),
        ("/error/custom", 422, {"custom": True}),
    ],
)
def test_exceptions(route, status_code, json):
    response = client.post(route)
    assert response.status_code == status_code
    assert response.json() == json


@pytest.mark.asyncio
async def test_asyncio_exceptions():
    api = NinjaAPI()

    @api.get("/error")
    async def thrower(request):
        raise Http404("test")

    client = TestAsyncClient(api)
    response = await client.get("/error")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_async_exception_handler():
    api = NinjaAPI()

    @api.exception_handler(RuntimeError)
    async def on_runtime_error(request, exc):
        return api.create_response(request, {"c": -1, "m": "error"}, status=200)

    @api.get("/boom")
    async def boom(request):
        raise RuntimeError("fail")

    client = TestAsyncClient(api)
    response = await client.get("/boom")
    assert response.status_code == 200
    assert response.json() == {"c": -1, "m": "error"}


def test_async_exception_handler_from_sync_view():
    api = NinjaAPI()

    @api.exception_handler(RuntimeError)
    async def on_runtime_error(request, exc):
        return api.create_response(request, {"async": True}, status=200)

    @api.get("/boom")
    def boom(request):
        raise RuntimeError("fail")

    response = TestClient(api).get("/boom")
    assert response.status_code == 200
    assert response.json() == {"async": True}


@pytest.mark.asyncio
async def test_sync_exception_handler_runs_outside_event_loop():
    api = NinjaAPI()

    @api.exception_handler(RuntimeError)
    @async_unsafe
    def on_runtime_error(request, exc):
        # like ORM / DatabaseCache access: raises SynchronousOnlyOperation
        # if called straight from the event loop
        return api.create_response(request, {"sync": True}, status=200)

    @api.get("/boom")
    async def boom(request):
        raise RuntimeError("fail")

    client = TestAsyncClient(api)
    response = await client.get("/boom")
    assert response.status_code == 200
    assert response.json() == {"sync": True}


def test_no_handlers():
    api = NinjaAPI()
    api._exception_handlers = {}

    @api.get("/error")
    def thrower(request):
        raise RuntimeError("test")

    client = TestClient(api)

    with pytest.raises(RuntimeError):
        client.get("/error")
