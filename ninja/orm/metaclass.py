import warnings
from typing import Any, Optional, Union, no_type_check

from django.apps import apps
from django.db.models import Model as DjangoModel
from pydantic.dataclasses import dataclass

from ninja.compatibility.util import get_annotations_from_namespace
from ninja.errors import ConfigError
from ninja.orm.factory import create_schema
from ninja.schema import ResolverMetaclass, Schema

_is_modelschema_class_defined = False


@dataclass
class MetaConf:
    model: Any
    fields: Optional[list[str]] = None
    exclude: Union[list[str], str, None] = None
    fields_optional: Union[list[str], str, None] = None
    patch: bool = False

    @staticmethod
    def from_schema_class(name: str, namespace: dict) -> "MetaConf":
        if "Config" in namespace:
            raise ConfigError(  # pragma: no cover
                "The use of `Config` class is removed for ModelSchema, use 'Meta' instead",
            )
        if "Meta" in namespace:
            meta = namespace["Meta"]
            model = meta.model
            if isinstance(model, str):
                try:
                    app_label, model_name = model.split(".")
                except ValueError as e:
                    raise ValueError(
                        f"Model string must be in format 'app_label.ModelName', got: {model}"
                    ) from e
                model = apps.get_model(app_label, model_name)
            fields = getattr(meta, "fields", None)
            exclude = getattr(meta, "exclude", None)
            optional_fields = getattr(meta, "fields_optional", None)
            patch = getattr(meta, "patch", False)

        else:
            raise ConfigError(f"ModelSchema class '{name}' requires a 'Meta' subclass")

        assert issubclass(model, DjangoModel)

        if not fields and not exclude:
            raise ConfigError(
                "Creating a ModelSchema without either the 'fields' attribute"
                " or the 'exclude' attribute is prohibited"
            )

        if fields == "__all__":
            fields = None
            # ^ when None is passed to create_schema - all fields are selected

        return MetaConf(
            model=model,
            fields=fields,
            exclude=exclude,
            fields_optional=optional_fields,
            patch=patch,
        )


class ModelSchemaMetaclass(ResolverMetaclass):
    @no_type_check
    def __new__(
        mcs,
        name: str,
        bases: tuple,
        namespace: dict,
        **kwargs,
    ):
        cls = super().__new__(
            mcs,
            name,
            bases,
            namespace,
            **kwargs,
        )
        for base in reversed(bases):
            if (
                _is_modelschema_class_defined
                and issubclass(base, ModelSchema)
                and base == ModelSchema
            ):
                meta_conf = MetaConf.from_schema_class(name, namespace)

                custom_fields = []
                annotations = get_annotations_from_namespace(namespace)
                for attr_name, type in annotations.items():
                    if attr_name.startswith("_"):
                        continue
                    default = namespace.get(attr_name, ...)
                    custom_fields.append((attr_name, type, default))

                if meta_conf.fields:
                    # A declared attribute wins over the generated model field,
                    # so listing it in Meta.fields as well is redundant and
                    # confusing (see #1563). Warn for now; error later.
                    duplicated = [
                        attr_name
                        for attr_name, _type, _default in custom_fields
                        if attr_name in meta_conf.fields
                    ]
                    if duplicated:
                        warnings.warn(
                            f"ModelSchema class '{name}' declares field(s) "
                            f"{duplicated} that are also listed in 'Meta.fields'. "
                            "The declared field is used and the generated model "
                            "field is ignored. Remove the name from 'Meta.fields' "
                            "(or drop the declaration); this will become an error "
                            "in a future release.",
                            DeprecationWarning,
                            stacklevel=2,
                        )

                # # cls.__doc__ = namespace.get("__doc__", config.model.__doc__)
                # cls.__fields__ = {}  # forcing pydantic recreate
                # # assert False, "!! cls.model_fields"

                # print(config.model, name, fields, exclude, "!!")

                model_schema = create_schema(
                    meta_conf.model,
                    name=name,
                    fields=meta_conf.fields,
                    exclude=meta_conf.exclude,
                    optional_fields=meta_conf.fields_optional,
                    custom_fields=custom_fields,
                    base_class=cls,
                    patch=meta_conf.patch,
                )
                model_schema.__doc__ = cls.__doc__
                return model_schema

        return cls


class ModelSchema(Schema, metaclass=ModelSchemaMetaclass):
    pass


_is_modelschema_class_defined = True
