import json
from collections import deque
from dataclasses import dataclass, field
from datetime import time, timezone
from enum import Enum
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from typing import Union

import pytest
from django.http import HttpResponse
from pydantic import BaseModel, HttpUrl, SecretStr, ValidationError
from pydantic_core import MultiHostUrl, Url

from ninja import NinjaAPI, Router
from ninja.responses import Response
from ninja.testing import TestClient

router = Router()


@router.get("/check_int", response=int)
def check_int(request):
    return "1"


@router.get("/check_int2", response=int)
def check_int2(request):
    return "str"


class User:
    def __init__(self, id, user_name, password):
        self.id = id
        self.user_name = user_name
        self.password = password


class MyEnum(Enum):
    first = "first"
    second = "second"


def to_camel(string: str) -> str:
    words = string.split("_")
    return words[0].lower() + "".join(word.capitalize() for word in words[1:])


class UserModel(BaseModel):
    id: int
    user_name: str
    # skipping password output to responses

    model_config = dict(
        from_attributes=True,
        alias_generator=to_camel,
        populate_by_name=True,
    )


@router.get("/check_model", response=UserModel)
def check_model(request):
    return User(1, "John", "Password")


@router.get("/check_list_model", response=list[UserModel])
def check_list_model(request):
    return [User(1, "John", "Password")]


@router.get("/check_model_alias", response=UserModel, by_alias=True)
def check_model_alias(request):
    return User(1, "John", "Password")


@router.get("/check_union", response=Union[int, UserModel])
def check_union(request, q: int):
    if q == 0:
        return 1
    if q == 1:
        return User(1, "John", "Password")
    return "invalid"


@router.get("/check_set_header")
def check_set_header(request, response: HttpResponse):
    response["Cache-Control"] = "no-cache"
    return 1


@router.get("/check_set_cookie")
def check_set_cookie(request, set: bool, response: HttpResponse):
    if set:
        response.set_cookie("test", "me")
    return 1


@router.get("/check_del_cookie")
def check_del_cookie(request, response: HttpResponse):
    response.delete_cookie("test")
    return 1


client = TestClient(router)


@pytest.mark.parametrize(
    "path,expected_response",
    [
        ("/check_int", 1),
        ("/check_model", {"id": 1, "user_name": "John"}),  # the password is skipped
        (
            "/check_list_model",
            [{"id": 1, "user_name": "John"}],
        ),  # the password is skipped
        ("/check_model", {"id": 1, "user_name": "John"}),  # the password is skipped
        ("/check_model_alias", {"id": 1, "userName": "John"}),  # result is camelCase
        ("/check_union?q=0", 1),
        ("/check_union?q=1", {"id": 1, "user_name": "John"}),
    ],
)
def test_responses(path, expected_response):
    response = client.get(path)
    assert response.status_code == 200, response.content
    assert response.json() == expected_response
    assert response.data == response.data == expected_response  # Ensures cache works


def test_validates():
    with pytest.raises(ValidationError):
        client.get("/check_int2")

    with pytest.raises(ValidationError):
        client.get("/check_union?q=2")


def test_set_header():
    response = client.get("/check_set_header")
    assert response.status_code == 200
    assert response.content == b"1"
    assert response["Cache-Control"] == "no-cache"


def test_set_cookie():
    response = client.get("/check_set_cookie?set=0")
    assert "test" not in response.cookies

    response = client.get("/check_set_cookie?set=1")
    cookie = response.cookies.get("test")
    assert cookie
    assert cookie.value == "me"


def test_del_cookie():
    response = client.get("/check_del_cookie")
    cookie = response.cookies.get("test")
    assert cookie
    assert cookie["expires"] == "Thu, 01 Jan 1970 00:00:00 GMT"
    assert cookie["max-age"] == 0


def test_ipv4address_encoding():
    data = {"ipv4": IPv4Address("127.0.0.1")}
    response = Response(data)
    response_data = json.loads(response.content)
    assert response_data["ipv4"] == str(data["ipv4"])


def test_ipv6address_encoding():
    data = {"ipv6": IPv6Address("::1")}
    response = Response(data)
    response_data = json.loads(response.content)
    assert response_data["ipv6"] == str(data["ipv6"])


def test_enum_encoding():
    data = {"enum": MyEnum.first}
    response = Response(data)
    response_data = json.loads(response.content)
    assert response_data["enum"] == str(data["enum"])


def test_pydantic_url():
    data = {"url": Url("https://django-ninja.dev/")}
    response = Response(data)
    response_data = json.loads(response.content)
    assert response_data == {"url": "https://django-ninja.dev/"}


def test_pydantic_multi_host_url():
    url = MultiHostUrl("postgresql://db1:5432,db2:5432/app")
    response = Response({"url": url})
    assert json.loads(response.content) == {"url": "postgresql://db1:5432,db2:5432/app"}


def test_pydantic_httpurl():
    data = {"url": HttpUrl("https://django-ninja.dev/")}
    response = Response(data)
    response_data = json.loads(response.content)
    assert response_data == {"url": "https://django-ninja.dev/"}


class HttpUrlSchema(BaseModel):
    url: HttpUrl


@router.get("/check_httpurl", response=HttpUrlSchema)
def check_httpurl(request):
    return HttpUrlSchema(url="https://django-ninja.dev/")


def test_pydantic_httpurl_schema():
    response = client.get("/check_httpurl")
    assert response.status_code == 200
    assert response.json() == {"url": "https://django-ninja.dev/"}


@dataclass
class Tagged:
    tags: set[str] = field(default_factory=lambda: {"a"})


@pytest.mark.parametrize(
    "type_,value,expected",
    [
        (set[int], {1}, [1]),
        (frozenset[str], frozenset(["a"]), ["a"]),
        (deque[int], deque([1, 2]), [1, 2]),
        (set[HttpUrl], {"https://django-ninja.dev/"}, ["https://django-ninja.dev/"]),
        (bytes, b"abc", "abc"),
        (Path, Path("a.txt"), "a.txt"),
        (time, time(1, 2, tzinfo=timezone.utc), "01:02:00Z"),
        (SecretStr, SecretStr("password"), "**********"),
        (Tagged, Tagged(), {"tags": ["a"]}),
    ],
)
def test_pydantic_types_in_response(type_, value, expected):
    api = NinjaAPI()

    @api.get("/value", response=type_)
    def get_value(request):
        return value

    @api.get("/nested", response={200: dict[str, type_]})
    def get_nested(request):
        return {"value": value}

    client = TestClient(api)
    assert client.get("/value").json() == expected
    assert client.get("/nested").json() == {"value": expected}


def test_unknown_type_is_not_serializable():
    class Unknown:
        pass

    with pytest.raises(TypeError, match="Object of type Unknown is not JSON"):
        Response({"value": Unknown()})
