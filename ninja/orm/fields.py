import datetime
from decimal import Decimal
from typing import (
    Annotated,
    Any,
    Callable,
    TypeVar,
    Union,
    no_type_check,
)
from uuid import UUID

from django.db.models import ForeignKey, ManyToManyField
from django.db.models.fields import Field as DjangoField
from pydantic import AfterValidator, IPvAnyAddress
from pydantic.fields import FieldInfo
from pydantic_core import PydanticKnownError, PydanticUndefined, core_schema

from ninja.errors import ConfigError
from ninja.openapi.schema import OpenAPISchema
from ninja.types import DictStrAny

__all__ = ["create_m2m_link_type", "get_schema_field", "get_related_field_schema"]


# keep_lazy seems not needed as .title forces translation anyway
# https://github.com/vitalik/django-ninja/issues/774
# @keep_lazy_text
def title_if_lower(s: str) -> str:
    if s == s.lower():
        return s.title()
    return s


class AnyObject:
    @classmethod
    def __get_pydantic_core_schema__(
        cls, source: Any, handler: Callable[..., Any]
    ) -> Any:
        return core_schema.with_info_plain_validator_function(cls.validate)

    @classmethod
    def __get_pydantic_json_schema__(
        cls, schema: Any, handler: Callable[..., Any]
    ) -> DictStrAny:
        return {"type": "object"}

    @classmethod
    def validate(cls, value: Any, _: Any) -> Any:
        return value


TYPES: dict[str, Any] = {
    "AutoField": int,
    "BigAutoField": int,
    "BigIntegerField": int,
    "BinaryField": bytes,
    "BooleanField": bool,
    "CharField": str,
    "DateField": datetime.date,
    "DateTimeField": datetime.datetime,
    "DecimalField": Decimal,
    "DurationField": datetime.timedelta,
    "FileField": str,
    "FilePathField": str,
    "FloatField": float,
    "GenericIPAddressField": IPvAnyAddress,
    "IPAddressField": IPvAnyAddress,
    "IntegerField": int,
    "JSONField": AnyObject,
    "NullBooleanField": bool,
    "PositiveBigIntegerField": int,
    "PositiveIntegerField": int,
    "PositiveSmallIntegerField": int,
    "SlugField": str,
    "SmallAutoField": int,
    "SmallIntegerField": int,
    "TextField": str,
    "TimeField": datetime.time,
    "UUIDField": UUID,
    # postgres fields:
    "ArrayField": list,
    "CICharField": str,
    "CIEmailField": str,
    "CITextField": str,
    "HStoreField": dict,
}

TModel = TypeVar("TModel")


# Registrations by field class (see register_field). Kept apart from TYPES so
# TYPES keeps its historical meaning: internal type name -> python type.
FIELD_CLASS_TYPES: dict[type[DjangoField], Any] = {}


def register_field(
    django_field: Union[str, type[DjangoField]], python_type: Any
) -> None:
    """
    Tells ModelSchema which python type to use for a django model field.

    `django_field` is either:
     - a field class, e.g. `register_field(MyIDField, str)` - applies to that
       class and its subclasses, takes priority over internal type names
     - an internal type name (`field.get_internal_type()`), e.g.
       `register_field("VectorField", list[float])`
    """
    if isinstance(django_field, type) and issubclass(django_field, DjangoField):
        FIELD_CLASS_TYPES[django_field] = python_type
    else:
        # internal type name (any other key is stored as before)
        TYPES[django_field] = python_type


def _lookup_python_type(field: DjangoField) -> Any:
    "Raises KeyError when the field is not registered"
    if FIELD_CLASS_TYPES:
        for klass in type(field).__mro__:
            if klass in FIELD_CLASS_TYPES:
                return FIELD_CLASS_TYPES[klass]
    internal_type = field.get_internal_type()
    if isinstance(field, ForeignKey) and internal_type not in TYPES:
        # A primary key can itself be a OneToOneField (e.g. multi-table
        # inheritance). Django resolves the chain to the stored column type.
        column = field.get_col(field.model._meta.db_table)
        return _lookup_python_type(column.output_field)
    python_type = TYPES[internal_type]
    if python_type is list and hasattr(field, "base_field"):
        # postgres ArrayField (detected without importing django.contrib.postgres)
        return list[_array_item_type(field.base_field)]  # type: ignore[misc]
    return python_type


def _array_item_type(base_field: DjangoField) -> Any:
    try:
        item_type = _lookup_python_type(base_field)
    except KeyError:
        return Any  # unknown custom base field: items stay untyped
    if item_type is AnyObject:
        return Any  # JSONField items can hold any JSON value, not only objects
    if base_field.null:
        return Union[item_type, None]
    return item_type


@no_type_check
def _relation_target_field(field: DjangoField) -> DjangoField:
    "Model field whose values a relation holds"
    if field.concrete and (field.many_to_one or field.one_to_one):
        # forward ForeignKey / OneToOneField: the referenced field
        # (the related pk, or `to_field` when given)
        return field.target_field
    # many-to-many and reverse relations: lists of related primary keys
    return field.related_model._meta.pk


@no_type_check
def create_m2m_link_type(type_: type[TModel]) -> type[TModel]:
    class M2MLink(type_):  # type: ignore
        @classmethod
        def __get_pydantic_core_schema__(cls, source, handler):
            return core_schema.with_info_plain_validator_function(cls._validate)

        @classmethod
        def __get_pydantic_json_schema__(cls, schema, handler):
            json_type = {
                int: "integer",
                str: "string",
                float: "number",
                UUID: "string",
            }[type_]
            return {"type": json_type}

        @classmethod
        def _validate(cls, v: Any, _):
            try:
                return v.pk  # when we output queryset - we have db instances
            except AttributeError:
                return type_(v)  # when we read payloads we have primakey keys

    return M2MLink


def _request_max_length(limit: int) -> AfterValidator:
    """
    Length check applied to request data only.

    Django does not enforce TextField.max_length at the model or database
    level (it is only reflected in form widgets), so stored values may
    legally exceed it.  A hard pydantic constraint would make response
    serialization fail with a 500 for such rows (see #1692).  Instead we
    validate incoming payloads (on par with Django forms and DRF) and skip
    the check when serializing responses.
    """

    def check(value: Any, info: core_schema.ValidationInfo) -> Any:
        context = info.context
        if context and "response_status" in context:
            return value  # serializing a response - skip
        if value is not None and len(value) > limit:
            raise PydanticKnownError("string_too_long", {"max_length": limit})
        return value

    return AfterValidator(check)


@no_type_check
def get_schema_field(
    field: DjangoField, *, depth: int = 0, optional: bool = False
) -> tuple:
    "Returns pydantic field from django's model field"
    alias = None
    default = ...
    default_factory = None
    description = None
    title = None
    max_length = None
    nullable = False
    python_type = None

    if field.is_relation:
        if depth > 0:
            return get_related_field_schema(field, depth=depth, optional=optional)

        target_field = _relation_target_field(field)
        internal_type = target_field.get_internal_type()

        if not field.concrete and field.auto_created or field.null or optional:
            default = None
            nullable = True

        alias = getattr(field, "get_attname", None) and field.get_attname()

        try:
            pk_type = _lookup_python_type(target_field)
        except KeyError:
            pk_type = int
        if field.one_to_many or field.many_to_many:
            m2m_type = create_m2m_link_type(pk_type)
            python_type = list[m2m_type]  # type: ignore
        else:
            python_type = pk_type

    else:
        _f_name, _f_path, _f_pos, field_options = field.deconstruct()
        blank = field_options.get("blank", False)
        null = field_options.get("null", False)
        max_length = field_options.get("max_length")

        internal_type = field.get_internal_type()
        try:
            python_type = _lookup_python_type(field)
        except KeyError as e:
            msg = [
                f"Do not know how to convert django field '{internal_type}'.",
                "Try from ninja.orm import register_field",
                f"register_field('{internal_type}', <your-python-type>)",
                f"or register_field({type(field).__name__}, <your-python-type>)",
            ]
            raise ConfigError("\n".join(msg)) from e

        if field.primary_key or blank or null or optional:
            default = None
            nullable = True

        if field.has_default():
            if callable(field.default):
                default_factory = field.default
            else:
                default = field.default

    if default_factory:
        default = PydanticUndefined

    json_schema_extra = None
    if max_length is not None and internal_type == "TextField":
        # TextField.max_length is a form-level hint in Django, not a model
        # or database constraint - enforce it for input only (#1692)
        python_type = Annotated[python_type, _request_max_length(max_length)]
        json_schema_extra = {"maxLength": max_length}
        max_length = None

    if nullable:
        python_type = Union[python_type, None]

    description = field.help_text or None
    title = title_if_lower(field.verbose_name)

    return (
        python_type,
        FieldInfo(
            default=default,
            alias=alias,
            validation_alias=alias,
            serialization_alias=alias,
            default_factory=default_factory,
            title=title,
            description=description,
            max_length=max_length,
            json_schema_extra=json_schema_extra,
        ),
    )


@no_type_check
def get_related_field_schema(
    field: DjangoField, *, depth: int, optional: bool = False
) -> tuple[OpenAPISchema]:
    from ninja.orm import create_schema

    model = field.related_model
    schema = create_schema(model, depth=depth - 1)
    default = ...
    if not field.concrete and field.auto_created or field.null or optional:
        default = None
    if isinstance(field, ManyToManyField):
        schema = list[schema]  # type: ignore
    elif default is None:
        schema = Union[schema, None]

    return (
        schema,
        FieldInfo(
            default=default,
            description=field.help_text,
            title=title_if_lower(field.verbose_name),
        ),
    )
