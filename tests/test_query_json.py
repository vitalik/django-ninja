from typing import Optional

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


def test_direct_json_query_param():
    response = client.get(
        "/person", query_params={"q": '{"pet":{"nicknames":["Dot"]}}'}
    )
    assert response.status_code == 200, response.content
    assert response.json() == {"pet": {"nicknames": ["Dot"]}}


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
