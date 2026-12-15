from typing import Optional

import pytest
from pydantic import Json

from ninja import NinjaAPI, Query, Schema
from ninja.testing import TestClient

api = NinjaAPI()
client = TestClient(api)


class Pet(Schema):
    nicknames: list[str]


class Person(Schema):
    pet: Optional[Pet]


class Filters(Schema):
    q: Json[Person]
    scores: Json[list[int]]
    tags: list[str]


@api.get("/filters")
def filters(request, params: Query[Filters]):
    return params.model_dump()


@api.get("/person")
def person(request, q: Query[Json[Person]]):
    return q.model_dump()


@pytest.mark.parametrize("payload", ['{"pet":{"nicknames":["Dot"]}}', '{"pet":null}'])
def test_direct_json_query_param(payload):
    response = client.get("/person", query_params={"q": payload})
    assert response.status_code == 200, response.content
    assert response.json()["pet"] == (
        {"nicknames": ["Dot"]} if "nicknames" in payload else None
    )


def test_json_query_fields_are_not_flattened_or_parsed_as_repeated_params():
    response = client.get(
        "/filters",
        query_params={
            "q": '{"pet":{"nicknames":["Dot"]}}',
            "scores": "[1,2]",
            "tags": ["local", "test"],
        },
    )
    assert response.status_code == 200, response.content
    assert response.json() == {
        "q": {"pet": {"nicknames": ["Dot"]}},
        "scores": [1, 2],
        "tags": ["local", "test"],
    }


def test_invalid_json_query_field_reports_json_error():
    response = client.get("/person", query_params={"q": "not JSON"})
    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["type"] == "json_invalid"
    assert error["loc"] == ["query", "q"]


def test_json_query_parameters_keep_string_openapi_schema():
    schema = api.get_openapi_schema(path_prefix="")
    assert {
        p["name"]: p["schema"]["type"]
        for p in schema["paths"]["/filters"]["get"]["parameters"]
    } == {"q": "string", "scores": "string", "tags": "array"}
