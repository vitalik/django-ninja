import itertools
from collections.abc import Iterator
from typing import Annotated, Any, Optional, Union

from django.db.models import Field as DjangoField
from django.db.models import ForeignObjectRel, Model
from pydantic import Field
from pydantic import create_model as create_pydantic_model
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

from ninja.compatibility.util import PYDANTIC_FIELDS_ATTR
from ninja.errors import ConfigError
from ninja.orm.fields import get_schema_field
from ninja.schema import Schema

# MAYBE:
# Schema = create_schema(Model, exclude=['id'])
#
# @api.post
# def operation_create(request, payload: Schema):
#     orm_instance = payload.orm.apply(Model())
#     orm_instance.save()
#
# @api.post("/{id}")
# def operation_edit(request, id: int, payload: Schema):
#     orm_instance = payload.orm.apply(Model.objects.get(id=id))
#     orm_instance.save()

__all__ = ["SchemaFactory", "factory", "create_schema"]

SchemaKey = tuple[type[Model], str, int, str, str, str, str, type[Schema], bool]


def _patch_fields(
    definitions: dict[str, tuple[Any, Any]],
) -> dict[str, tuple[Any, Any]]:
    # Import only for opt-in schemas so older Pydantic releases still work.
    try:
        from pydantic.experimental.missing_sentinel import MISSING
    except ImportError as exc:
        raise ConfigError("PATCH schemas require Pydantic 2.12 or newer.") from exc

    def missing_default() -> Any:
        return MISSING

    result = {}
    for name, (annotation, default) in definitions.items():
        field = FieldInfo.from_annotated_attribute(annotation, default)
        value_type: Any = field.annotation
        metadata = field.metadata
        # Discriminate the original union, not the sentinel branch.
        if field.discriminator is not None:
            metadata = [*metadata, Field(discriminator=field.discriminator)]
        if metadata:
            value_type = Annotated[(value_type, *metadata)]
        patch_type: Any = Union[value_type, MISSING]
        patch_field = FieldInfo.merge_field_infos(
            field,
            Field(
                default_factory=missing_default,
                validate_default=False,
                discriminator=None,
            ),
            default=PydanticUndefined,
        )
        patch_field.metadata = []
        result[name] = (patch_type, patch_field)
    return result


class SchemaFactory:
    def __init__(self) -> None:
        self.schemas: dict[SchemaKey, type[Schema]] = {}
        self.schema_names: set[str] = set()

    def create_schema(
        self,
        model: type[Model],
        *,
        name: str = "",
        depth: int = 0,
        fields: Optional[list[str]] = None,
        exclude: Optional[list[str]] = None,
        optional_fields: Optional[list[str]] = None,
        custom_fields: Optional[list[tuple[str, Any, Any]]] = None,
        base_class: type[Schema] = Schema,
        patch: bool = False,
    ) -> type[Schema]:
        name = name or model.__name__

        if fields and exclude:
            raise ConfigError("Only one of 'fields' or 'exclude' should be set.")

        key = self.get_key(
            model,
            name,
            depth,
            fields,
            exclude,
            optional_fields,
            custom_fields,
            base_class,
            patch,
        )
        if key in self.schemas:
            return self.schemas[key]

        model_fields_list = list(self._selected_model_fields(model, fields, exclude))
        if optional_fields:
            if optional_fields == "__all__":
                optional_fields = [f.name for f in model_fields_list]

        declared = {name: (type_, info) for name, type_, info in custom_fields or ()}

        definitions = {}
        for fld in model_fields_list:
            if fld.name in declared:
                # The declaration wins and keeps the model field's position. The
                # model field itself is not converted: its type may be one ninja
                # does not know, which is often why it was declared (#1482).
                definitions[fld.name] = declared[fld.name]
            else:
                definitions[fld.name] = get_schema_field(
                    fld,
                    depth=depth,
                    optional=optional_fields and (fld.name in optional_fields),
                )
        definitions.update(declared)  # the rest of the declared fields go last
        if patch:
            definitions = _patch_fields(definitions)

        if name in self.schema_names:
            name = self._get_unique_name(name)

        schema: type[Schema] = create_pydantic_model(
            name,
            __config__=None,
            __base__=base_class,
            __module__=base_class.__module__,
            __validators__={},
            **definitions,
        )  # type: ignore
        # __model_name: str,
        # *,
        # __config__: ConfigDict | None = None,
        # __base__: None = None,
        # __module__: str = __name__,
        # __validators__: dict[str, AnyClassMethod] | None = None,
        # __cls_kwargs__: dict[str, Any] | None = None,
        # **field_definitions: Any,
        if custom_fields and list(schema.model_fields) != list(definitions):
            # pydantic orders fields inherited from base_class first. For a
            # ModelSchema the base class is the user's class, which already
            # holds the custom fields, so they would precede the model fields.
            # Restore the definition order (model fields, then custom fields)
            # and rebuild the core schema / serializer.
            ordered = {k: schema.model_fields[k] for k in definitions}
            ordered.update(schema.model_fields)  # keep any other inherited fields
            setattr(schema, PYDANTIC_FIELDS_ATTR, ordered)
            schema.model_rebuild(force=True, raise_errors=False)
        self.schemas[key] = schema
        self.schema_names.add(name)
        return schema

    def get_key(
        self,
        model: type[Model],
        name: str,
        depth: int,
        fields: Union[str, list[str], None],
        exclude: Optional[list[str]],
        optional_fields: Optional[Union[list[str], str]],
        custom_fields: Optional[list[tuple[str, str, Any]]],
        base_class: type[Schema],
        patch: bool,
    ) -> SchemaKey:
        "returns a hashable value for all given parameters"
        # TODO: must be a test that compares all kwargs from init to get_key
        return (
            model,
            name,
            depth,
            str(fields),
            str(exclude),
            str(optional_fields),
            str(custom_fields),
            base_class,
            patch,
        )

    def _get_unique_name(self, name: str) -> str:
        "Returns a unique name by adding counter suffix"
        for num in itertools.count(start=2):  # pragma: no branch
            result = f"{name}{num}"
            if result not in self.schema_names:
                break
        return result

    def _selected_model_fields(
        self,
        model: type[Model],
        fields: Optional[list[str]] = None,
        exclude: Optional[list[str]] = None,
    ) -> Iterator[DjangoField]:
        "Returns iterator for model fields based on `exclude` or `fields` arguments"
        all_fields = {f.name: f for f in self._model_fields(model)}

        if not fields and not exclude:
            for f in all_fields.values():
                yield f

        invalid_fields = (set(fields or []) | set(exclude or [])) - all_fields.keys()
        if invalid_fields:
            msg = f"DjangoField(s) {invalid_fields} are not in model {model}."
            # "user_id" is the attname of the "user" ForeignKey, not a field name
            attnames = {
                f.attname: f.name for f in model._meta.concrete_fields if f.is_relation
            }
            for name in sorted(invalid_fields):
                if name in attnames:
                    msg += (
                        f" Use '{attnames[name]}' instead of '{name}',"
                        f" or declare '{name}: int' on the schema."
                    )
            raise ConfigError(msg)

        if fields:
            for name in fields:
                yield all_fields[name]
        if exclude:
            for f in all_fields.values():
                if f.name not in exclude:
                    yield f

    def _model_fields(self, model: type[Model]) -> Iterator[DjangoField]:
        "returns iterator with all the fields that can be part of schema"
        for fld in model._meta.get_fields():
            if isinstance(fld, ForeignObjectRel):
                # skipping reverse relations (ManyToOneRel, ManyToManyRel, and the
                # bare ForeignObjectRel produced by a ForeignObject field)
                continue
            yield fld


factory = SchemaFactory()

create_schema = factory.create_schema
