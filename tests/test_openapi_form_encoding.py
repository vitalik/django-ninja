from typing import Annotated, Optional

from pydantic import WithJsonSchema

from ninja import Body, Field, Form, NinjaAPI, Schema, UploadedFile


class Fields(Schema):
    names: list[str] = Field(alias="display-names")
    flags: Optional[list[str]] = None
    category: str = "general"
    custom_list: Annotated[list[str], WithJsonSchema({"type": "string"})] = Field(
        default_factory=list
    )


api = NinjaAPI()


@api.post("/urlencoded")
def urlencoded(request, data: Form[Fields]):
    return data.model_dump()


@api.post("/multipart")
def multipart(
    request, data: Form[Fields], attachment: UploadedFile, json_items: Body[list[int]]
):
    return data.model_dump()


@api.post("/json")
def json_body(request, data: Fields):
    return data.model_dump()


def content_at(path):
    operation = api.get_openapi_schema(path_prefix="")["paths"][path]["post"]
    return operation["requestBody"]["content"]


def test_form_array_encoding():
    body = content_at("/urlencoded")["application/x-www-form-urlencoded"]
    assert body["encoding"] == {
        "display-names": {"style": "form", "explode": True},
        "flags": {"style": "form", "explode": True},
    }


def test_multipart_array_encoding_does_not_touch_uploaded_files_or_json_parts():
    body = content_at("/multipart")["multipart/form-data"]
    assert set(body["schema"]["properties"]) == {
        "display-names",
        "flags",
        "category",
        "custom_list",
        "attachment",
        "json_items",
    }
    assert body["encoding"] == {
        "display-names": {"style": "form", "explode": True},
        "flags": {"style": "form", "explode": True},
    }


def test_json_array_has_no_form_encoding():
    body = content_at("/json")["application/json"]
    assert "encoding" not in body
