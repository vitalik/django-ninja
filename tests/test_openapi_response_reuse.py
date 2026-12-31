"""
Operations that respond with the same type share its generated JSON schema, which
must not be noticeable in the document.
"""

from typing import Annotated, Literal, Union
from unittest import mock

from pydantic import Field

from ninja import NinjaAPI, Schema
from ninja.schema import NinjaGenerateJsonSchema


class Item(Schema):
    item_id: int = Field(alias="itemId")


class Error(Schema):
    detail: str


def openapi_schemas(*responses, **options):
    "The document and, for each response type, the schema of an operation with it"
    api = NinjaAPI()
    for i, response in enumerate(responses):
        api.get(f"/{i}", response=response, operation_id=f"op{i}", **options)(
            lambda request: None
        )
    document = api.get_openapi_schema(path_prefix="")
    return document, [
        path["get"]["responses"][200]["content"]["application/json"]["schema"]
        for path in document["paths"].values()
    ]


def test_response_type_is_generated_once():
    item = {200: Item, 404: Error}
    with mock.patch.object(
        NinjaGenerateJsonSchema,
        "generate",
        autospec=True,
        side_effect=NinjaGenerateJsonSchema.generate,
    ) as generate:
        document, schemas = openapi_schemas(item, item, list[Item], list[Item])

    assert generate.call_count == 3  # Item, Error, list[Item]
    assert not document._json_schemas  # not kept in memory
    ref = {"$ref": "#/components/schemas/Item"}
    items = {"items": ref, "title": "Response", "type": "array"}
    assert schemas == [ref, ref, items, items]
    assert list(document["components"]["schemas"]) == ["Item", "Error"]


def test_equal_types_with_different_schemas_are_kept_apart():
    ab, ba = Literal["a", "b"], Literal["b", "a"]
    assert ab == ba
    assert [s["enum"] for s in openapi_schemas(ab, ba)[1]] == [["a", "b"], ["b", "a"]]

    int_str, str_int = Union[int, str], Union[str, int]
    assert int_str == str_int
    assert [
        [option["type"] for option in schema["anyOf"]]
        for schema in openapi_schemas(int_str, str_int)[1]
    ] == [["integer", "string"], ["string", "integer"]]

    x, y = (Annotated[int, Field(description=text)] for text in "xy")
    assert [s.get("description") for s in openapi_schemas(x, y, int)[1]] == [
        "x",
        "y",
        None,
    ]


def test_by_alias_is_kept_apart():
    api = NinjaAPI()
    api.get("/alias", response=Item, by_alias=True)(lambda request: None)
    api.get("/name", response=Item, by_alias=False)(lambda request: None)

    # The definitions of the last operation win, as they have the same name
    item = api.get_openapi_schema(path_prefix="")["components"]["schemas"]["Item"]
    assert list(item["properties"]) == ["item_id"]


def test_openapi_extra_does_not_change_other_operations():
    api = NinjaAPI()
    extra = {"content": {"application/json": {"schema": {"description": "extra"}}}}
    for path, openapi_extra in (("/a", {"responses": {200: extra}}), ("/b", None)):
        api.get(path, response=list[Item], openapi_extra=openapi_extra)(
            lambda request: None
        )

    paths = api.get_openapi_schema(path_prefix="")["paths"]
    a, b = (
        paths[path]["get"]["responses"][200]["content"]["application/json"]["schema"]
        for path in ("/a", "/b")
    )
    assert a["description"] == "extra"
    assert "description" not in b
