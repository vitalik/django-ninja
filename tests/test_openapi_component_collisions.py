from typing import Literal, Union

from django.db import models
from pydantic import Field, create_model

from ninja import NinjaAPI, Schema


class Relation:
    class Status(models.TextChoices):
        ACTIVE = "active"


class Report:
    class Status(models.TextChoices):
        OPEN = "open"


class RelationSchema(Schema):
    status: Relation.Status


class ReportSchema(Schema):
    status: Report.Status


def resolve_ref(schema, ref):
    return schema["components"]["schemas"][ref["$ref"].rsplit("/", 1)[-1]]


def test_same_named_django_choices_keep_distinct_enum_values():
    api = NinjaAPI()

    @api.get("/relation", response=RelationSchema)
    def relation(request):
        return {"status": "active"}

    @api.get("/report", response=ReportSchema)
    def report(request):
        return {"status": "open"}

    @api.get("/recent-report", response=ReportSchema)
    def recent_report(request):
        return {"status": "open"}

    schema = api.get_openapi_schema(path_prefix="")

    def body(path):
        return schema["paths"][path]["get"]["responses"][200]["content"][
            "application/json"
        ]["schema"]

    relation_enum_ref = resolve_ref(schema, body("/relation"))["properties"]["status"]
    report_enum_ref = resolve_ref(schema, body("/report"))["properties"]["status"]
    assert resolve_ref(schema, relation_enum_ref)["enum"] == ["active"]
    assert resolve_ref(schema, report_enum_ref)["enum"] == ["open"]
    assert body("/recent-report") == body("/report")
    assert relation_enum_ref != report_enum_ref


def test_component_references_follow_transitive_renames_without_changing_examples():
    api = NinjaAPI()
    first = create_model("Payload", __base__=Schema, status=(Relation.Status, ...))
    second = create_model("Payload", __base__=Schema, status=(Report.Status, ...))

    class FirstEnvelope(Schema):
        default: list[first]

    class SecondEnvelope(Schema):
        default: list[second]
        example: dict = Field(examples=[{"$ref": "#/components/schemas/Payload"}])

    @api.post("/first")
    def first_endpoint(request, envelope: FirstEnvelope):
        return envelope.model_dump()

    @api.post("/second")
    def second_endpoint(request, envelope: SecondEnvelope):
        return envelope.model_dump()

    schema = api.get_openapi_schema(path_prefix="")

    def request_properties(route):
        body = schema["paths"][route]["post"]["requestBody"]["content"][
            "application/json"
        ]["schema"]
        return resolve_ref(schema, body)["properties"]

    def enum_values(props):
        payload = resolve_ref(schema, props["default"]["items"])
        return resolve_ref(schema, payload["properties"]["status"])["enum"]

    first_props = request_properties("/first")
    second_props = request_properties("/second")
    assert enum_values(first_props) == ["active"]
    assert enum_values(second_props) == ["open"]
    assert second_props["example"]["examples"] == [
        {"$ref": "#/components/schemas/Payload"}
    ]


def test_component_renames_also_update_discriminator_mapping():
    api = NinjaAPI()
    first = create_model(
        "Variant", __base__=Schema, label=(Literal["primary"], ...), value=(int, ...)
    )
    second = create_model(
        "Variant", __base__=Schema, label=(Literal["primary"], ...), value=(str, ...)
    )

    class Other(Schema):
        label: Literal["other"]

    class Variant2(Schema):
        reserved: str

    class Envelope(Schema):
        entry: Union[second, Other] = Field(discriminator="label")

    @api.get("/first", response=first)
    def first_endpoint(request):
        return {"label": "primary", "value": 1}

    @api.get("/reserved", response=Variant2)
    def reserved_endpoint(request):
        return {"reserved": "keep name"}

    @api.get("/second", response=Envelope)
    def second_endpoint(request):
        return {"entry": {"label": "primary", "value": "value"}}

    schema = api.get_openapi_schema(path_prefix="")
    responses = schema["paths"]["/second"]["get"]["responses"]
    body = responses[200]["content"]["application/json"]["schema"]
    prop = resolve_ref(schema, body)["properties"]["entry"]
    mapped_ref = prop["discriminator"]["mapping"]["primary"]
    assert {"$ref": mapped_ref} in prop["oneOf"]
    variant = resolve_ref(schema, {"$ref": mapped_ref})
    assert variant["properties"]["value"]["type"] == "string"
    assert (
        schema["components"]["schemas"]["Variant"]["properties"]["value"]["type"]
        == "integer"
    )
    assert "reserved" in schema["components"]["schemas"]["Variant2"]["properties"]
