from typing import Optional

import pytest
from django.conf import settings
from django.test import Client, override_settings
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.urls import path

from ninja import Form, NinjaAPI, Schema
from ninja.patch_dict import PatchDict
from ninja.testing import TestClient

api = NinjaAPI()

client = TestClient(api)


class SomeSchema(Schema):
    name: str
    age: int
    category: Optional[str] = None


class OtherSchema(SomeSchema):
    other: str
    category: Optional[list[str]] = None


@api.patch("/patch")
def patch(request, payload: PatchDict[SomeSchema]):
    return {"payload": payload, "type": str(type(payload))}


@api.patch("/patch-inherited")
def patch_inherited(request, payload: PatchDict[OtherSchema]):
    return {"payload": payload, "type": str(type(payload))}


@pytest.mark.parametrize(
    "input,output",
    [
        ({"name": "foo"}, {"name": "foo"}),
        ({"age": "1"}, {"age": 1}),
        ({}, {}),
        ({"wrong_param": 1}, {}),
        ({"age": None}, {"age": None}),
    ],
)
def test_patch_calls(input: dict, output: dict):
    response = client.patch("/patch", json=input)
    assert response.json() == {"payload": output, "type": "<class 'dict'>"}


def test_schema():
    "Checking that json schema properties are all optional"
    schema = api.get_openapi_schema()
    assert schema["components"]["schemas"]["SomeSchemaPatch"] == {
        "title": "SomeSchemaPatch",
        "type": "object",
        "properties": {
            "name": {
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "title": "Name",
            },
            "age": {
                "anyOf": [{"type": "integer"}, {"type": "null"}],
                "title": "Age",
            },
            "category": {
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "title": "Category",
            },
        },
    }


def test_patch_inherited():
    input = {"other": "any", "category": ["cat1", "cat2"]}
    expected_output = {"payload": input, "type": "<class 'dict'>"}

    response = client.patch("/patch-inherited", json=input)
    assert response.json() == expected_output


def test_inherited_schema():
    "Checking that json schema properties for inherited schemas are ok"
    schema = api.get_openapi_schema()
    assert schema["components"]["schemas"]["OtherSchemaPatch"] == {
        "title": "OtherSchemaPatch",
        "type": "object",
        "properties": {
            "name": {
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "title": "Name",
            },
            "age": {
                "anyOf": [{"type": "integer"}, {"type": "null"}],
                "title": "Age",
            },
            "other": {
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "title": "Other",
            },
            "category": {
                "anyOf": [
                    {
                        "items": {
                            "type": "string",
                        },
                        "type": "array",
                    },
                    {"type": "null"},
                ],
                "title": "Category",
            },
        },
    }


class FormPatchSchema(SomeSchema):
    tags: list[str]


@api.patch("/patch-form")
def patch_form(request, payload: Form[PatchDict[FormPatchSchema]]):
    return {"payload": payload, "type": str(type(payload))}


@pytest.mark.parametrize(
    "data,expected",
    [
        ({"age": "42"}, {"age": 42}),
        ({"category": ""}, {"category": ""}),
        ({"tags": ["first", "second"]}, {"tags": ["first", "second"]}),
        ({}, {}),
    ],
)
def test_patch_form_multipart(data, expected):
    urlconf = type("FormPatchURLConf", (), {"urlpatterns": [path("", api.urls)]})()
    with override_settings(
        ROOT_URLCONF=urlconf,
        MIDDLEWARE=[
            *settings.MIDDLEWARE,
            "ninja.compatibility.files.fix_request_files_middleware",
        ],
    ):
        response = Client().patch(
            "/patch-form",
            data=encode_multipart(BOUNDARY, data),
            content_type=MULTIPART_CONTENT,
        )

    assert response.status_code == 200, response.content
    assert response.json() == {"payload": expected, "type": "<class 'dict'>"}


def test_patch_form_bad_value():
    response = client.patch("/patch-form", data={"age": "not an integer"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["form", "age"]


def test_patch_form_openapi():
    body = api.get_openapi_schema(path_prefix="")["paths"]["/patch-form"]["patch"][
        "requestBody"
    ]
    schema = body["content"]["application/x-www-form-urlencoded"]["schema"]
    assert set(schema["properties"]) == {"name", "age", "category", "tags"}
    assert "required" not in schema
