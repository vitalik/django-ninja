"""
Since "Model" word would be very confusing when used in django context, this
module basically makes an alias for it named "Schema" and adds extra whistles to
be able to work with django querysets and managers.

The schema is a bit smarter than a standard pydantic Model because it can handle
dotted attributes and resolver methods. For example::


    class UserSchema(User):
        name: str
        initials: str
        boss: str = Field(None, alias="boss.first_name")

        @staticmethod
        def resolve_name(obj):
            return f"{obj.first_name} {obj.last_name}"

"""

import warnings
from typing import (
    Any,
    Callable,
    TypeVar,
    Union,
    get_args,
    no_type_check,
)

import pydantic
from django.db.models import Manager, QuerySet
from django.db.models.fields.files import FieldFile
from django.template import Variable, VariableDoesNotExist
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator
from pydantic._internal._model_construction import ModelMetaclass
from pydantic.functional_validators import ModelWrapValidatorHandler
from pydantic.json_schema import GenerateJsonSchema, JsonSchemaValue
from pydantic_core import SchemaValidator, core_schema
from typing_extensions import dataclass_transform

from ninja.signature.utils import get_args_names, has_kwargs
from ninja.types import DictStrAny

pydantic_version = list(map(int, pydantic.VERSION.split(".")[:2]))
assert pydantic_version >= [2, 0], "Pydantic 2.0+ required"

__all__ = ["BaseModel", "Field", "DjangoGetter", "Schema"]

S = TypeVar("S", bound="Schema")

# Most fields have a value of exactly one of these types, which needs no conversion
_PLAIN_TYPES = frozenset((str, int, float, bool, type(None), list, dict))


class DjangoGetter:
    __slots__ = ("_obj", "_schema_cls", "_context", "__dict__")

    def __init__(self, obj: Any, schema_cls: type[S], context: Any = None):
        self._obj = obj
        self._schema_cls = schema_cls
        self._context = context

    def __getattr__(self, key: str) -> Any:
        # if key.startswith("__pydantic"):
        #     return getattr(self._obj, key)

        resolver = self._schema_cls._ninja_resolvers.get(key)
        if resolver:
            value = resolver(getter=self)
        else:
            if isinstance(self._obj, dict):
                if key not in self._obj:
                    raise AttributeError(key)
                value = self._obj[key]
            else:
                try:
                    value = getattr(self._obj, key)
                except AttributeError:
                    try:
                        # value = attrgetter(key)(self._obj)
                        variable = Variable(key)
                        # TODO: Variable(key) __init__ is actually slower than
                        #       Variable.resolve - so it better be cached
                        if variable.lookups is None:
                            # Variable comes from the template language, so
                            # it parses constants as well as lookups: "0" and
                            # "1.5" are numbers, "'x'" is a string. These have
                            # no lookups, and resolve() returns the constant
                            # without touching the object. A field with
                            # alias="0" would then be "found" with the value 0.
                            # Report it as missing instead, so that pydantic
                            # tries the field name or uses the default.
                            raise AttributeError(key)
                        value = variable.resolve(self._obj)
                    except VariableDoesNotExist as e:
                        raise AttributeError(key) from e
        return self._convert_result(value)

    # def get(self, key: Any, default: Any = None) -> Any:
    #     try:
    #         return self[key]
    #     except KeyError:
    #         return default

    def _convert_result(self, result: Any) -> Any:
        if type(result) in _PLAIN_TYPES:
            return result

        if isinstance(result, Manager):
            return list(result.all())

        elif isinstance(result, getattr(QuerySet, "__origin__", QuerySet)):
            return list(result)

        if callable(result):
            return result()

        elif isinstance(result, FieldFile):
            if not result:
                return None
            return result.url

        return result

    def __repr__(self) -> str:
        return f"<DjangoGetter: {repr(self._obj)}>"


class Resolver:
    __slots__ = ("_func", "_static", "_takes_context")
    _static: bool
    _func: Any
    _takes_context: bool

    def __init__(self, func: Union[Callable, staticmethod]):
        if isinstance(func, staticmethod):
            self._static = True
            self._func = func.__func__
        else:
            self._static = False
            self._func = func

        arg_names = get_args_names(self._func)
        self._takes_context = has_kwargs(self._func) or "context" in arg_names

    def __call__(self, getter: DjangoGetter) -> Any:
        kwargs = {}
        if self._takes_context:
            kwargs["context"] = getter._context

        if self._static:
            return self._func(getter._obj, **kwargs)
        raise NotImplementedError(
            "Non static resolves are not supported yet"
        )  # pragma: no cover
        # return self._func(self._fake_instance(getter), getter._obj)

    # def _fake_instance(self, getter: DjangoGetter) -> "Schema":
    #     """
    #     Generate a partial schema instance that can be used as the ``self``
    #     attribute of resolver functions.
    #     """

    #     class PartialSchema(Schema):
    #         def __getattr__(self, key: str) -> Any:
    #             value = getattr(getter, key)
    #             field = getter._schema_cls.model_fields[key]
    #             value = field.validate(value, values={}, loc=key, cls=None)[0]
    #             return value

    #     return PartialSchema()


@dataclass_transform(kw_only_default=True, field_specifiers=(Field,))
class ResolverMetaclass(ModelMetaclass):
    _ninja_resolvers: dict[str, Resolver]

    @no_type_check
    def __new__(cls, name, bases, namespace, **kwargs):
        resolvers = {}

        for base in reversed(bases):
            base_resolvers = getattr(base, "_ninja_resolvers", None)
            if base_resolvers:
                resolvers.update(base_resolvers)
        for attr, resolve_func in namespace.items():
            if not attr.startswith("resolve_"):
                continue
            if (
                not callable(resolve_func)
                # A staticmethod isn't directly callable in Python <=3.9.
                and not isinstance(resolve_func, staticmethod)
            ):
                continue  # pragma: no cover
            resolvers[attr[8:]] = Resolver(resolve_func)

        result = super().__new__(cls, name, bases, namespace, **kwargs)
        result._ninja_resolvers = resolvers
        _allow_reuse(result)
        return result


def _nested_models(model: Any) -> set[Any]:
    "Models in the annotations of a model's fields"

    def models(annotation: Any) -> set[Any]:
        if isinstance(annotation, ModelMetaclass):
            return {annotation}
        return {model for arg in get_args(annotation) for model in models(arg)}

    return {m for f in model.model_fields.values() for m in models(f.annotation)}


def _unchanged(values: Any) -> Any:
    return values


def _allow_reuse(model: Any) -> None:
    """
    Lets pydantic reuse the compiled validator of a schema in the models that contain it.

    Otherwise each of them compiles its own copy of the schema and of everything below
    it, which can add up to hundreds of megabytes (#1444). Pydantic does not reuse a
    validator that starts with a "wrap" function, because the function would run twice.
    _run_root_validator can run twice, so here it comes after a function that does nothing.
    """
    if pydantic_version < [2, 11] or not model.__pydantic_complete__:
        return
    # A copy of a small schema costs less than the second run
    nested = _nested_models(model)
    nested |= {m for n in nested for m in _nested_models(n)}
    if len(nested) < 3:
        return
    schema = model.__pydantic_core_schema__
    root = schema["schema"] if schema["type"] == "definitions" else schema
    if (
        root["type"] == "function-wrap"
        and root["schema"]["type"] == "model"
        # A subclass can bring its own _run_root_validator
        and root["function"]["function"].__module__ == __name__
        # These validate twice already, and every level of nesting adds to that
        and model.model_config.get("extra") != "forbid"
        and not model.model_config.get("validate_assignment")
        # Pydantic plugins have a validator of their own
        and type(model.__pydantic_validator__) is SchemaValidator
    ):
        model.__pydantic_validator__ = SchemaValidator(
            core_schema.no_info_before_validator_function(_unchanged, schema),
            root["schema"].get("config"),
        )


class NinjaGenerateJsonSchema(GenerateJsonSchema):
    def default_schema(self, schema: Any) -> JsonSchemaValue:
        # Pydantic default actually renders null's and default_factory's
        # which really breaks swagger and django model callable defaults
        # so here we completely override behavior
        json_schema = self.generate_inner(schema["schema"])

        default = None
        if "default" in schema and schema["default"] is not None:
            default = self.encode_default(schema["default"])

        if "$ref" in json_schema:
            # Since reference schemas do not support child keys, we wrap the reference schema in a single-case allOf:
            result = {"allOf": [json_schema]}
        else:
            result = json_schema

        if default is not None:
            result["default"] = default

        return result


class Schema(BaseModel, metaclass=ResolverMetaclass):
    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="wrap")
    @classmethod
    def _run_root_validator(
        cls, values: Any, handler: ModelWrapValidatorHandler[S], info: ValidationInfo
    ) -> Any:
        if (
            type(values) is DjangoGetter
            and values._schema_cls is cls
            and values._context is info.context
        ):
            # The second run for this object, see _allow_reuse()
            return handler(values)

        # If Pydantic intends to validate against the __dict__ of the immediate Schema
        # object, then we need to call `handler` directly on `values` before the conversion
        # to DjangoGetter, since any checks or modifications on DjangoGetter's __dict__
        # will not persist to the original object.
        forbids_extra = cls.model_config.get("extra") == "forbid"
        should_validate_assignment = cls.model_config.get("validate_assignment", False)
        if forbids_extra or should_validate_assignment:
            handler(values)

        # An instance of this Schema (e.g. nested in another schema, or an item of a
        # list[...] response) is rebuilt via DjangoGetter like any other input, so its
        # values are re-validated and resolvers run with the current context. Values
        # that never went through validation (model_construct, plain attribute
        # assignment) can't reach the output unfiltered that way.
        # Its model_fields_set is carried over, so exclude_unset keeps working for
        # nested schemas (#939).
        fields_set = None
        if isinstance(values, cls):
            fields_set = values.model_fields_set & cls.model_fields.keys()

        result = handler(DjangoGetter(values, cls, info.context))
        if fields_set is not None:
            object.__setattr__(result, "__pydantic_fields_set__", fields_set)
        return result

    @classmethod
    def from_orm(cls: type[S], obj: Any, **kw: Any) -> S:
        return cls.model_validate(obj, **kw)

    def dict(self, *a: Any, **kw: Any) -> DictStrAny:
        "Backward compatibility with pydantic 1.x"
        return self.model_dump(*a, **kw)

    @classmethod
    def json_schema(cls) -> DictStrAny:
        return cls.model_json_schema(schema_generator=NinjaGenerateJsonSchema)

    @classmethod
    def schema(cls) -> DictStrAny:  # type: ignore
        warnings.warn(
            ".schema() is deprecated, use .json_schema() instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return cls.json_schema()
