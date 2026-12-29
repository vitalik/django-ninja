from unittest.mock import Mock

import pydantic
import pytest
from django.contrib.postgres import fields as ps_fields
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models import Manager
from django.test.utils import isolate_apps
from util import pydantic_ref_fix

from ninja import ModelSchema, Router, Schema
from ninja.errors import ConfigError
from ninja.orm import create_schema, register_field
from ninja.orm.shortcuts import L, S
from ninja.testing import TestClient


def test_inheritance():
    class ParentModel(models.Model):
        parent_field = models.CharField()

        class Meta:
            app_label = "tests"

    class ChildModel(ParentModel):
        child_field = models.CharField()

        class Meta:
            app_label = "tests"

    Schema = create_schema(ChildModel)
    # print(Schema.json_schema())

    # TODO: I guess parentmodel_ptr_id must be skipped
    assert Schema.json_schema() == {
        "title": "ChildModel",
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "parent_field": {"type": "string", "title": "Parent Field"},
            "parentmodel_ptr_id": {"type": "integer", "title": "Parentmodel Ptr"},
            "child_field": {"type": "string", "title": "Child Field"},
        },
        "required": ["parent_field", "parentmodel_ptr_id", "child_field"],
    }


def test_postgres_array_field_item_types():
    class UnknownField(models.Field):
        pass

    class ArrayModel(models.Model):
        ints = ps_fields.ArrayField(models.IntegerField())
        nullable_items = ps_fields.ArrayField(models.IntegerField(null=True))
        matrix = ps_fields.ArrayField(ps_fields.ArrayField(models.IntegerField()))
        jsons = ps_fields.ArrayField(models.JSONField())
        unknown = ps_fields.ArrayField(UnknownField())

        class Meta:
            app_label = "tests"

    class ArraySchema(ModelSchema):
        class Meta:
            model = ArrayModel
            fields = "__all__"

    properties = ArraySchema.model_json_schema()["properties"]
    assert {
        name: prop["items"] for name, prop in properties.items() if name != "id"
    } == {
        "ints": {"type": "integer"},
        "nullable_items": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "matrix": {"type": "array", "items": {"type": "integer"}},
        "jsons": {},  # any JSON value, not only objects
        "unknown": {},  # unregistered base field: items stay untyped
    }

    data = {
        "ints": ["3", 4],
        "nullable_items": [None],
        "matrix": [["5"]],
        "jsons": [1, "x", {"a": 1}],
        "unknown": [object],
    }
    assert ArraySchema.model_validate(data).model_dump(exclude={"id"}) == {
        **data,
        "ints": [3, 4],
        "matrix": [[5]],
    }
    with pytest.raises(pydantic.ValidationError) as exc:
        ArraySchema.model_validate({**data, "ints": [1, "NaN"]})
    assert [e["loc"] for e in exc.value.errors()] == [("ints", 1)]


def test_all_fields():
    # test all except relational field

    class AllFields(models.Model):
        bigintegerfield = models.BigIntegerField()
        binaryfield = models.BinaryField()
        booleanfield = models.BooleanField()
        charfield = models.CharField()
        commaseparatedintegerfield = models.CommaSeparatedIntegerField()
        datefield = models.DateField()
        datetimefield = models.DateTimeField()
        decimalfield = models.DecimalField()
        durationfield = models.DurationField()
        emailfield = models.EmailField()
        filefield = models.FileField()
        filepathfield = models.FilePathField()
        floatfield = models.FloatField()
        genericipaddressfield = models.GenericIPAddressField()
        ipaddressfield = models.IPAddressField()
        imagefield = models.ImageField()
        integerfield = models.IntegerField()
        nullbooleanfield = models.NullBooleanField()
        positiveintegerfield = models.PositiveIntegerField()
        positivesmallintegerfield = models.PositiveSmallIntegerField()
        slugfield = models.SlugField()
        smallintegerfield = models.SmallIntegerField()
        textfield = models.TextField()
        timefield = models.TimeField()
        urlfield = models.URLField()
        uuidfield = models.UUIDField()
        arrayfield = ps_fields.ArrayField(models.CharField())
        cicharfield = ps_fields.CICharField()
        ciemailfield = ps_fields.CIEmailField()
        citextfield = ps_fields.CITextField()
        hstorefield = ps_fields.HStoreField()

        class Meta:
            app_label = "tests"

    SchemaCls = create_schema(AllFields)
    # print(SchemaCls.json_schema())
    expected_schema = {
        "title": "AllFields",
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "bigintegerfield": {"title": "Bigintegerfield", "type": "integer"},
            "binaryfield": {
                "title": "Binaryfield",
                "type": "string",
                "format": "binary",
            },
            "booleanfield": {"type": "boolean", "title": "Booleanfield"},
            "charfield": {"type": "string", "title": "Charfield"},
            "commaseparatedintegerfield": {
                "title": "Commaseparatedintegerfield",
                "type": "string",
            },
            "datefield": {"type": "string", "format": "date", "title": "Datefield"},
            "datetimefield": {
                "title": "Datetimefield",
                "type": "string",
                "format": "date-time",
            },
            "decimalfield": {
                "anyOf": [
                    {"type": "number"},
                    {"type": "string"},
                ],
                "title": "Decimalfield",
            },
            "durationfield": {
                "type": "string",
                "format": "duration",
                "title": "Durationfield",
            },
            "emailfield": {"type": "string", "maxLength": 254, "title": "Emailfield"},
            "filefield": {"type": "string", "title": "Filefield"},
            "filepathfield": {"type": "string", "title": "Filepathfield"},
            "floatfield": {"type": "number", "title": "Floatfield"},
            "genericipaddressfield": {
                "type": "string",
                "format": "ipvanyaddress",
                "title": "Genericipaddressfield",
            },
            "ipaddressfield": {
                "type": "string",
                "format": "ipvanyaddress",
                "title": "Ipaddressfield",
            },
            "imagefield": {"type": "string", "title": "Imagefield"},
            "integerfield": {"type": "integer", "title": "Integerfield"},
            "nullbooleanfield": {"type": "boolean", "title": "Nullbooleanfield"},
            "positiveintegerfield": {
                "type": "integer",
                "title": "Positiveintegerfield",
            },
            "positivesmallintegerfield": {
                "type": "integer",
                "title": "Positivesmallintegerfield",
            },
            "slugfield": {"type": "string", "title": "Slugfield"},
            "smallintegerfield": {"type": "integer", "title": "Smallintegerfield"},
            "textfield": {"type": "string", "title": "Textfield"},
            "timefield": {"type": "string", "format": "time", "title": "Timefield"},
            "urlfield": {"type": "string", "title": "Urlfield"},
            "uuidfield": {"type": "string", "format": "uuid", "title": "Uuidfield"},
            "arrayfield": {
                "type": "array",
                "items": {"type": "string"},
                "title": "Arrayfield",
            },
            "cicharfield": {"type": "string", "title": "Cicharfield"},
            "ciemailfield": {
                "type": "string",
                "maxLength": 254,
                "title": "Ciemailfield",
            },
            "citextfield": {"type": "string", "title": "Citextfield"},
            "hstorefield": {
                # "additionalProperties": True, # this is added in pydantic 2.11
                "type": "object",
                "title": "Hstorefield",
            },
        },
        "required": [
            "bigintegerfield",
            "binaryfield",
            "booleanfield",
            "charfield",
            "commaseparatedintegerfield",
            "datefield",
            "datetimefield",
            "decimalfield",
            "durationfield",
            "emailfield",
            "filefield",
            "filepathfield",
            "floatfield",
            "genericipaddressfield",
            "ipaddressfield",
            "imagefield",
            "integerfield",
            "nullbooleanfield",
            "positiveintegerfield",
            "positivesmallintegerfield",
            "slugfield",
            "smallintegerfield",
            "textfield",
            "timefield",
            "urlfield",
            "uuidfield",
            "arrayfield",
            "cicharfield",
            "ciemailfield",
            "citextfield",
            "hstorefield",
        ],
    }

    pydantic_version = tuple(map(int, pydantic.VERSION.split(".")[:2]))
    if pydantic_version >= (2, 11):
        expected_schema["properties"]["hstorefield"]["additionalProperties"] = True
    if (2, 12) <= pydantic_version < (2, 14):
        # Pydantic 2.12 added pattern validation for decimal strings, 2.14 dropped it
        expected_schema["properties"]["decimalfield"]["anyOf"][1]["pattern"] = (
            r"^(?!^[-+.]*$)[+-]?0*\d*\.?\d*$"
        )
    assert SchemaCls.json_schema() == expected_schema


def test_altautofield():
    class ModelWithBigAutoField(models.Model):
        autofield = models.BigAutoField(primary_key=True)

        class Meta:
            app_label = "tests"

    class ModelWithSmallAutoField(models.Model):
        autofield = models.SmallAutoField(primary_key=True)

        class Meta:
            app_label = "tests"

    BigSchema = create_schema(ModelWithBigAutoField)
    SmallSchema = create_schema(ModelWithSmallAutoField)

    for cls in [BigSchema, SmallSchema]:
        print(cls.json_schema()["properties"])
        assert cls.json_schema()["properties"] == {
            "autofield": {
                "anyOf": [{"type": "integer"}, {"type": "null"}],
                "title": "Autofield",
            }
        }


def test_django_31_fields():
    class ModelNewFields(models.Model):
        jsonfield = models.JSONField()
        positivebigintegerfield = models.PositiveBigIntegerField()

        class Meta:
            app_label = "tests"

    Schema = create_schema(ModelNewFields)
    # print(Schema.json_schema())
    assert Schema.json_schema() == {
        "title": "ModelNewFields",
        "type": "object",
        "properties": {
            "id": {"title": "ID", "anyOf": [{"type": "integer"}, {"type": "null"}]},
            "jsonfield": {"title": "Jsonfield", "type": "object"},
            "positivebigintegerfield": {
                "title": "Positivebigintegerfield",
                "type": "integer",
            },
        },
        "required": ["jsonfield", "positivebigintegerfield"],
    }

    obj = Schema(id=1, jsonfield={"any": "data"}, positivebigintegerfield=1)
    assert obj.dict() == {
        "id": 1,
        "jsonfield": {"any": "data"},
        "positivebigintegerfield": 1,
    }


def test_relational():
    class Related(models.Model):
        charfield = models.CharField()

        class Meta:
            app_label = "tests"

    class TestModel(models.Model):
        manytomanyfield = models.ManyToManyField(Related)
        onetoonefield = models.OneToOneField(Related, on_delete=models.CASCADE)
        foreignkey = models.ForeignKey(Related, on_delete=models.SET_NULL, null=True)

        class Meta:
            app_label = "tests"

    SchemaCls = create_schema(TestModel, name="TestSchema")
    # print(SchemaCls.json_schema())
    assert SchemaCls.json_schema() == {
        "title": "TestSchema",
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "onetoonefield_id": {"title": "Onetoonefield", "type": "integer"},
            "foreignkey_id": {
                "anyOf": [{"type": "integer"}, {"type": "null"}],
                "title": "Foreignkey",
            },
            "manytomanyfield": {
                "title": "Manytomanyfield",
                "type": "array",
                "items": {"type": "integer"},
            },
        },
        "required": ["onetoonefield_id", "manytomanyfield"],
    }

    SchemaClsDeep = create_schema(TestModel, name="TestSchemaDeep", depth=1)
    print(SchemaClsDeep.json_schema())
    assert SchemaClsDeep.json_schema() == {
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "onetoonefield": pydantic_ref_fix({
                "title": "Onetoonefield",
                "description": "",
                "$ref": "#/$defs/Related",
            }),
            "foreignkey": {
                "title": "Foreignkey",
                "anyOf": [{"$ref": "#/$defs/Related"}, {"type": "null"}],
                "description": "",
            },
            "manytomanyfield": {
                "title": "Manytomanyfield",
                "type": "array",
                "items": {"$ref": "#/$defs/Related"},
                "description": "",
            },
        },
        "required": ["onetoonefield", "manytomanyfield"],
        "title": "TestSchemaDeep",
        "$defs": {
            "Related": {
                "title": "Related",
                "type": "object",
                "properties": {
                    "id": {
                        "anyOf": [{"type": "integer"}, {"type": "null"}],
                        "title": "ID",
                    },
                    "charfield": {"type": "string", "title": "Charfield"},
                },
                "required": ["charfield"],
            }
        },
    }


def test_nullable_relation_with_depth():
    class Pub(models.Model):
        name = models.CharField(max_length=5)

        class Meta:
            app_label = "tests"

    class Book(models.Model):
        title = models.CharField(max_length=5)
        pub = models.ForeignKey(Pub, null=True, on_delete=models.CASCADE)

        class Meta:
            app_label = "tests"

    Schema = create_schema(Book, fields=["id", "pub"], depth=1)
    assert Schema.model_validate(Book(id=1, pub=None)).pub is None
    assert Schema.model_validate(Book(id=1, pub=Pub(id=2, name="a"))).pub.name == "a"
    assert {"type": "null"} in Schema.json_schema()["properties"]["pub"]["anyOf"]


def test_optional_relation_with_depth():
    class Owner(models.Model):
        name = models.CharField(max_length=5)

        class Meta:
            app_label = "tests"

    class Pet(models.Model):
        owner = models.OneToOneField(Owner, on_delete=models.CASCADE)

        class Meta:
            app_label = "tests"

    Schema = create_schema(
        Pet, fields=["id", "owner"], depth=1, optional_fields="__all__"
    )
    assert Schema.model_validate({}).owner is None
    assert Schema.model_validate({"owner": None}).owner is None
    assert "required" not in Schema.json_schema()


def test_default():
    class MyModel(models.Model):
        default_static = models.CharField(default="hello")
        default_dynamic = models.CharField(default=lambda: "world")

        class Meta:
            app_label = "tests"

    Schema = create_schema(MyModel)
    # print(Schema.json_schema())
    assert Schema.json_schema() == {
        "title": "MyModel",
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "default_static": {
                "default": "hello",
                "title": "Default Static",
                "type": "string",
            },
            "default_dynamic": {"title": "Default Dynamic", "type": "string"},
        },
    }


def test_textfield_max_length_validates_input_only():
    # Django does not enforce TextField.max_length at the model or database
    # level, so stored values may exceed it - serializing them in a response
    # must not fail (#1692), while incoming payloads are still validated
    class ModelWithLimitedText(models.Model):
        text = models.TextField(max_length=5)

        class Meta:
            app_label = "tests"

    Schema = create_schema(ModelWithLimitedText)

    assert Schema.json_schema()["properties"]["text"] == {
        "maxLength": 5,
        "title": "Text",
        "type": "string",
    }

    with pytest.raises(pydantic.ValidationError) as exc_info:
        Schema(id=1, text="123456")
    assert exc_info.value.errors()[0]["type"] == "string_too_long"

    obj = Mock(id=1, text="123456")
    assert Schema.from_orm(obj, context={"response_status": 200}).dict() == {
        "id": 1,
        "text": "123456",
    }


def test_textfield_max_length_api_flow():
    class ModelWithLimitedDescription(models.Model):
        description = models.TextField(max_length=5)

        class Meta:
            app_label = "tests"

    Schema = create_schema(ModelWithLimitedDescription)

    router = Router()

    @router.post("/things")
    def create_thing(request, payload: Schema):
        return {"ok": True}

    @router.get("/things", response=Schema)
    def get_thing(request):
        return type("Obj", (), {"id": 1, "description": "123456"})()

    client = TestClient(router)

    response = client.post("/things", json={"description": "123456"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "string_too_long"

    response = client.post("/things", json={"description": "12345"})
    assert response.status_code == 200

    response = client.get("/things")
    assert response.status_code == 200
    assert response.json() == {"id": 1, "description": "123456"}


def test_filefield_max_length_api_flow():
    class SignedUrlStorage(FileSystemStorage):
        def url(self, name):
            return f"https://bucket.example.com/{name}?signature={'a' * 64}"

    class ModelWithFiles(models.Model):
        file = models.FileField(max_length=30, storage=SignedUrlStorage())
        image = models.ImageField(max_length=30, null=True, storage=SignedUrlStorage())

        class Meta:
            app_label = "tests"

    Schema = create_schema(ModelWithFiles)

    router = Router()

    @router.post("/things")
    def create_thing(request, payload: Schema):
        return {"ok": True}

    @router.get("/things", response=list[Schema])
    def list_things(request):
        return [
            ModelWithFiles(id=1, file="a.txt", image="a.png"),
            ModelWithFiles(id=2, file="b.txt"),
        ]

    client = TestClient(router)

    response = client.post("/things", json={"file": "a" * 31, "image": "a" * 31})
    assert response.status_code == 422
    assert [error["type"] for error in response.json()["detail"]] == [
        "string_too_long",
        "string_too_long",
    ]

    response = client.post("/things", json={"file": "a.txt", "image": "a.png"})
    assert response.status_code == 200

    response = client.get("/things")
    assert response.status_code == 200
    signature = "a" * 64
    assert response.json() == [
        {
            "id": 1,
            "file": f"https://bucket.example.com/a.txt?signature={signature}",
            "image": f"https://bucket.example.com/a.png?signature={signature}",
        },
        {
            "id": 2,
            "file": f"https://bucket.example.com/b.txt?signature={signature}",
            "image": None,
        },
    ]

    properties = Schema.json_schema()["properties"]
    assert properties["file"]["maxLength"] == 30
    assert properties["image"]["maxLength"] == 30


def test_fields_exclude():
    class SampleModel(models.Model):
        f1 = models.CharField()
        f2 = models.CharField()
        f3 = models.CharField()

        class Meta:
            app_label = "tests"

    Schema1 = create_schema(SampleModel, fields=["f1", "f2"])
    # print(Schema1.json_schema())
    assert Schema1.json_schema() == {
        "title": "SampleModel",
        "type": "object",
        "properties": {
            "f1": {"type": "string", "title": "F1"},
            "f2": {"type": "string", "title": "F2"},
        },
        "required": ["f1", "f2"],
    }

    Schema2 = create_schema(SampleModel, fields=["f3", "f2"])
    # print(Schema2.json_schema())
    assert Schema2.json_schema() == {
        "title": "SampleModel2",
        "type": "object",
        "properties": {
            "f3": {"title": "F3", "type": "string"},
            "f2": {"title": "F2", "type": "string"},
        },
        "required": ["f3", "f2"],
    }

    Schema3 = create_schema(SampleModel, exclude=["f3"])
    # print(Schema3.json_schema())
    assert Schema3.json_schema() == {
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "f1": {"type": "string", "title": "F1"},
            "f2": {"type": "string", "title": "F2"},
        },
        "required": ["f1", "f2"],
        "title": "SampleModel3",
    }


def test_exceptions():
    class MyModel2(models.Model):
        f1 = models.CharField()
        f2 = models.CharField()

        class Meta:
            app_label = "tests"

    with pytest.raises(
        ConfigError, match="Only one of 'fields' or 'exclude' should be set."
    ):
        create_schema(MyModel2, fields=["f1"], exclude=["f2"])

    with pytest.raises(ConfigError):
        create_schema(MyModel2, fields=["f_invalid"])


def test_fk_attname_hint():
    class AttnameParent(models.Model):
        class Meta:
            app_label = "tests"

    class AttnameChild(models.Model):
        parent = models.ForeignKey(AttnameParent, on_delete=models.CASCADE)

        class Meta:
            app_label = "tests"

    msg = (
        "DjangoField\\(s\\) {'parent_id'} are not in model .*AttnameChild.*"
        "Use 'parent' instead of 'parent_id', or declare 'parent_id: int' on the schema."
    )
    with pytest.raises(ConfigError, match=msg):
        create_schema(AttnameChild, fields=["id", "parent_id"])

    with pytest.raises(ConfigError, match=msg):
        create_schema(AttnameChild, exclude=["parent_id"])

    # plain unknown names get no hint
    with pytest.raises(ConfigError, match=r"not in model .*AttnameChild.*>\.$"):
        create_schema(AttnameChild, fields=["nope"])

    # the documented way: declare the attname as a schema field
    class ChildSchema(ModelSchema):
        parent_id: int

        class Meta:
            model = AttnameChild
            fields = ["id"]

    assert ChildSchema.from_orm(AttnameChild(id=1, parent_id=7)).dict() == {
        "id": 1,
        "parent_id": 7,
    }


def test_shortcuts():
    class MyModel3(models.Model):
        f1 = models.CharField()

        class Meta:
            app_label = "tests"

    schema = S(MyModel3)
    schema_list = L(MyModel3)
    assert list[schema] == schema_list


@pytest.mark.django_db
def test_with_relations():
    # this test basically does full coverage for the case when we skip automatic relation attributes
    from someapp.models import Category

    Schema = create_schema(Category)
    # print(Schema.json_schema())
    assert Schema.json_schema() == {
        "title": "Category",
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "title": {"title": "Title", "maxLength": 100, "type": "string"},
        },
        "required": ["title"],
    }


def test_manytomany():
    class Foo(models.Model):
        f = models.CharField()

        class Meta:
            app_label = "tests"

    class Bar(models.Model):
        m2m = models.ManyToManyField(Foo, blank=True)

        class Meta:
            app_label = "tests"

    Schema = create_schema(Bar)

    # mocking database data:

    foo = Mock()
    foo.pk = 1
    foo.f = "test"

    m2m = Mock(spec=Manager)
    m2m.all = lambda: [foo]

    bar = Mock()
    bar.id = 1
    bar.m2m = m2m

    data = Schema.from_orm(bar).dict()

    assert data == {"id": 1, "m2m": [1]}


def test_custom_fields():
    class SmallModel(models.Model):
        f1 = models.CharField()
        f2 = models.CharField()

        class Meta:
            app_label = "tests"

    Schema1 = create_schema(SmallModel, custom_fields=[("custom", int, ...)])

    # print(Schema1.json_schema())
    assert Schema1.json_schema() == {
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "f1": {"type": "string", "title": "F1"},
            "f2": {"type": "string", "title": "F2"},
            "custom": {"type": "integer", "title": "Custom"},
        },
        "required": ["f1", "f2", "custom"],
        "title": "SmallModel",
    }

    Schema2 = create_schema(SmallModel, custom_fields=[("f1", int, ...)])
    # print(Schema2.json_schema())

    assert Schema2.json_schema() == {
        "type": "object",
        "properties": {
            "id": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "ID"},
            "f1": {"type": "integer", "title": "F1"},
            "f2": {"type": "string", "title": "F2"},
        },
        "required": ["f1", "f2"],
        "title": "SmallModel2",
    }


@pytest.mark.parametrize(
    "selection", [{}, {"fields": ["value", "name"]}, {"exclude": ["id"]}]
)
@pytest.mark.parametrize("optional_fields", [None, "__all__"])
@isolate_apps()
def test_declared_field_is_not_converted(selection, optional_fields):
    """#1482: a declared field is used as-is, its model field is never converted"""

    class UnknownField(models.Field):
        pass  # not registered with ninja

    class DeclaredModel(models.Model):
        value = UnknownField()
        name = models.CharField()

        class Meta:
            app_label = "tests"

    with pytest.raises(ConfigError, match="Do not know how to convert"):
        create_schema(DeclaredModel, **selection)

    schema = create_schema(
        DeclaredModel,
        **selection,
        optional_fields=optional_fields,
        custom_fields=[("extra", int, 1), ("value", str, ...)],
    )
    # the declaration keeps the model field's position, other declared fields go last
    expected = (["id"] if not selection else []) + ["value", "name", "extra"]
    assert list(schema.model_fields) == expected
    assert schema.model_fields["value"].annotation is str
    assert schema.model_fields["value"].is_required()


def test_duplicate_schema_names():
    from django.db import models

    from ninja import Schema
    from ninja.orm import create_schema

    class TestModelDuplicate(models.Model):
        field1 = models.CharField()
        field2 = models.CharField()

        class Meta:
            app_label = "tests"

    class TestSchema(Schema):
        data1: create_schema(TestModelDuplicate, fields=["field1"])  # noqa: F821
        data2: create_schema(TestModelDuplicate, fields=["field2"])  # noqa: F821

    # print(TestSchema.json_schema())

    assert TestSchema.json_schema() == {
        "type": "object",
        "properties": {
            "data1": {"$ref": "#/$defs/TestModelDuplicate"},
            "data2": {"$ref": "#/$defs/TestModelDuplicate2"},
        },
        "required": ["data1", "data2"],
        "title": "TestSchema",
        "$defs": {
            "TestModelDuplicate": {
                "type": "object",
                "properties": {"field1": {"type": "string", "title": "Field1"}},
                "required": ["field1"],
                "title": "TestModelDuplicate",
            },
            "TestModelDuplicate2": {
                "type": "object",
                "properties": {"field2": {"type": "string", "title": "Field2"}},
                "required": ["field2"],
                "title": "TestModelDuplicate2",
            },
        },
    }


def test_optional_fields():
    class SomeReqFieldModel(models.Model):
        some_field = models.CharField()
        other_field = models.IntegerField()
        optional = models.IntegerField(null=True, blank=True)

        class Meta:
            app_label = "tests"

    Schema = create_schema(SomeReqFieldModel)
    assert Schema.json_schema()["required"] == ["some_field", "other_field"]

    Schema = create_schema(SomeReqFieldModel, optional_fields=["some_field"])
    assert Schema.json_schema()["required"] == ["other_field"]

    Schema = create_schema(
        SomeReqFieldModel, optional_fields=["some_field", "other_field", "optional"]
    )
    assert Schema.json_schema().get("required") is None


def test_register_custom_field():
    class MyCustomField(models.Field):
        description = "MyCustomField"

    class ModelWithCustomField(models.Model):
        some_field = MyCustomField()

        class Meta:
            app_label = "tests"

    with pytest.raises(ConfigError):
        create_schema(ModelWithCustomField)

    register_field("MyCustomField", int)
    Schema = create_schema(ModelWithCustomField)
    print(Schema.json_schema())
    assert Schema.json_schema()["properties"]["some_field"]["type"] == "integer"


def test_create_schema_cache_respects_base_class():
    class BaseClassModel(models.Model):
        name = models.CharField(max_length=5)

        class Meta:
            app_label = "tests"

    class BaseA(Schema):
        pass

    class BaseB(Schema):
        pass

    a = create_schema(BaseClassModel, base_class=BaseA)
    b = create_schema(BaseClassModel, base_class=BaseB)

    assert a is not b
    assert issubclass(a, BaseA) and issubclass(b, BaseB)
    assert create_schema(BaseClassModel, base_class=BaseA) is a
