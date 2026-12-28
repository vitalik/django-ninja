from typing import Annotated, Optional

import pytest
from django.http import QueryDict  # noqa
from pydantic import AfterValidator, BaseModel, Field, conlist

from ninja import Body, Form, Query, Router, Schema
from ninja.testing import TestClient

router = Router()


@router.post("/list1")
def listview1(
    request,
    query: list[int] = Query(...),
    form: list[int] = Form(...),
):
    return {
        "query": query,
        "form": form,
    }


@router.post("/list2")
def listview2(
    request,
    body: list[int],
    query: list[int] = Query(...),
):
    return {
        "query": query,
        "body": body,
    }


class BodyModel(BaseModel):
    x: int
    y: int


@router.post("/list3")
def listview3(request, body: list[BodyModel]):
    return {
        "body": body,
    }


@router.post("/list-default")
def listviewdefault(request, body: list[int] = [1]):  # noqa: B006
    # By default list[anything] is treated for body
    return {
        "body": body,
    }


class Filters(Schema):
    tags: list[str] = []
    other_tags: list[str] = Field([], alias="other_tags_alias")


@router.post("/list4")
def listview4(
    request,
    filters: Filters = Query(...),
):
    return {
        "filters": filters,
    }


class ConListSchema(Schema):
    query: conlist(int, min_length=1)


class Data(Schema):
    data: ConListSchema


@router.post("/list5")
def listview5(
    request,
    body: conlist(int, min_length=1) = Body(...),
    a_query: Data = Query(...),
):
    return {
        "query": a_query.data.query,
        "body": body,
    }


@router.post("/list6")
def listview6(
    request,
    object_id: list[int] = Query(None, alias="id"),
):
    return {"query": object_id}


@router.post("/list7")
def listview7(
    request,
    query: Annotated[list[int], Field(max_length=3)] = Query(...),
    form: Annotated[list[int], Field(max_length=3)] = Form(...),
):
    return {
        "query": query,
        "form": form,
    }


@router.post("/list8")
def listview8(
    request,
    query: Annotated[list[int], Field(max_length=3), Query()],
    sorted_query: Annotated[list[int], AfterValidator(sorted)] = Query(...),
    optional_query: Optional[Annotated[list[int], Field(max_length=3)]] = Query(None),
):
    return {
        "query": query,
        "sorted_query": sorted_query,
        "optional_query": optional_query,
    }


@router.post("/list9")
def listview9(request, body: Annotated[list[int], Field(max_length=3)]):
    # Same as list[anything], an annotated list is treated for body by default
    return {
        "body": body,
    }


client = TestClient(router)


@pytest.mark.parametrize(
    # fmt: off
    "path,kwargs,expected_response",
    [
        (
            "/list1?query=1&query=2",
            dict(data=QueryDict("form=3&form=4")),
            {"query": [1, 2], "form": [3, 4]},
        ),
        (
            "/list2?query=1&query=2",
            dict(json=[5, 6]),
            {"query": [1, 2], "body": [5, 6]},
        ),
        (
            "/list3",
            dict(json=[{"x": 1, "y": 1}]),
            {"body": [{"x": 1, "y": 1}]},
        ),
        (
            "/list-default",
            {},
            {"body": [1]},
        ),
        (
            "/list-default",
            dict(json=[1, 2]),
            {"body": [1, 2]},
        ),
        (
            "/list4?tags=a&tags=b&other_tags_alias=a&other_tags_alias=b",
            {},
            {"filters": {"tags": ["a", "b"], "other_tags": ["a", "b"]}},
        ),
        (
            "/list4?tags=abc&other_tags_alias=abc",
            {},
            {"filters": {"tags": ["abc"], "other_tags": ["abc"]}},
        ),
        (
            "/list4",
            {},
            {"filters": {"tags": [], "other_tags": []}},
        ),
        (
            "/list5?query=1&query=2",
            dict(json=[5, 6]),
            {"query": [1, 2], "body": [5, 6]},
        ),
        (
            "/list6?id=1&id=2",
            {},
            {"query": [1, 2]},
        ),
        (
            "/list7?query=1&query=2",
            dict(data=QueryDict("form=3&form=4")),
            {"query": [1, 2], "form": [3, 4]},
        ),
        (
            "/list7?query=1",
            dict(data=QueryDict("form=3")),
            {"query": [1], "form": [3]},
        ),
        (
            "/list8?query=1&query=2&sorted_query=2&sorted_query=1",
            {},
            {"query": [1, 2], "sorted_query": [1, 2], "optional_query": None},
        ),
        (
            "/list8?query=1&sorted_query=2&optional_query=3&optional_query=4",
            {},
            {"query": [1], "sorted_query": [2], "optional_query": [3, 4]},
        ),
        (
            "/list9",
            dict(json=[5, 6]),
            {"body": [5, 6]},
        ),
    ],
    # fmt: on
)
def test_list(path, kwargs, expected_response):
    response = client.post(path, **kwargs)
    assert response.status_code == 200, response.content
    assert response.json() == expected_response


def test_annotated_list_constraints():
    response = client.post(
        "/list7?query=1&query=2&query=3&query=4", data=QueryDict("form=3&form=4")
    )
    assert response.status_code == 422, response.content
    assert response.json()["detail"] == [
        {
            "type": "too_long",
            "loc": ["query", "query"],
            "msg": "List should have at most 3 items after validation, not 4",
            "ctx": {"field_type": "List", "max_length": 3, "actual_length": 4},
        }
    ]
