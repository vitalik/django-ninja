import sys
from typing import Annotated, Literal, Union

import pytest
from django.db import models
from pydantic import ValidationError, field_validator

from ninja import Field, ModelSchema, NinjaAPI, Router, Schema
from ninja.errors import ConfigError
from ninja.orm import create_schema
from ninja.testing import TestClient


class PatchItem(models.Model):
    name = models.CharField(max_length=12)
    note = models.TextField(null=True)
    count = models.IntegerField(default=1)

    class Meta:
        app_label = "tests"


def test_typed_patch_payload():
    missing = pytest.importorskip("pydantic.experimental.missing_sentinel").MISSING

    class ItemPatch(ModelSchema):
        tag: Annotated[
            str, Field(alias="label", min_length=2, default_factory=lambda: "tag")
        ]

        @field_validator("tag")
        @classmethod
        def normalize(cls, value):
            return value.upper()

        class Meta:
            model = PatchItem
            fields = ["name", "note", "count"]
            patch = True

    router = Router()

    @router.patch("/item")
    def patch(request, payload: ItemPatch):
        assert isinstance(payload, ItemPatch)
        return {
            "note_omitted": payload.note is missing,
            "changes": payload.model_dump(by_alias=True),
        }

    client = TestClient(router)
    assert client.patch("/item", json={}).json() == {
        "note_omitted": True,
        "changes": {},
    }
    assert client.patch(
        "/item", json={"note": None, "count": 0, "label": "ok"}
    ).json() == {
        "note_omitted": False,
        "changes": {"note": None, "count": 0, "label": "OK"},
    }
    for payload in (
        {"name": None},
        {"name": "name is too long"},
        {"count": "not a number"},
        {"label": "x"},
    ):
        assert client.patch("/item", json=payload).status_code == 422

    empty = ItemPatch()
    assert empty.name is empty.note is empty.count is empty.tag is missing
    assert empty.model_fields_set == set()
    assert empty.model_dump_json() == "{}"
    api = NinjaAPI(urls_namespace="typed-patch-tests")
    api.add_router("", router)
    schema = api.get_openapi_schema(path_prefix="")["components"]["schemas"][
        "ItemPatch"
    ]
    assert "required" not in schema
    assert "default" not in schema["properties"]["count"]
    assert schema["properties"]["name"]["maxLength"] == 12
    assert schema["properties"]["note"]["anyOf"] == [
        {"type": "string"},
        {"type": "null"},
    ]
    assert schema["properties"]["label"]["minLength"] == 2
    assert "MISSING" not in str(schema)


def test_patch_factory_is_opt_in_and_preserves_required_fields():
    missing = pytest.importorskip("pydantic.experimental.missing_sentinel").MISSING
    normal = create_schema(PatchItem, name="FactoryPatch", fields=["name", "count"])
    partial = create_schema(
        PatchItem, name="FactoryPatch", fields=["name", "count"], patch=True
    )

    assert partial is create_schema(
        PatchItem, name="FactoryPatch", fields=["name", "count"], patch=True
    )
    assert partial().count is missing
    assert normal(name="item").count == 1
    with pytest.raises(ValidationError):
        normal()


def test_patch_requires_a_supported_pydantic_version(monkeypatch):
    monkeypatch.setitem(sys.modules, "pydantic.experimental.missing_sentinel", None)
    with pytest.raises(ConfigError, match="PATCH schemas require Pydantic 2.12"):
        create_schema(PatchItem, name="UnavailablePatch", fields=["name"], patch=True)
    assert (
        create_schema(PatchItem, name="UnaffectedSchema", fields=["name"])(
            name="item"
        ).name
        == "item"
    )


def test_patch_keeps_a_custom_field_discriminator():
    missing = pytest.importorskip("pydantic.experimental.missing_sentinel").MISSING

    class TextNote(Schema):
        kind: Literal["text"]
        value: str

    class NumberNote(Schema):
        kind: Literal["number"]
        value: int

    class ItemPatch(ModelSchema):
        extra: Union[TextNote, NumberNote] = Field(discriminator="kind")

        class Meta:
            model = PatchItem
            fields = ["name"]
            patch = True

    assert ItemPatch().extra is missing
    assert isinstance(ItemPatch(extra={"kind": "number", "value": 2}).extra, NumberNote)
    schema = ItemPatch.model_json_schema()
    assert schema["properties"]["extra"]["discriminator"]["propertyName"] == "kind"
