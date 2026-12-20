import importlib
from sys import version_info
from typing import Annotated, Any, Literal, Optional, Union

import pytest
from django.test import override_settings
from pydantic import Field
from pydantic.errors import PydanticSchemaGenerationError

from ninja import NinjaAPI, Schema
from ninja.constants import NOT_SET
from ninja.errors import ConfigError
from ninja.operation import Operation
from ninja.pagination import (
    LimitOffsetPagination,
    PageNumberPagination,
    PaginationBase,
    _find_collection_response,
    make_response_paginated,
    paginate,
)
from ninja.testing import TestClient

api = NinjaAPI()


ITEMS = list(range(100))


class PageNumberIn(Schema):
    page: Optional[int] = None


class PageNumberOut(Schema):
    count: int
    next: Optional[str]
    previous: Optional[str]
    results: list[Any]


class AssignedSchemaPagination(PageNumberPagination):
    """Assign unrelated Schema subclasses, as in issue #1873."""

    items_attribute = "results"
    Input = PageNumberIn
    Output = PageNumberOut

    def paginate_queryset(self, items, pagination: PageNumberIn, **params):
        return {
            "results": items[:5],
            "count": self._items_count(items),
            "next": None,
            "previous": None,
        }


class CustomPagination(PaginationBase):
    # only offset param, defaults to 5 per page
    class Input(Schema):
        skip: int

    class Output(Schema):
        items: list[Any]
        count: str
        skip: int

    def paginate_queryset(self, items, pagination: Input, **params):
        skip = pagination.skip
        return {
            "items": items[skip : skip + 5],
            "count": "many",
            "skip": skip,
        }


class NoOutputPagination(PaginationBase):
    # Outputs items without count attribute
    class Input(Schema):
        skip: int

    Output = None

    def paginate_queryset(self, items, pagination: Input, **params):
        skip = pagination.skip
        return items[skip : skip + 5]


class ResultsPaginator(PaginationBase):
    "Use 'results' instead of 'items' for the output"

    class Input(Schema):
        skip: int

    class Output(Schema):
        results: list[int]
        count: int
        skip: int

    items_attribute: str = "results"

    def paginate_queryset(self, items, pagination: Input, **params):
        skip = pagination.skip
        return {
            "results": items[skip : skip + 5],
            "count": self._items_count(items),
            "skip": skip,
        }


class NextPrevPagination(PaginationBase):
    # only offset param, defaults to 5 per page
    class Input(Schema):
        skip: int

    class Output(Schema):
        items: list[Any]
        next: str = None
        prev: str = None

    def paginate_queryset(self, items, pagination: Input, request, **params):
        skip = pagination.skip
        prev_skip = skip - 5
        if prev_skip < 0:
            prev_skip = 0
        return {
            "items": items[skip : skip + 5],
            "next": request.build_absolute_uri(f"?skip={skip + 5}"),
            "prev": request.build_absolute_uri(f"?skip={prev_skip}"),
        }


class CustomItemsLimitOffsetPagination(LimitOffsetPagination):
    """Minimal LimitOffsetPagination with custom items_attribute."""

    items_attribute = "results"

    class Output(Schema):
        results: list[int]
        count: int


class CustomItemsPageNumberPagination(PageNumberPagination):
    """Minimal PageNumberPagination with custom items_attribute."""

    items_attribute = "results"

    class Output(Schema):
        results: list[int]
        count: int


class NoPagination(PaginationBase):
    """
    Pagination class that returns all records without slicing.
    Does not define its own Input - uses empty PaginationBase.Input.
    This reproduces bug from https://github.com/vitalik/django-ninja/issues/1564
    """

    def paginate_queryset(self, items, pagination: PaginationBase.Input, **params):
        return {
            "count": self._items_count(items),
            "items": items,
        }


@api.get("/items_1", response=list[int])
@paginate  # WITHOUT brackets (should use default pagination)
def items_1(request, **kwargs):
    return ITEMS


@api.get("/items_2", response=list[int])
@paginate()  # with brackets (should use default pagination)
def items_2(request, someparam: int = 0, **kwargs):
    # also having custom param `someparam` - that should not be lost
    return ITEMS


@api.get("/items_3", response=list[int])
@paginate(CustomPagination)
def items_3(request, **kwargs):
    return ITEMS


@api.get("/items_4", response=list[int])
@paginate(PageNumberPagination, page_size=10)
def items_4(request, **kwargs):
    return ITEMS


@api.get("/items_5", response=list[int])
@paginate(PageNumberPagination, page_size=10)
def items_5(request):
    return ITEMS


@api.get("/items_6", response={101: int, 200: list[Any]})
@paginate(PageNumberPagination, page_size=10, pass_parameter="page_info")
def items_6(request, **kwargs):
    return ITEMS + [kwargs["page_info"]]


@api.get("/items_7", response=list[int])
@paginate(NoOutputPagination)
def items_7(request):
    return list(range(15))


@api.get("/items_8", response=list[int])
@paginate(ResultsPaginator)
def items_8(request):
    return list(range(1000))


@api.get("/items_9", response=list[int])
@paginate(NextPrevPagination)
def items_9(request):
    return list(range(100))


@api.get("/items_10", response=list[int])
@paginate(PageNumberPagination, page_size=10, max_page_size=20)
def items_10(request):
    return ITEMS


@api.get("/items_11", response=list[int])
@paginate(CustomItemsLimitOffsetPagination)
def items_11(request):
    return list(range(100))


@api.get("/items_12", response=list[int])
@paginate(CustomItemsPageNumberPagination)
def items_12(request):
    return list(range(100))


@api.get("/items_no_pagination", response=list[int])
@paginate(NoPagination)
def items_no_pagination(request):
    return ITEMS


client = TestClient(api)


def test_case1():
    response = client.get("/items_1?limit=10").json()
    assert response == {"items": ITEMS[:10], "count": 100}

    schema = api.get_openapi_schema()["paths"]["/api/items_1"]["get"]
    # print(schema)
    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "limit",
            "schema": {
                "title": "Limit",
                "default": 100,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "offset",
            "schema": {
                "title": "Offset",
                "default": 0,
                "minimum": 0,
                "type": "integer",
            },
            "required": False,
        },
    ]


def test_case2():
    response = client.get("/items_2?limit=10").json()
    assert response == {"items": ITEMS[:10], "count": 100}

    schema = api.get_openapi_schema()["paths"]["/api/items_2"]["get"]
    # print(schema["parameters"])
    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "someparam",
            "schema": {"default": 0, "title": "Someparam", "type": "integer"},
            "required": False,
        },
        {
            "in": "query",
            "name": "limit",
            "schema": {
                "title": "Limit",
                "default": 100,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "offset",
            "schema": {
                "title": "Offset",
                "default": 0,
                "minimum": 0,
                "type": "integer",
            },
            "required": False,
        },
    ]


def test_case3():
    response = client.get("/items_3?skip=5").json()
    assert response == {"items": ITEMS[5:10], "count": "many", "skip": 5}

    schema = api.get_openapi_schema()["paths"]["/api/items_3"]["get"]
    # print(schema)
    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "skip",
            "schema": {"title": "Skip", "type": "integer"},
            "required": True,
        }
    ]


def test_case4():
    response = client.get("/items_4?page=2").json()
    assert response == {"items": ITEMS[10:20], "count": 100}

    schema = api.get_openapi_schema()["paths"]["/api/items_4"]["get"]
    # print(schema)
    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "page",
            "schema": {
                "title": "Page",
                "default": 1,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "page_size",
            "schema": {
                "anyOf": [{"minimum": 1, "type": "integer"}, {"type": "null"}],
                "title": "Page Size",
            },
            "required": False,
        },
    ]


def test_case4_page_size():
    response = client.get("/items_4?page=2&page_size=20").json()
    assert response == {"items": ITEMS[20:40], "count": 100}

    schema = api.get_openapi_schema()["paths"]["/api/items_4"]["get"]
    # print(schema)
    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "page",
            "schema": {
                "title": "Page",
                "default": 1,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "page_size",
            "schema": {
                "anyOf": [{"minimum": 1, "type": "integer"}, {"type": "null"}],
                "title": "Page Size",
            },
            "required": False,
        },
    ]


def test_case4_no_page_param():
    response = client.get("/items_4?page_size=20").json()
    assert response == {"items": ITEMS[0:20], "count": 100}

    schema = api.get_openapi_schema()["paths"]["/api/items_4"]["get"]
    # print(schema)
    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "page",
            "schema": {
                "title": "Page",
                "default": 1,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "page_size",
            "schema": {
                "anyOf": [{"minimum": 1, "type": "integer"}, {"type": "null"}],
                "title": "Page Size",
            },
            "required": False,
        },
    ]


def test_case4_out_of_range():
    response = client.get("/items_4?page=2&page_size=100").json()
    assert response == {"items": [], "count": 100}

    schema = api.get_openapi_schema()["paths"]["/api/items_4"]["get"]
    # print(schema)
    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "page",
            "schema": {
                "title": "Page",
                "default": 1,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "page_size",
            "schema": {
                "anyOf": [{"minimum": 1, "type": "integer"}, {"type": "null"}],
                "title": "Page Size",
            },
            "required": False,
        },
    ]


def test_case5_no_kwargs():
    response = client.get("/items_5?page=2").json()
    assert response == {"items": ITEMS[10:20], "count": 100}

    schema = api.get_openapi_schema()["paths"]["/api/items_5"]["get"]

    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "page",
            "schema": {
                "title": "Page",
                "default": 1,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "page_size",
            "schema": {
                "anyOf": [{"minimum": 1, "type": "integer"}, {"type": "null"}],
                "title": "Page Size",
            },
            "required": False,
        },
    ]


def test_case6_pass_param_kwargs():
    page = 11
    response = client.get(f"/items_6?page={page}").json()
    assert response == {"items": [{"page": 11, "page_size": None}], "count": 101}

    schema = api.get_openapi_schema()["paths"]["/api/items_6"]["get"]

    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "page",
            "schema": {
                "title": "Page",
                "default": 1,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "page_size",
            "schema": {
                "anyOf": [{"minimum": 1, "type": "integer"}, {"type": "null"}],
                "title": "Page Size",
            },
            "required": False,
        },
    ]


def test_case7():
    response = client.get("/items_7?skip=10").json()
    assert response == [10, 11, 12, 13, 14]

    schema = api.get_openapi_schema()["paths"]["/api/items_7"]["get"]
    response = schema["responses"][200]["content"]["application/json"]["schema"]

    assert response == {
        "title": "Response",
        "type": "array",
        "items": {"type": "integer"},
    }


def test_case8():
    response = client.get("/items_8?skip=5").json()
    assert response == {"results": [5, 6, 7, 8, 9], "count": 1000, "skip": 5}


def test_case9():
    response = client.get("/items_9?skip=5").json()
    assert response == {
        "items": [5, 6, 7, 8, 9],
        "next": "http://testlocation/?skip=10",
        "prev": "http://testlocation/?skip=0",
    }


def test_case10_max_page_size():
    response = client.get("/items_10?page=2&page_size=30").json()
    assert response == {"items": ITEMS[20:40], "count": 100}

    schema = api.get_openapi_schema()["paths"]["/api/items_10"]["get"]

    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "page",
            "schema": {
                "title": "Page",
                "default": 1,
                "minimum": 1,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "page_size",
            "schema": {
                "anyOf": [{"minimum": 1, "type": "integer"}, {"type": "null"}],
                "title": "Page Size",
            },
            "required": False,
        },
    ]


@override_settings(NINJA_PAGINATION_MAX_LIMIT=1000)
def test_10_max_limit_set():
    # reload to apply django settings
    from ninja import conf, pagination

    importlib.reload(conf)
    importlib.reload(pagination)
    new_api = NinjaAPI()
    new_client = TestClient(new_api)

    @new_api.get("/items_10", response=list[int])
    @paginate  # LimitOffsetPagination is set as default
    def items_10(request, **kwargs):
        return ITEMS

    response = new_client.get("/items_10?limit=1000").json()
    assert response == {"items": ITEMS[:1000], "count": 100}

    schema = new_api.get_openapi_schema()["paths"]["/api/items_10"]["get"]
    # print(schema)
    assert schema["parameters"] == [
        {
            "in": "query",
            "name": "limit",
            "schema": {
                "title": "Limit",
                "default": 100,
                "minimum": 1,
                "maximum": 1000,
                "type": "integer",
            },
            "required": False,
        },
        {
            "in": "query",
            "name": "offset",
            "schema": {
                "title": "Offset",
                "default": 0,
                "minimum": 0,
                "type": "integer",
            },
            "required": False,
        },
    ]


@override_settings(NINJA_PAGINATION_MAX_LIMIT=1000)
def test_11_max_limit_set_and_exceeded():
    # reload to apply django settings
    from ninja import conf, pagination

    importlib.reload(conf)
    importlib.reload(pagination)
    new_api = NinjaAPI()
    new_client = TestClient(new_api)

    @new_api.get("/items_11", response=list[int])
    @paginate  # LimitOffsetPagination is set as default
    def items_11(request, **kwargs):
        return ITEMS

    response = new_client.get("/items_11?limit=1001").json()
    assert response == {
        "detail": [
            {
                "ctx": {"le": 1000},
                "loc": ["query", "limit"],
                "msg": "Input should be less than or equal to 1000",
                "type": "less_than_equal",
            }
        ]
    }


def test_limit_offset_per_endpoint_max_limit():
    new_api = NinjaAPI()
    new_client = TestClient(new_api)

    @new_api.get("/items_capped", response=list[int])
    @paginate(LimitOffsetPagination, max_limit=50)
    def items_capped(request, **kwargs):
        return ITEMS

    # client requests more than allowed -> silently clamped to 50
    response = new_client.get("/items_capped?limit=500").json()
    assert response == {"items": ITEMS[:50], "count": 100}

    # client requests under the cap -> pass-through
    response = new_client.get("/items_capped?limit=30").json()
    assert response == {"items": ITEMS[:30], "count": 100}


def test_case11():
    response = client.get("/items_11").json()
    assert response == {"results": list(range(100)), "count": 100}


def test_case12():
    response = client.get("/items_12").json()
    assert response == {"results": list(range(100)), "count": 100}


def test_config_error_None():
    with pytest.raises(ConfigError):

        @api.get("/invalid1", response={200: None})
        @paginate
        def invalid1(request):
            pass


def test_config_error_NOT_SET():
    with pytest.raises(ConfigError):

        @api.get("/invalid2")
        @paginate
        def invalid2(request):
            pass


@pytest.mark.skipif(version_info < (3, 11), reason="Not needed at this Python version")
def test_pagination_works_with_unnamed_classes():
    """
    This test lets you check that the typing.Any case handled in `ninja.pagination.make_response_paginated`
    works for Python>=3.11, as a typing.Any does possess the __name__ attribute past that version
    """
    operation = Operation("/whatever", ["GET"], lambda: None, response=list[int])
    operation.response_models[200].__annotations__["response"] = list[object()]
    with pytest.raises(
        PydanticSchemaGenerationError
    ):  # It does fail after we passed the logic that we are testing
        make_response_paginated(LimitOffsetPagination, operation)


def test_no_pagination_without_query_params():
    """
    Test that NoPagination works without any query parameters.
    Reproduces bug from https://github.com/vitalik/django-ninja/issues/1564

    NoPagination doesn't define any Input fields (uses empty PaginationBase.Input),
    so it should NOT require any query parameters.
    """
    response = client.get("/items_no_pagination")
    if response.status_code != 200:
        print(f"Status: {response.status_code}")
        print(f"Response: {response.json()}")
    assert response.status_code == 200
    result = response.json()
    assert result == {"count": 100, "items": ITEMS}

    # Check OpenAPI schema - should have no required parameters
    schema = api.get_openapi_schema()["paths"]["/api/items_no_pagination"]["get"]
    params = schema.get("parameters", [])

    # If there are any parameters, they should all be optional
    for param in params:
        assert param.get("required", False) is False, (
            f"Parameter {param['name']} should not be required"
        )


def test_find_collection_response_skips_none_and_not_set():
    """Test that _find_collection_response skips None and NOT_SET response models."""

    class ItemSchema(Schema):
        id: int

    # Create operation with a collection response
    operation = Operation("/test", ["GET"], lambda: None, response=list[ItemSchema])

    # Manually add None and NOT_SET response models before the collection one
    original_200 = operation.response_models[200]
    operation.response_models = {
        204: None,  # Should be skipped
        404: NOT_SET,  # Should be skipped
        200: original_200,  # Collection type - should be found
    }

    # Should find the collection response at 200, skipping 204 and 404
    status_code, item_schema = _find_collection_response(operation)
    assert status_code == 200
    assert item_schema is ItemSchema


def test_find_collection_response_raises_when_no_collection():
    """Test that _find_collection_response raises ConfigError when no collection response."""

    class ItemSchema(Schema):
        id: int

    # Create operation with a non-collection response
    operation = Operation("/test", ["GET"], lambda: None, response=ItemSchema)

    # Should raise ConfigError since ItemSchema is not a collection
    with pytest.raises(ConfigError, match="no collection response"):
        _find_collection_response(operation)


class Foo1(Schema):
    id: int
    kind: Literal["foo1"]


class Foo2(Schema):
    id: int
    kind: Literal["foo2"]


class Bar1(Schema):
    id: int
    kind: Literal["bar1"]


class Bar2(Schema):
    id: int
    kind: Literal["bar2"]


FooUnion = Annotated[Union[Foo1, Foo2], Field(discriminator="kind")]
BarUnion = Annotated[Union[Bar1, Bar2], Field(discriminator="kind")]


def _paged_response_ref(schema, path):
    content = schema["paths"][path]["get"]["responses"][200]["content"]
    return content["application/json"]["schema"]["$ref"]


def test_paginated_unions_get_their_own_schemas():
    """
    Each paginated union gets its own Paged schema in OpenAPI instead of
    all of them sharing (and overwriting) "PagedAnnotated" / "PagedUnion".
    https://github.com/vitalik/django-ninja/issues/1308
    """
    api = NinjaAPI(urls_namespace="paginated_unions")

    @api.get("/foos", response=list[FooUnion])
    @paginate
    def foos(request):
        return [{"id": 1, "kind": "foo1"}, {"id": 2, "kind": "foo2"}]

    @api.get("/bars", response=list[BarUnion])
    @paginate
    def bars(request):
        return [{"id": 3, "kind": "bar2"}]

    @api.get("/foo1-or-bar1", response=list[Union[Foo1, Bar1]])
    @paginate
    def foo1_or_bar1(request):
        return []

    @api.get("/foo2-or-bar2", response=list[Union[Foo2, Bar2]])
    @paginate
    def foo2_or_bar2(request):
        return []

    @api.get("/optional-foo1", response=list[Optional[Foo1]])
    @paginate
    def optional_foo1(request):
        return [None]

    @api.get("/optional-bar1", response=list[Optional[Bar1]])
    @paginate
    def optional_bar1(request):
        return []

    schema = api.get_openapi_schema(path_prefix="")
    refs = {
        path: _paged_response_ref(schema, path)
        for path in (
            "/foos",
            "/bars",
            "/foo1-or-bar1",
            "/foo2-or-bar2",
            "/optional-foo1",
            "/optional-bar1",
        )
    }
    assert refs == {
        "/foos": "#/components/schemas/PagedFoo1OrFoo2",
        "/bars": "#/components/schemas/PagedBar1OrBar2",
        "/foo1-or-bar1": "#/components/schemas/PagedFoo1OrBar1",
        "/foo2-or-bar2": "#/components/schemas/PagedFoo2OrBar2",
        "/optional-foo1": "#/components/schemas/PagedFoo1OrNone",
        "/optional-bar1": "#/components/schemas/PagedBar1OrNone",
    }

    components = schema["components"]["schemas"]
    foo_items = components["PagedFoo1OrFoo2"]["properties"]["items"]["items"]
    assert foo_items["discriminator"] == {
        "mapping": {
            "foo1": "#/components/schemas/Foo1",
            "foo2": "#/components/schemas/Foo2",
        },
        "propertyName": "kind",
    }
    bar_items = components["PagedBar1OrBar2"]["properties"]["items"]["items"]
    assert bar_items["discriminator"] == {
        "mapping": {
            "bar1": "#/components/schemas/Bar1",
            "bar2": "#/components/schemas/Bar2",
        },
        "propertyName": "kind",
    }

    client = TestClient(api)
    assert client.get("/foos").json() == {
        "items": [{"id": 1, "kind": "foo1"}, {"id": 2, "kind": "foo2"}],
        "count": 2,
    }
    assert client.get("/bars").json() == {
        "items": [{"id": 3, "kind": "bar2"}],
        "count": 1,
    }
    assert client.get("/optional-foo1").json() == {"items": [None], "count": 1}


@pytest.mark.skipif(version_info < (3, 10), reason="X | Y unions need Python 3.10+")
def test_paginated_pipe_unions_get_their_own_schemas():
    api = NinjaAPI(urls_namespace="paginated_pipe_unions")

    @api.get("/foo1-or-bar1", response=list[Foo1 | Bar1])
    @paginate
    def foo1_or_bar1(request):
        return []

    @api.get("/foo2-or-bar2", response=list[Foo2 | Bar2])
    @paginate
    def foo2_or_bar2(request):
        return []

    schema = api.get_openapi_schema(path_prefix="")
    assert _paged_response_ref(schema, "/foo1-or-bar1") == (
        "#/components/schemas/PagedFoo1OrBar1"
    )
    assert _paged_response_ref(schema, "/foo2-or-bar2") == (
        "#/components/schemas/PagedFoo2OrBar2"
    )


def test_assigned_schema_paginator():
    class Api(NinjaAPI):
        pass

    api = Api()

    @api.get("/pages", response=list[int])
    @paginate(AssignedSchemaPagination)
    def view(request):
        return ITEMS

    client = TestClient(api)
    response = client.get("/pages")
    assert response.status_code == 200
    assert response.json()["results"] == ITEMS[:5]
    assert response.json()["count"] == 100
    assert AssignedSchemaPagination.Input is PageNumberIn
    assert AssignedSchemaPagination.Output is PageNumberOut
    schema = api.get_openapi_schema()
    # The assigned schema name is published, not the nested class name "Input".
    params = schema["paths"]["/api/pages"]["get"]["parameters"]
    assert any(p.get("name") == "page" for p in params)
