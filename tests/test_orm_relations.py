import warnings

import pytest
from django.db import models
from django.test.utils import isolate_apps

from ninja import NinjaAPI
from ninja.orm import create_schema
from ninja.testing import TestClient


def test_manytomany():
    class SomeRelated(models.Model):
        f = models.CharField()

        class Meta:
            app_label = "tests"

    class ModelWithM2M(models.Model):
        m2m = models.ManyToManyField(SomeRelated, blank=True)

        class Meta:
            app_label = "tests"

    WithM2MSchema = create_schema(ModelWithM2M, exclude=["id"])

    api = NinjaAPI()

    @api.post("/bar")
    def post_with_m2m(request, payload: WithM2MSchema):
        return payload.dict()

    client = TestClient(api)

    response = client.post("/bar", json={"m2m": [1, 2]})
    assert response.status_code == 200, str(response.json())
    assert response.json() == {"m2m": [1, 2]}

    response = client.post("/bar", json={"m2m": []})
    assert response.status_code == 200, str(response.json())
    assert response.json() == {"m2m": []}


UUID_1 = "49f97865-f6c5-4926-a681-4ae37a17db67"


@pytest.mark.parametrize(
    "pk_field,item_schema,valid,invalid",
    [
        (models.AutoField, {"type": "integer"}, 1, [None, 1.9, "x", {"id": 1}, [1]]),
        (
            models.UUIDField,
            {"type": "string", "format": "uuid"},
            UUID_1,
            [None, 1, "x"],
        ),
        (models.CharField, {"type": "string"}, "a", [None, 1, {"id": "a"}]),
        (
            models.DateField,
            {"type": "string", "format": "date"},
            "2026-01-31",
            [None, "2026-02-31"],
        ),
    ],
)
@isolate_apps("tests")
def test_manytomany_pk_validation(pk_field, item_schema, valid, invalid):
    class Related(models.Model):
        id = pk_field(primary_key=True)

        class Meta:
            app_label = "tests"

    class ModelWithM2M(models.Model):
        m2m = models.ManyToManyField(Related)

        class Meta:
            app_label = "tests"

    WithM2MSchema = create_schema(ModelWithM2M, exclude=["id"])
    m2m_schema = WithM2MSchema.json_schema()["properties"]["m2m"]
    assert m2m_schema["items"] == item_schema

    api = NinjaAPI()

    @api.post("/bar", response=WithM2MSchema)
    def post_with_m2m(request, payload: WithM2MSchema):
        return {"m2m": [Related(id=pk) for pk in payload.m2m]}

    client = TestClient(api)

    response = client.post("/bar", json={"m2m": [valid]})
    assert response.status_code == 200, response.json()
    assert response.json() == {"m2m": [valid]}

    for value in invalid:
        response = client.post("/bar", json={"m2m": [valid, value]})
        assert response.status_code == 422, value
        assert response.json()["detail"][0]["loc"] == ["body", "payload", "m2m", 1]


@isolate_apps("tests")
def test_manytomany_output_with_custom_pk():
    """A pk that comes from the database is returned as it is, without validation or
    serializer warnings, even if its type differs from the one of the pk field."""

    class Related(models.Model):
        id = models.UUIDField(primary_key=True)

        class Meta:
            app_label = "tests"

    class ModelWithM2M(models.Model):
        m2m = models.ManyToManyField(Related)

        class Meta:
            app_label = "tests"

    WithM2MSchema = create_schema(ModelWithM2M, exclude=["id"])
    data = WithM2MSchema(m2m=[Related(id="tag_1")])

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert data.model_dump() == {"m2m": ["tag_1"]}
        assert data.model_dump(mode="json") == {"m2m": ["tag_1"]}

    items = {"type": "string", "format": "uuid"}
    schema = WithM2MSchema.model_json_schema(mode="serialization")
    assert schema["properties"]["m2m"]["items"] == items


@isolate_apps("tests")
def test_reverse_foreign_object_relation_is_skipped():
    """A ForeignObject's reverse accessor is a bare ForeignObjectRel. Building a
    schema for the referenced model must skip it like any other reverse relation
    instead of crashing on the missing ``help_text`` attribute (see #1530)."""

    class Order(models.Model):
        class Meta:
            app_label = "tests"

    class OrderDetail(models.Model):
        order_id = models.PositiveIntegerField()
        order = models.ForeignObject(
            Order,
            on_delete=models.CASCADE,
            from_fields=["order_id"],
            to_fields=["id"],
            related_name="details",
        )

        class Meta:
            app_label = "tests"

    # Order gets a reverse ForeignObjectRel "details"; schema generation must not raise.
    OrderSchema = create_schema(Order)

    # The reverse relation is skipped, so it does not appear as a schema field.
    assert "details" not in OrderSchema.model_fields
    assert "id" in OrderSchema.model_fields


@isolate_apps("tests")
def test_reverse_foreign_object_relation_is_skipped_at_depth():
    """``depth`` recurses through the forward ForeignObject into the referenced
    model, so the reverse ForeignObjectRel must be skipped on the nested schema
    as well as the top-level one."""

    class Category(models.Model):
        class Meta:
            app_label = "tests"

    class Item(models.Model):
        category_id = models.PositiveIntegerField()
        category = models.ForeignObject(
            Category,
            on_delete=models.CASCADE,
            from_fields=["category_id"],
            to_fields=["id"],
            related_name="items",
        )

        class Meta:
            app_label = "tests"

    CategorySchema = create_schema(Category, depth=1)
    assert "items" not in CategorySchema.model_fields

    ItemSchema = create_schema(Item, depth=1)
    assert "category" in ItemSchema.model_fields
